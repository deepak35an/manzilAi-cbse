import uuid
from typing import List, Optional
from datetime import datetime, timedelta
from collections import defaultdict

from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Query, BackgroundTasks

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_, func, delete

from app.dependencies import get_db
from app.middleware.auth import require_role
from app.models.user import User, UserRole
from app.models.content_registry import ContentRegistry, ContentAccess, RootFolder, Visibility, SourceType
from app.schemas.org import (
    RequestQuestionBankRequest,
    RequestQuestionBankResponse,
    ReviewQuestionBankRequest,
    ConfirmQuestionBankRequest,
    StudentUploadRequest,
    AiLimitsRequest,
    OrgStudentAiDefaultsRequest,
)
from app.schemas.content import ContentRegistryResponse
from app.services.ingestion_service import process_pdf, get_staged_json, update_staged_json, confirm_staged_json
from app.services.content_service import ROOT_FOLDER_MAP
from app.services.exam_access import org_exam_catalog, validate_student_allocation
from app.services.study_plan_utils import TOPIC_WISE_TEST_SIZE
from app.utils.helpers import average_marks, normalize_phone, result_marks

router = APIRouter()


class AddStudentRequest(BaseModel):
    phone: str
    first_name: str
    last_name: str = ""
    email: str | None = None
    class_name: str | None = None
    section: str | None = None
    allocated_exams: List[str] = []


class UpdateStudentRequest(BaseModel):
    phone: str | None = None
    email: str | None = None
    class_name: str | None = None
    section: str | None = None
    allocated_exams: List[str] | None = None



class StudentResponse(BaseModel):
    id: str
    name: str
    phone: str
    email: str | None
    tests_taken: int = 0
    avg_score: float = 0.0
    avg_marks: float = 0.0
    avg_max_marks: int = 0
    status: str = "active"
    last_active: datetime | None = None
    duration_months: int | None = None
    started_at: datetime | None = None
    all_batches: List[int] = []
    class_name: str | None = None
    section: str | None = None
    allocated_exams: List[str] = []
    username: str | None = None
    plain_password: str | None = None  # Only returned once at creation


class StudentPlanInfo(BaseModel):
    duration_months: int | None = None  # None for topic-wise plans
    started_at: datetime | None = None
    current_week: int | None = None

class CuetBatchInfo(BaseModel):
    """One CUET enrollment group: same duration, multiple subjects."""
    duration_months: int | None = None  # None for topic-wise CUET plans
    subjects: List[str]  # e.g. ["History", "Economics", "Accountancy"]
    started_at: datetime | None = None
    current_week: int | None = None

class EnrolledBatchInfo(BaseModel):
    """Unified batch info for any exam plan (CUET or GATE/non-CUET)."""
    exam: str
    is_cuet: bool = False
    subjects: List[str] = []
    duration_months: int | None = None  # None for topic-wise plans
    started_at: datetime | None = None
    current_week: int | None = None
    plan_id: str | None = None
    plan_ids: List[str] = []

class StudentDetailResponse(BaseModel):
    id: str
    name: str
    phone: str
    email: str | None
    duration_months: int | None = None
    started_at: datetime | None = None
    current_week: int | None = None
    tests_taken: int = 0
    avg_score: float = 0.0
    avg_marks: float = 0.0
    avg_max_marks: int = 0
    recent_tests: List[dict] = []
    all_batches: List[int] = []
    exam: str | None = None
    plans: List[StudentPlanInfo] = []
    class_name: str | None = None
    section: str | None = None
    allocated_exams: List[str] = []
    cuet_batches: List[CuetBatchInfo] = []  # populated for CUET students
    enrolled_batches: List[EnrolledBatchInfo] = []  # All batches (CUET & non-CUET)
    username: str | None = None





# ---------------------------------------------------------------------------
# Reverse alias: DB exam key → friendly display name
# ---------------------------------------------------------------------------
EXAM_DISPLAY: dict[str, str] = {
    "GATE_CSE_PYQ": "GATE",
    "CUET": "CUET",
    "CUET_PYQ": "CUET",
    "JEE": "JEE",
    "UPSC_CSE": "UPSC_CSE",
    "CAT": "CAT",
    "Other": "Other",
}

BATCH_LABELS = {3: "3 Months", 6: "6 Months", 9: "9 Months", 12: "12 Months"}


TOPIC_WISE_LABEL = "Topic-wise"
MARKS_BUCKET_SIZE = 2


def _batch_key(dur: int | None) -> str:
    return "topic_wise" if dur is None else f"{dur}_months"


def _batch_label(dur: int | None) -> str:
    return TOPIC_WISE_LABEL if dur is None else BATCH_LABELS.get(dur, f"{dur} Months")


async def _build_exam_charts(
    db: AsyncSession,
    org_id: uuid.UUID,
    exam_key: str,
    total_students: int,
) -> dict:
    """
    Per-exam dashboard charts. Topic-wise plans (duration_months=None) are the
    primary batch; legacy week-wise batches appear only when they have students.
    Scores are marks out of TOPIC_WISE_TEST_SIZE.
    """
    from app.models.quiz import TestResult, QuizSession, StudyPlanTemplate, UserStudyPlan
    from datetime import timedelta

    res_counts = await db.execute(
        select(StudyPlanTemplate.duration_months, func.count(func.distinct(UserStudyPlan.user_id)))
        .select_from(UserStudyPlan)
        .join(StudyPlanTemplate, UserStudyPlan.template_id == StudyPlanTemplate.id)
        .join(User, UserStudyPlan.user_id == User.id)
        .where(User.org_id == org_id, StudyPlanTemplate.exam == exam_key)
        .group_by(StudyPlanTemplate.duration_months)
    )
    batch_counts: dict[int | None, int] = {dur: cnt for dur, cnt in res_counts.all()}
    durations: list[int | None] = [None] + sorted(
        dur for dur, cnt in batch_counts.items() if dur is not None and cnt > 0
    )

    students_per_batch = [
        {"batch": _batch_label(dur), "count": batch_counts.get(dur, 0)} for dur in durations
    ]

    res_distinct = await db.execute(
        select(func.count(func.distinct(UserStudyPlan.user_id)))
        .select_from(UserStudyPlan)
        .join(StudyPlanTemplate, UserStudyPlan.template_id == StudyPlanTemplate.id)
        .join(User, UserStudyPlan.user_id == User.id)
        .where(User.org_id == org_id, StudyPlanTemplate.exam == exam_key)
    )
    total_registered = res_distinct.scalar() or 0
    unregistered_cnt = max(0, total_students - total_registered)
    if unregistered_cnt > 0:
        students_per_batch.append({"batch": "Not Registered", "count": unregistered_cnt})

    # ── Resolve quiz-session plan_ids → batch duration (None = topic-wise) ──
    is_cuet = exam_key == "CUET" or exam_key.startswith("CUET_")
    plan_id_to_dur: dict[uuid.UUID, int | None] = {}

    if is_cuet:
        res_cuet_students = await db.execute(
            select(UserStudyPlan.user_id, StudyPlanTemplate.duration_months)
            .join(StudyPlanTemplate, UserStudyPlan.template_id == StudyPlanTemplate.id)
            .join(User, UserStudyPlan.user_id == User.id)
            .where(User.org_id == org_id, StudyPlanTemplate.exam == exam_key)
        )
        user_target_durations: dict[uuid.UUID, set] = defaultdict(set)
        for uid, dur in res_cuet_students.all():
            user_target_durations[uid].add(dur)

        if user_target_durations:
            res_all_cuet = await db.execute(
                select(UserStudyPlan.user_id, UserStudyPlan.template_id, StudyPlanTemplate.duration_months)
                .join(StudyPlanTemplate, UserStudyPlan.template_id == StudyPlanTemplate.id)
                .where(
                    UserStudyPlan.user_id.in_(list(user_target_durations.keys())),
                    or_(StudyPlanTemplate.exam == "CUET", StudyPlanTemplate.exam.like("CUET_%")),
                )
            )
            for uid, tid, dur in res_all_cuet.all():
                if dur in user_target_durations[uid]:
                    plan_id_to_dur[tid] = dur
    else:
        res_plans = await db.execute(
            select(UserStudyPlan.template_id, StudyPlanTemplate.duration_months)
            .join(StudyPlanTemplate, UserStudyPlan.template_id == StudyPlanTemplate.id)
            .join(User, UserStudyPlan.user_id == User.id)
            .where(User.org_id == org_id, StudyPlanTemplate.exam == exam_key)
        )
        plan_id_to_dur = {tid: dur for tid, dur in res_plans.all()}

    # ── Per-student average marks (out of TOPIC_WISE_TEST_SIZE) per batch ──
    marks_by_student: dict[tuple, list[float]] = defaultdict(list)
    if plan_id_to_dur:
        res_results = await db.execute(
            select(QuizSession.plan_id, TestResult)
            .select_from(TestResult)
            .join(QuizSession, TestResult.session_id == QuizSession.id)
            .join(User, TestResult.user_id == User.id)
            .where(User.org_id == org_id, QuizSession.plan_id.in_(list(plan_id_to_dur.keys())))
        )
        for pid, tr in res_results.all():
            correct, total = result_marks(tr)
            if total > 0:
                marks_by_student[(plan_id_to_dur[pid], tr.user_id)].append(
                    correct / total * TOPIC_WISE_TEST_SIZE
                )

    student_avgs: dict[int | None, list[float]] = defaultdict(list)
    for (dur, _uid), marks in marks_by_student.items():
        student_avgs[dur].append(sum(marks) / len(marks))

    avg_score_per_batch = [
        {
            "batch": _batch_label(dur),
            "avg_score": round(sum(student_avgs[dur]) / len(student_avgs[dur]), 1) if student_avgs[dur] else 0.0,
        }
        for dur in durations
    ]

    # ── Score distribution: students per marks range, per batch ──
    bucket_count = TOPIC_WISE_TEST_SIZE // MARKS_BUCKET_SIZE
    score_distribution = []
    for i in range(bucket_count):
        low, high = i * MARKS_BUCKET_SIZE, (i + 1) * MARKS_BUCKET_SIZE
        row: dict = {"marks": f"{low}-{high}"}
        for dur in durations:
            row[_batch_key(dur)] = sum(
                1 for avg in student_avgs[dur]
                if min(int(avg // MARKS_BUCKET_SIZE), bucket_count - 1) == i
            )
        score_distribution.append(row)

    # ── Daily active users (last 7 days rolling window) ──
    now = datetime.utcnow()
    today_start = datetime(now.year, now.month, now.day)
    last_7_days = [today_start - timedelta(days=i) for i in range(6, -1, -1)]

    dau_map = {}
    if plan_id_to_dur:
        day_col = func.date_trunc("day", QuizSession.started_at)
        res_dau = await db.execute(
            select(day_col.label("day"), func.count(func.distinct(QuizSession.user_id)).label("active_users"))
            .select_from(QuizSession)
            .join(User, QuizSession.user_id == User.id)
            .where(
                User.org_id == org_id,
                QuizSession.plan_id.in_(list(plan_id_to_dur.keys())),
                QuizSession.started_at >= last_7_days[0],
            )
            .group_by(day_col)
        )
        for row in res_dau.all():
            d_val = row.day.date() if isinstance(row.day, datetime) else row.day
            if d_val:
                dau_map[d_val] = row.active_users

    weekly_active_users = [
        {"week": dt_val.strftime("%b %d"), "active_users": dau_map.get(dt_val.date(), 0)}
        for dt_val in last_7_days
    ]

    return {
        "students_per_batch": students_per_batch,
        "avg_score_per_batch": avg_score_per_batch,
        "score_distribution": score_distribution,
        "weekly_active_users": weekly_active_users,
    }


def _naive_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.replace(tzinfo=None)
    return dt


def _result_percentage(result) -> float | None:
    """Percentage correct for one TestResult, or None when it cannot be scored."""
    correct, total = result_marks(result)
    if total <= 0:
        return None
    return correct / total * 100


def _recent_month_keys(now: datetime, count: int = 6) -> list[tuple[int, int]]:
    keys: list[tuple[int, int]] = []
    year, month = now.year, now.month
    for _ in range(count):
        keys.append((year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    keys.reverse()
    return keys


def _exam_match_keys(selected_exam_key: str | None, raw_exams: list[str]) -> set[str] | None:
    """DB exam keys that belong to the selected display exam. None means no filter."""
    if not selected_exam_key:
        return None
    display = EXAM_DISPLAY.get(selected_exam_key, selected_exam_key)
    keys = {selected_exam_key}
    for raw, shown in EXAM_DISPLAY.items():
        if shown == display:
            keys.add(raw)
    for raw in raw_exams:
        if raw == selected_exam_key or EXAM_DISPLAY.get(raw, raw) == display:
            keys.add(raw)
    return keys


def _competency_band(avg: float) -> str:
    if avg < 50:
        return "beginner"
    if avg < 70:
        return "intermediate"
    if avg < 85:
        return "advanced"
    return "expert"


async def _build_performance_snapshot(
    db: AsyncSession,
    org_id,
    exam_keys: set[str] | None,
) -> dict:
    """
    Exam-scoped headline metrics for the org dashboard.
    Average score is the mean percentage of this month's scored tests.
    Total tests counts every completed test in the selected exam (subject).
    Trend and competency use the same exam scope across history.
    """
    from app.models.quiz import TestResult, QuizSession, StudyPlanTemplate

    now = _naive_utc(datetime.utcnow()) or datetime.utcnow()
    month_start = datetime(now.year, now.month, 1)

    stmt = (
        select(TestResult, StudyPlanTemplate.exam)
        .join(User, TestResult.user_id == User.id)
        .outerjoin(QuizSession, TestResult.session_id == QuizSession.id)
        .outerjoin(StudyPlanTemplate, QuizSession.plan_id == StudyPlanTemplate.id)
        .where(User.org_id == org_id, User.role == UserRole.student)
    )
    rows = (await db.execute(stmt)).all()
    if exam_keys is None:
        results = [tr for tr, _exam in rows]
    else:
        results = [tr for tr, exam_name in rows if exam_name in exam_keys]

    this_month = []
    for tr in results:
        created = _naive_utc(tr.created_at)
        if created and created >= month_start:
            this_month.append(tr)

    month_pcts = []
    for tr in this_month:
        pct = _result_percentage(tr)
        if pct is not None:
            month_pcts.append(pct)
    average_score = round(sum(month_pcts) / len(month_pcts), 1) if month_pcts else 0.0

    month_keys = _recent_month_keys(now, 6)
    buckets: dict[tuple[int, int], list[float]] = {key: [] for key in month_keys}
    for tr in results:
        created = _naive_utc(tr.created_at)
        if not created:
            continue
        key = (created.year, created.month)
        if key not in buckets:
            continue
        pct = _result_percentage(tr)
        if pct is not None:
            buckets[key].append(pct)

    performance_trend = []
    for year, month in month_keys:
        vals = buckets[(year, month)]
        avg = round(sum(vals) / len(vals), 1) if vals else 0.0
        performance_trend.append({
            "month": datetime(year, month, 1).strftime("%b"),
            "avg_score": avg,
        })

    by_user: dict = defaultdict(list)
    for tr in results:
        pct = _result_percentage(tr)
        if pct is not None:
            by_user[tr.user_id].append(pct)

    competency = {"beginner": 0, "intermediate": 0, "advanced": 0, "expert": 0}
    for pcts in by_user.values():
        competency[_competency_band(sum(pcts) / len(pcts))] += 1

    return {
        "tests_this_month": len(this_month),
        "average_score": average_score,
        "total_tests": len(results),
        "performance_trend": performance_trend,
        "competency": competency,
    }


@router.get("/dashboard")
async def org_dashboard_v2(
    exam: str | None = None,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """
    Enhanced org dashboard with exam-level filtering.
    Returns summary cards, batch breakdowns, score distribution, and WAU.
    """
    from app.models.quiz import QuizSession, StudyPlanTemplate, UserStudyPlan

    org_id = user.org_id

    # ── 1. Org-wide summary cards (no exam filter) ─────────────────────────
    res_students = await db.execute(
        select(func.count(User.id)).where(User.org_id == org_id, User.role == UserRole.student)
    )
    total_students = res_students.scalar() or 0

    # Completion rate: completed sessions / total sessions
    res_sessions = await db.execute(
        select(
            func.count(QuizSession.id),
            func.count(QuizSession.completed_at)
        )
        .select_from(QuizSession)
        .join(User, QuizSession.user_id == User.id)
        .where(User.org_id == org_id)
    )
    sess_row = res_sessions.first()
    total_sessions = sess_row[0] if sess_row else 0
    completed_sessions = sess_row[1] if sess_row else 0
    completion_rate = round((completed_sessions / total_sessions * 100), 1) if total_sessions > 0 else 0.0

    # ── 2. Available exams for the dropdown ────────────────────────────────
    res_exams = await db.execute(
        select(StudyPlanTemplate.exam)
        .select_from(StudyPlanTemplate)
        .join(UserStudyPlan, UserStudyPlan.template_id == StudyPlanTemplate.id)
        .join(User, UserStudyPlan.user_id == User.id)
        .where(User.org_id == org_id)
        .distinct()
    )
    raw_exams = [row[0] for row in res_exams.all()]
    available_exams = [EXAM_DISPLAY.get(e, e) for e in raw_exams]

    # Resolve the selected exam back to DB key
    EXAM_ALIAS_LOCAL: dict[str, str] = {v: k for k, v in EXAM_DISPLAY.items()}
    selected_exam_key = None
    if exam:
        selected_exam_key = EXAM_ALIAS_LOCAL.get(exam, exam)
        # Also accept the raw DB key directly
        if selected_exam_key not in raw_exams and exam in raw_exams:
            selected_exam_key = exam

    # If no exam selected, pick the first available
    if not selected_exam_key and raw_exams:
        selected_exam_key = raw_exams[0]

    # ── 3. Exam-filtered charts ────────────────────────────────────────────
    charts = (
        await _build_exam_charts(db, org_id, selected_exam_key, total_students)
        if selected_exam_key else {}
    )

    snapshot = await _build_performance_snapshot(
        db, org_id, _exam_match_keys(selected_exam_key, raw_exams)
    )

    return {
        "total_students": total_students,
        "total_tests": snapshot["total_tests"],
        "completion_rate": completion_rate,
        "tests_this_month": snapshot["tests_this_month"],
        "average_score": snapshot["average_score"],
        "performance_trend": snapshot["performance_trend"],
        "competency": snapshot["competency"],
        "available_exams": available_exams if available_exams else ["No exams"],
        "selected_exam": EXAM_DISPLAY.get(selected_exam_key, selected_exam_key) if selected_exam_key else None,
        "students_per_batch": charts.get("students_per_batch", []),
        "avg_score_per_batch": charts.get("avg_score_per_batch", []),
        "score_distribution": charts.get("score_distribution", []),
        "weekly_active_users": charts.get("weekly_active_users", []),
    }





@router.get("/students", response_model=List[StudentResponse])
async def list_org_students(
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    from app.models.quiz import TestResult, QuizSession, UserStudyPlan, StudyPlanTemplate
    from sqlalchemy.orm import selectinload
    from sqlalchemy import and_


    # Fetch all active batches for all students in this organization
    batches_stmt = (
        select(UserStudyPlan.user_id, StudyPlanTemplate.duration_months, StudyPlanTemplate.exam)
        .join(StudyPlanTemplate, UserStudyPlan.template_id == StudyPlanTemplate.id)
        .join(User, UserStudyPlan.user_id == User.id)
        .where(User.org_id == user.org_id)
    )
    res_batches = await db.execute(batches_stmt)
    from collections import defaultdict
    user_plans_raw: dict = defaultdict(list)
    for uid, duration, exam_name in res_batches.all():
        user_plans_raw[uid].append((duration, exam_name or ""))

    batches_by_user = {}
    for uid, p_list in user_plans_raw.items():
        cuet_durs = set()
        b_list = []
        for dur, e_name in p_list:
            # Topic-wise plans have null duration_months — skip for batch filters
            if dur is None:
                continue
            if e_name.startswith("CUET_") or e_name == "CUET":
                if dur not in cuet_durs:
                    cuet_durs.add(dur)
                    b_list.append(dur)
            else:
                b_list.append(dur)
        batches_by_user[uid] = b_list

    # Query to select student user, and stats
    stmt = (
        select(
            User,
            func.count(func.distinct(TestResult.id)).label("tests_taken"),
        )
        .options(selectinload(User.credentials))
        .outerjoin(TestResult, User.id == TestResult.user_id)
        .where(User.org_id == user.org_id, User.role == UserRole.student)
        .group_by(User.id)
    )

    result = await db.execute(stmt)
    rows = result.all()

    results_q = await db.execute(
        select(TestResult)
        .join(User, TestResult.user_id == User.id)
        .where(User.org_id == user.org_id, User.role == UserRole.student)
    )
    results_by_user: dict = defaultdict(list)
    for tr in results_q.scalars().all():
        results_by_user[tr.user_id].append(tr)
    marks_by_user = {uid: average_marks(trs) for uid, trs in results_by_user.items()}

    now = _naive_utc(datetime.utcnow()) or datetime.utcnow()
    active_cutoff = now - timedelta(days=30)

    def activity_for(uid):
        times = [_naive_utc(tr.created_at) for tr in results_by_user.get(uid, [])]
        times = [t for t in times if t is not None]
        last = max(times) if times else None
        status = "active" if last and last >= active_cutoff else "inactive"
        return last, status

    responses = []
    for row in rows:
        marks = marks_by_user.get(row.User.id, (0.0, 0, 0.0))
        last_active, status = activity_for(row.User.id)
        responses.append(
            StudentResponse(
                id=str(row.User.id),
                name=row.User.name,
                phone=row.User.phone,
                email=row.User.email,
                tests_taken=row.tests_taken or 0,
                avg_score=round(marks[2], 1),
                avg_marks=marks[0],
                avg_max_marks=marks[1],
                status=status,
                last_active=last_active,
                duration_months=None,
                started_at=None,
                all_batches=batches_by_user.get(row.User.id, []),
                class_name=(row.User.metadata_ or {}).get("class"),
                section=(row.User.metadata_ or {}).get("section"),
                allocated_exams=(row.User.metadata_ or {}).get("allocated_exams", []),
                username=row.User.credentials.username if row.User.credentials else None,
            )
        )
    return responses



async def _resolve_target_plan_ids(
    user_id: uuid.UUID,
    plan_id: str | None,
    duration_months: int | None,
    db: AsyncSession,
) -> list[uuid.UUID] | None:
    if not plan_id and not duration_months:
        return None

    from app.models.quiz import UserStudyPlan, StudyPlanTemplate, CuetEnrollment
    from sqlalchemy.orm import selectinload

    # Fetch CuetEnrollment rows for user
    res_cuet = await db.execute(
        select(CuetEnrollment)
        .options(selectinload(CuetEnrollment.template))
        .where(CuetEnrollment.user_id == user_id)
    )
    cuet_enr_rows = res_cuet.scalars().all()

    # Fetch UserStudyPlan rows for user
    res_usp = await db.execute(
        select(UserStudyPlan)
        .options(selectinload(UserStudyPlan.template))
        .where(UserStudyPlan.user_id == user_id)
    )
    usp_rows = res_usp.scalars().all()

    target_dur = duration_months

    # If plan_id is passed without duration_months, determine its duration_months
    if plan_id and not target_dur:
        for ce in cuet_enr_rows:
            if str(ce.template_id) == plan_id or (ce.template and str(ce.template.id) == plan_id):
                target_dur = ce.duration_months
                break
        if not target_dur:
            for up in usp_rows:
                if up.template and (str(up.template_id) == plan_id or str(up.template.id) == plan_id):
                    target_dur = up.template.duration_months
                    break

    pids: set[uuid.UUID] = set()

    if target_dur:
        # Include ALL CUET templates matching target_dur for this user
        for ce in cuet_enr_rows:
            if ce.duration_months == target_dur:
                pids.add(ce.template_id)
        for up in usp_rows:
            if up.template and up.template.duration_months == target_dur:
                pids.add(up.template_id)

    if plan_id:
        try:
            pids.add(uuid.UUID(plan_id))
        except Exception:
            pass

    return list(pids) if pids else None


@router.get("/students/{student_id}", response_model=StudentDetailResponse)
async def get_student_detail(
    student_id: str,
    duration_months: int | None = Query(None),
    plan_id: str | None = Query(None),
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    from app.models.quiz import TestResult, QuizSession, UserStudyPlan, StudyPlanTemplate, CuetEnrollment
    from app.models.content_registry import ContentRegistry
    from sqlalchemy.orm import selectinload

    # 1. Fetch student
    student_stmt = (
        select(User)
        .options(selectinload(User.credentials))
        .where(User.id == uuid.UUID(student_id), User.org_id == user.org_id)
    )
    res_student = await db.execute(student_stmt)
    student = res_student.scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in your organization")

    # 2. Fetch UserStudyPlan rows
    plan_stmt = (
        select(UserStudyPlan, StudyPlanTemplate)
        .join(StudyPlanTemplate, UserStudyPlan.template_id == StudyPlanTemplate.id)
        .where(UserStudyPlan.user_id == student.id)
    )
    res_plan = await db.execute(plan_stmt)
    plan_rows = res_plan.all()

    # Fetch CuetEnrollment rows
    res_cuet_enr = await db.execute(
        select(CuetEnrollment)
        .options(selectinload(CuetEnrollment.template))
        .where(CuetEnrollment.user_id == student.id)
    )
    cuet_enr_rows = res_cuet_enr.scalars().all()

    # Calculate batches: group CUET subjects by duration_months into 1 batch per duration group
    # Topic-wise plans (duration_months=None) are excluded from all_batches duration filters
    cuet_durs_seen = set()
    all_batches = []
    for user_plan, template in plan_rows:
        e_name = template.exam or ""
        dur = template.duration_months
        if dur is None:
            continue
        if e_name.startswith("CUET_") or e_name == "CUET":
            if dur not in cuet_durs_seen:
                cuet_durs_seen.add(dur)
                all_batches.append(dur)
        else:
            all_batches.append(dur)
    for ce in cuet_enr_rows:
        if ce.duration_months is None:
            continue
        if ce.duration_months not in cuet_durs_seen:
            cuet_durs_seen.add(ce.duration_months)
            all_batches.append(ce.duration_months)
    
    plans_list = []
    started_at = None
    current_week = None
    exam = None
    cuet_batches_out: list = []
    enrolled_batches_out: list = []
    cuet_durs_added: set = set()

    def _sort_dur_key(item):
        # Put None (topic-wise) after numeric durations
        dur = item[0]
        return (dur is None, dur if dur is not None else 0)

    for user_plan, template in plan_rows:
        plans_list.append(StudentPlanInfo(
            duration_months=template.duration_months,
            started_at=user_plan.created_at,
            current_week=user_plan.current_week
        ))

    # ── Group ALL plans into enrolled_batches (CUET grouped + non-CUET individual) ──
    if cuet_enr_rows:
        from collections import defaultdict
        cuet_by_dur: dict = defaultdict(list)
        for ce in cuet_enr_rows:
            if ce.template:
                cuet_by_dur[ce.duration_months].append(ce)
        for dur, entries in sorted(cuet_by_dur.items(), key=_sort_dur_key):
            subjects = []
            first_ce = entries[0]
            cuet_pids = [str(ce.template_id) for ce in entries]
            for ce in entries:
                if ce.template:
                    raw = ce.template.exam.replace("CUET_", "").replace("_", " ").strip().title()
                    if raw and raw.lower() != "cuet" and raw not in subjects:
                        subjects.append(raw)
            c_info = CuetBatchInfo(
                duration_months=dur,
                subjects=subjects,
                started_at=first_ce.created_at,
                current_week=1,
            )
            cuet_batches_out.append(c_info)
            enrolled_batches_out.append(EnrolledBatchInfo(
                exam="CUET",
                is_cuet=True,
                subjects=subjects,
                duration_months=dur,
                started_at=first_ce.created_at,
                current_week=1,
                plan_id=cuet_pids[0] if cuet_pids else None,
                plan_ids=cuet_pids,
            ))
            cuet_durs_added.add(dur)

    cuet_rows = [(up, t) for up, t in plan_rows if (t.exam.startswith("CUET_") or t.exam == "CUET") and t.duration_months not in cuet_durs_added]
    non_cuet_rows = [(up, t) for up, t in plan_rows if not (t.exam.startswith("CUET_") or t.exam == "CUET")]

    if cuet_rows:
        from collections import defaultdict
        cuet_by_dur: dict = defaultdict(list)
        for up, t in cuet_rows:
            cuet_by_dur[t.duration_months].append((up, t))
        for dur, entries in sorted(cuet_by_dur.items(), key=_sort_dur_key):
            subjects = []
            first_up = entries[0][0]
            first_week = entries[0][0].current_week
            cuet_pids = [str(t.id) for up, t in entries]
            for up, t in entries:
                raw = t.exam.replace("CUET_", "").replace("_", " ").strip().title()
                if raw and raw.lower() != "cuet" and raw not in subjects:
                    subjects.append(raw)
            c_info = CuetBatchInfo(
                duration_months=dur,
                subjects=subjects,
                started_at=first_up.created_at,
                current_week=first_week,
            )
            cuet_batches_out.append(c_info)
            enrolled_batches_out.append(EnrolledBatchInfo(
                exam="CUET",
                is_cuet=True,
                subjects=subjects,
                duration_months=dur,
                started_at=first_up.created_at,
                current_week=first_week,
                plan_id=cuet_pids[0] if cuet_pids else None,
                plan_ids=cuet_pids,
            ))

    for up, t in non_cuet_rows:
        display_name = t.exam.replace("_PYQ", "").replace("_", " ").strip()
        enrolled_batches_out.append(EnrolledBatchInfo(
            exam=display_name,
            is_cuet=False,
            subjects=[],
            duration_months=t.duration_months,
            started_at=up.created_at,
            current_week=up.current_week,
            plan_id=str(t.id),
            plan_ids=[str(t.id)],
        ))

    # 3. Determine plan filtering target UUIDs if plan_id or duration_months query param is supplied
    target_plan_ids = await _resolve_target_plan_ids(student.id, plan_id, duration_months, db)

    # 4. Fetch test metrics
    metrics_stmt = (
        select(TestResult)
        .join(QuizSession, TestResult.session_id == QuizSession.id)
        .where(TestResult.user_id == student.id)
    )
    if target_plan_ids:
        metrics_stmt = metrics_stmt.where(QuizSession.plan_id.in_(target_plan_ids))

    res_metrics = await db.execute(metrics_stmt)
    metric_results = res_metrics.scalars().all()
    tests_taken = len(metric_results)
    avg_marks, avg_max_marks, avg_score = average_marks(metric_results)
    avg_score = round(avg_score, 1)

    # 5. Fetch recent test results
    from app.services.study_plan_utils import parse_plan_json, resolve_session_test_name

    tests_stmt = (
        select(
            TestResult,
            ContentRegistry.title,
            QuizSession.week_number,
            QuizSession.test_number,
            QuizSession.plan_id,
        )
        .join(QuizSession, TestResult.session_id == QuizSession.id)
        .outerjoin(ContentRegistry, QuizSession.content_registry_id == ContentRegistry.id)
        .where(TestResult.user_id == student.id)
    )
    if target_plan_ids:
        tests_stmt = tests_stmt.where(QuizSession.plan_id.in_(target_plan_ids))

    tests_stmt = tests_stmt.order_by(TestResult.created_at.desc()).limit(15)
    res_tests = await db.execute(tests_stmt)
    test_rows = res_tests.all()

    detail_plan_objs = {
        template.id: parse_plan_json(template.plan)
        for _, template in plan_rows
        if template
    }

    recent_tests = []
    for row in test_rows:
        r, title, week_number, test_number, sess_plan_id = row
        marks, max_marks = result_marks(r)
        recent_tests.append({
            "id": str(r.id),
            "total_score": r.total_score,
            "max_score": r.max_score,
            "marks": marks,
            "max_marks": max_marks,
            "theta_final": r.theta_final,
            "created_at": r.created_at.isoformat(),
            "test_name": resolve_session_test_name(
                detail_plan_objs.get(sess_plan_id) if sess_plan_id else None,
                week_number=week_number,
                test_number=test_number,
                exam_title=title or "General Assessment",
            ),
        })

    return StudentDetailResponse(
        id=str(student.id),
        name=student.name,
        phone=student.phone,
        email=student.email,
        duration_months=duration_months,
        started_at=started_at,
        current_week=current_week,
        tests_taken=tests_taken or 0,
        avg_score=avg_score,
        avg_marks=avg_marks,
        avg_max_marks=avg_max_marks,
        recent_tests=recent_tests,
        all_batches=all_batches,
        exam=exam,
        plans=plans_list,
        class_name=(student.metadata_ or {}).get("class"),
        section=(student.metadata_ or {}).get("section"),
        cuet_batches=cuet_batches_out,
        enrolled_batches=enrolled_batches_out,
        username=student.credentials.username if student.credentials else None,
    )


@router.post("/students", response_model=StudentResponse)
async def add_student(
    request: AddStudentRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):

    if not user.org_id:
        raise HTTPException(status_code=400, detail="Admin is not associated with an organization")

    phone = normalize_phone(request.phone)

    # Build names
    first_name = request.first_name.strip()
    last_name = request.last_name.strip() if request.last_name else ""
    if not first_name:
        raise HTTPException(status_code=400, detail="First name is required")

    email = request.email.strip().lower() if request.email and request.email.strip() else None
    validate_student_allocation(user.organization, request.allocated_exams)

    from sqlalchemy.orm import selectinload
    from app.models.student_credentials import StudentCredentials
    from app.utils.credentials import generate_username, generate_password, hash_password
    from app.utils.email import send_credentials_email

    student = User(
        id=uuid.uuid4(),
        phone=phone,
        first_name=first_name,
        last_name=last_name,
        email=email,
        role=UserRole.student,
        org_id=user.org_id,
        metadata_={
            **(({"class": request.class_name} if request.class_name else {})),
            **(({"section": request.section} if request.section else {})),
            **(({"allocated_exams": request.allocated_exams} if request.allocated_exams else {})),
        } or None,
    )
    db.add(student)
    await db.flush()  # Get student.id

    # Generate credentials
    username = await generate_username(first_name, last_name, phone, db)
    plain_pwd = generate_password()
    from app.utils.credentials import encrypt_password
    creds = StudentCredentials(
        id=uuid.uuid4(),
        user_id=student.id,
        username=username,
        hashed_password=hash_password(plain_pwd),
        encrypted_password=encrypt_password(plain_pwd),
    )
    db.add(creds)
    await db.flush()


    # Send credentials to student's email in background task
    if email:
        background_tasks.add_task(send_credentials_email, email, student.name, username, plain_pwd)
    else:
        print(f"📧 [Credentials] Username: {username} | Password: {plain_pwd} (no email set)")


    meta_out = student.metadata_ or {}
    return StudentResponse(
        id=str(student.id),
        name=student.name,
        phone=student.phone,
        email=student.email,
        class_name=meta_out.get("class"),
        section=meta_out.get("section"),
        allocated_exams=meta_out.get("allocated_exams", []),
        username=username,
        plain_password=plain_pwd,
    )


@router.post("/students/{student_id}/reset-credentials")
async def reset_student_credentials(
    student_id: str,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):

    """Org admin resets a student's password. Returns new plain password once."""
    from app.models.student_credentials import StudentCredentials
    from app.utils.credentials import generate_password, hash_password
    from app.utils.email import send_credentials_email

    try:
        student_uuid = uuid.UUID(student_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid student ID format")

    result = await db.execute(
        select(User).where(User.id == student_uuid, User.org_id == user.org_id)
    )
    student = result.scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in your organization")

    cred_result = await db.execute(
        select(StudentCredentials).where(StudentCredentials.user_id == student_uuid)
    )
    creds = cred_result.scalar_one_or_none()
    if not creds:
        raise HTTPException(status_code=404, detail="No credentials found for this student")

    new_pwd = generate_password()
    from app.utils.credentials import encrypt_password
    creds.hashed_password = hash_password(new_pwd)
    creds.encrypted_password = encrypt_password(new_pwd)
    await db.flush()


    if student.email:
        background_tasks.add_task(send_credentials_email, student.email, student.name, creds.username, new_pwd)


    return {
        "message": "Password reset successfully",
        "username": creds.username,
        "new_password": new_pwd,
    }


@router.post("/students/{student_id}/reveal-password")
async def reveal_student_password(
    student_id: str,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Org admin decrypts and reveals a student's password on demand."""
    from app.models.student_credentials import StudentCredentials
    from app.utils.credentials import decrypt_password

    try:
        student_uuid = uuid.UUID(student_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid student ID format")

    result = await db.execute(
        select(User).where(User.id == student_uuid, User.org_id == user.org_id)
    )
    student = result.scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in your organization")

    cred_result = await db.execute(
        select(StudentCredentials).where(StudentCredentials.user_id == student_uuid)
    )
    creds = cred_result.scalar_one_or_none()
    if not creds or not creds.encrypted_password:
        raise HTTPException(status_code=404, detail="No stored password found for this student")

    return {
        "username": creds.username,
        "password": decrypt_password(creds.encrypted_password),
    }



@router.post("/students/bulk", response_model=List[StudentResponse])
async def bulk_add_students(
    request: StudentUploadRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):

    if not user.org_id:
        raise HTTPException(status_code=400, detail="Admin is not associated with an organization")

    from app.models.student_credentials import StudentCredentials
    from app.utils.credentials import generate_username, generate_password, hash_password
    from app.utils.email import send_credentials_email
    import asyncio as _asyncio

    results = []
    for entry in request.students:
        phone = normalize_phone(entry.get("phone", ""))
        first_name = entry.get("first_name", "").strip()
        last_name = entry.get("last_name", "").strip()
        
        # Fallback if single 'name' is passed in CSV/JSON
        if not first_name and entry.get("name"):
            full_name = entry.get("name", "").strip()
            parts = full_name.split(" ", 1)
            first_name = parts[0]
            last_name = parts[1] if len(parts) > 1 else ""

        email = entry.get("email")
        if email:
            email = email.strip().lower()

        if not phone or not first_name:
            continue

        result = await db.execute(select(User).where(User.phone == phone))
        student = result.scalar_one_or_none()

        if student is None:
            student = User(
                id=uuid.uuid4(),
                phone=phone,
                first_name=first_name,
                last_name=last_name,
                email=email,
                role=UserRole.student,
                org_id=user.org_id,
            )
            db.add(student)
            await db.flush()
        else:
            if not student.org_id:
                student.org_id = user.org_id
                await db.flush()

        # Check if student has credentials, create if missing
        cred_res = await db.execute(
            select(StudentCredentials).where(StudentCredentials.user_id == student.id)
        )
        creds = cred_res.scalar_one_or_none()
        plain_pwd = None
        username = None

        if not creds:
            username = await generate_username(first_name, last_name, phone, db)
            plain_pwd = generate_password()
            from app.utils.credentials import encrypt_password
            creds = StudentCredentials(
                id=uuid.uuid4(),
                user_id=student.id,
                username=username,
                hashed_password=hash_password(plain_pwd),
                encrypted_password=encrypt_password(plain_pwd),
            )
            db.add(creds)
            await db.flush()


            if email:
                background_tasks.add_task(send_credentials_email, email, student.name, username, plain_pwd)

        else:
            username = creds.username

        results.append(
            StudentResponse(
                id=str(student.id),
                name=student.name,
                phone=student.phone,
                email=student.email,
                username=username,
                plain_password=plain_pwd,
            )
        )

    return results



@router.patch("/students/{student_id}", response_model=StudentResponse)
async def update_student(
    student_id: str,
    request: UpdateStudentRequest,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy.orm.attributes import flag_modified

    result = await db.execute(
        select(User).where(User.id == uuid.UUID(student_id), User.org_id == user.org_id)
    )
    student = result.scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in your organization")

    if request.phone is not None:
        new_phone = normalize_phone(request.phone)
        if len(new_phone) != 10:
            raise HTTPException(status_code=422, detail="Phone number must be exactly 10 digits")
        # Ensure phone uniqueness
        dup = await db.execute(select(User).where(User.phone == new_phone, User.id != student.id))
        if dup.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Another user already has this phone number")
        student.phone = new_phone

    if request.email is not None:
        new_email = request.email.strip().lower() if request.email and request.email.strip() else None
        if new_email and new_email != student.email:
            dup_email = await db.execute(select(User).where(User.email == new_email, User.id != student.id))
            if dup_email.scalar_one_or_none():
                raise HTTPException(
                    status_code=409,
                    detail=f"Email address '{new_email}' is already registered to another user account"
                )
        student.email = new_email

    # Update class/section/allocated_exams inside metadata_
    meta = dict(student.metadata_ or {})
    if request.class_name is not None:
        if request.class_name:
            meta["class"] = request.class_name
        else:
            meta.pop("class", None)
    if request.section is not None:
        if request.section:
            meta["section"] = request.section
        else:
            meta.pop("section", None)
    if request.allocated_exams is not None:
        validate_student_allocation(user.organization, request.allocated_exams)
        # Empty list means remove restriction (all of the org's exams allowed)
        if request.allocated_exams:
            meta["allocated_exams"] = request.allocated_exams
        else:
            meta.pop("allocated_exams", None)
    student.metadata_ = meta
    flag_modified(student, "metadata_")

    await db.flush()
    meta_out = student.metadata_ or {}
    return StudentResponse(
        id=str(student.id),
        name=student.name,
        phone=student.phone,
        email=student.email,
        class_name=meta_out.get("class"),
        section=meta_out.get("section"),
        allocated_exams=meta_out.get("allocated_exams", []),
    )


@router.delete("/students/{student_id}")
async def remove_student(
    student_id: str,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    from app.models.quiz import PerformanceSummary, UserStudyPlan, TestResult, QuizSession, CuetEnrollment
    from app.models.notification import Notification
    from app.models.job import JobEvaluation

    try:
        student_uuid = uuid.UUID(student_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid student ID format")

    result = await db.execute(
        select(User).where(User.id == student_uuid, User.org_id == user.org_id)
    )
    student = result.scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in your organization")

    # Clean up all associated student records
    await db.execute(delete(CuetEnrollment).where(CuetEnrollment.user_id == student_uuid))
    await db.execute(delete(PerformanceSummary).where(PerformanceSummary.user_id == student_uuid))
    await db.execute(delete(UserStudyPlan).where(UserStudyPlan.user_id == student_uuid))
    await db.execute(delete(Notification).where(Notification.user_id == student_uuid))
    await db.execute(delete(JobEvaluation).where(JobEvaluation.user_id == student_uuid))

    session_res = await db.execute(select(QuizSession.id).where(QuizSession.user_id == student_uuid))
    session_ids = session_res.scalars().all()
    if session_ids:
        await db.execute(delete(TestResult).where(TestResult.session_id.in_(session_ids)))
        await db.execute(delete(QuizSession).where(QuizSession.id.in_(session_ids)))

    await db.execute(delete(TestResult).where(TestResult.user_id == student_uuid))

    # Delete student user record from database
    await db.delete(student)
    await db.flush()
    return {"message": "Student deleted successfully"}



@router.get("/available-exams")
async def get_available_exams(
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Exams/tests this org may allocate to students (limited by the super admin's grant)."""
    if not user.organization:
        return []
    return [item["key"] for item in await org_exam_catalog(db, user.organization)]


class ExamTestTimeSetting(BaseModel):
    exam: str
    label: str
    test_time_minutes: int
    is_custom: bool = False


class OrgSettingsResponse(BaseModel):
    default_test_time_minutes: int
    exams: List[ExamTestTimeSetting] = []
    # Backward-compatible alias of the default
    test_time_minutes: int


class UpdateOrgSettingsRequest(BaseModel):
    default_test_time_minutes: Optional[int] = None
    exam_times: Optional[dict[str, int]] = None  # exam_key -> minutes
    # Legacy single-field update still accepted as the default
    test_time_minutes: Optional[int] = None


@router.get("/settings", response_model=OrgSettingsResponse)
async def get_org_settings(
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Return default + per-exam test time limits for this organization."""
    from app.services.exam_access import org_default_test_time_minutes, org_settings_exam_rows

    if not user.organization:
        raise HTTPException(status_code=400, detail="Organization not found for this account")

    default = org_default_test_time_minutes(user.organization)
    rows = await org_settings_exam_rows(db, user.organization)
    return OrgSettingsResponse(
        default_test_time_minutes=default,
        test_time_minutes=default,
        exams=[ExamTestTimeSetting(**row) for row in rows],
    )


@router.patch("/settings", response_model=OrgSettingsResponse)
async def update_org_settings(
    request: UpdateOrgSettingsRequest,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Org admin can set a default time and/or a different time per exam/test."""
    from app.services.exam_access import (
        org_default_test_time_minutes,
        org_settings_exam_rows,
        set_org_test_times,
    )

    if not user.org_id or not user.organization:
        raise HTTPException(status_code=400, detail="Organization not found for this account")

    default_in = request.default_test_time_minutes
    if default_in is None and request.test_time_minutes is not None:
        default_in = request.test_time_minutes

    if default_in is None and request.exam_times is None:
        raise HTTPException(status_code=400, detail="No settings to update")

    await set_org_test_times(
        db,
        user.org_id,
        default_minutes=default_in,
        exam_times=request.exam_times,
    )
    await db.commit()

    from app.models.organization import Organization
    org_q = await db.execute(select(Organization).where(Organization.id == user.org_id))
    org = org_q.scalar_one()
    default = org_default_test_time_minutes(org)
    rows = await org_settings_exam_rows(db, org)
    return OrgSettingsResponse(
        default_test_time_minutes=default,
        test_time_minutes=default,
        exams=[ExamTestTimeSetting(**row) for row in rows],
    )


@router.post("/request-question-bank", response_model=RequestQuestionBankResponse)
async def request_question_bank(
    request: RequestQuestionBankRequest,
    file: UploadFile = File(...),
    user: User = Depends(require_role(["org_admin"])),
):
    task_id = str(uuid.uuid4())
    pdf_bytes = await file.read()
    from app.services.ai.usage import usage_scope
    with usage_scope(user_id=user.id, org_id=user.org_id, feature="question_generation"):
        result = await process_pdf(
            pdf_bytes=pdf_bytes,
            task_id=task_id,
            source_type=request.source_type,
            subject=request.subject,
        )
    return RequestQuestionBankResponse(
        task_id=task_id,
        status=result.get("status", "processing"),
        message=f"Generated {result.get('question_count', 0)} questions",
    )


@router.get("/generated-json/{task_id}")
async def get_generated_json(
    task_id: str,
    user: User = Depends(require_role(["org_admin"])),
):
    data = await get_staged_json(task_id)
    if not data:
        raise HTTPException(status_code=404, detail="Staged JSON not found")
    return data


@router.post("/review-question-bank")
async def review_question_bank(
    request: ReviewQuestionBankRequest,
    user: User = Depends(require_role(["org_admin"])),
):
    result = await update_staged_json(request.task_id, request.questions)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.post("/confirm-question-bank")
async def confirm_question_bank(
    request: ConfirmQuestionBankRequest,
    root_folder: str = "Subjectwise Content",
    subfolder: str = "Custom",
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    filename = f"{request.task_id[:8]}_questions.json"
    content = await confirm_staged_json(request.task_id, root_folder, subfolder, filename)
    if not content:
        raise HTTPException(status_code=404, detail="Staged file not found")

    import json
    data = json.loads(content)
    file_path = f"{root_folder}/{subfolder}/{filename}"
    root_enum = ROOT_FOLDER_MAP.get(root_folder, RootFolder.subjectwise)

    registry = ContentRegistry(
        id=uuid.uuid4(),
        file_path=file_path,
        root_folder=root_enum,
        subfolder=subfolder,
        title=data.get("title", filename),
        subject=data.get("subject"),
        source_type=SourceType(data.get("source_type", "standard")),
        question_count=len(data.get("questions", [])),
        visibility=Visibility.org_specific,
        created_by=user.id,
    )
    db.add(registry)
    await db.flush()

    if user.org_id:
        access = ContentAccess(
            id=uuid.uuid4(),
            content_registry_id=registry.id,
            org_id=user.org_id,
        )
        db.add(access)
        await db.flush()

    return {"message": "Question bank confirmed", "registry_id": str(registry.id)}


@router.get("/question-bank-folders")
async def list_org_question_bank_folders(
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Return distinct (root_folder, subfolder) pairs accessible to this org.

    Each entry represents a folder the org can browse into.
    """
    if not user.org_id:
        raise HTTPException(status_code=400, detail="User not associated with an organization")

    stmt = (
        select(
            ContentRegistry.root_folder,
            ContentRegistry.subfolder,
            func.count(ContentRegistry.id).label("bank_count"),
            func.sum(ContentRegistry.question_count).label("total_questions"),
        )
        .outerjoin(ContentAccess)
        .where(
            or_(
                ContentRegistry.visibility == Visibility.global_,
                ContentAccess.org_id == user.org_id
            )
        )
        .group_by(ContentRegistry.root_folder, ContentRegistry.subfolder)
        .order_by(ContentRegistry.subfolder)
    )
    result = await db.execute(stmt)
    rows = result.all()
    return [
        {
            "root_folder": row.root_folder.value if hasattr(row.root_folder, 'value') else str(row.root_folder),
            "subfolder": row.subfolder,
            "bank_count": row.bank_count,
            "total_questions": row.total_questions or 0,
        }
        for row in rows
    ]


@router.get("/question-banks", response_model=List[ContentRegistryResponse])
async def list_org_question_banks(
    subfolder: str | None = None,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """List question banks accessible to this org, optionally filtered by subfolder."""
    if not user.org_id:
        raise HTTPException(status_code=400, detail="User not associated with an organization")

    # Select content that is either global OR specifically assigned to this organization
    stmt = (
        select(ContentRegistry)
        .outerjoin(ContentAccess)
        .where(
            or_(
                ContentRegistry.visibility == Visibility.global_,
                ContentAccess.org_id == user.org_id
            )
        )
        .distinct()
    )
    if subfolder:
        stmt = stmt.where(ContentRegistry.subfolder == subfolder)

    result = await db.execute(stmt)
    records = result.scalars().all()

    return [
        ContentRegistryResponse(
            id=str(r.id),
            file_path=r.file_path,
            root_folder=r.root_folder.value,
            subfolder=r.subfolder,
            title=r.title,
            subject=r.subject,
            source_type=r.source_type.value,
            question_count=r.question_count,
            visibility=r.visibility.value,
            created_at=r.created_at,
        )
        for r in records
    ]


@router.get("/syllabus/{subfolder}")
async def get_org_syllabus(
    subfolder: str,
    user: User = Depends(require_role(["org_admin"])),
):
    """Return the extracted topic and subtopic syllabus tree for a question bank subfolder (e.g. GATE_CSE_PYQ or CUET_PYQ)."""
    import json
    from pathlib import Path

    safe_subfolder = Path(subfolder).name
    candidate_names = [safe_subfolder]
    if safe_subfolder == "CUET":
        candidate_names.append("CUET_PYQ")
    elif safe_subfolder == "GATE_CSE":
        candidate_names.append("GATE_CSE_PYQ")

    syllabus_dir = Path(__file__).resolve().parent.parent.parent / "data" / "syllabus"

    syllabus_file = None
    for name in candidate_names:
        candidate_path = syllabus_dir / f"{name}_syllabus.json"
        if candidate_path.exists():
            syllabus_file = candidate_path
            break

    if not syllabus_file or not syllabus_file.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Syllabus not found for subfolder '{subfolder}'. Run extract_syllabus_from_pyq.py script first."
        )

    try:
        with open(syllabus_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        data.pop("subjects_data", None)
        return data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read syllabus file: {str(e)}")



@router.get("/students/{student_id}/history")
async def get_org_student_history(
    student_id: str,
    limit: int = 20,
    offset: int = 0,
    duration_months: int | None = Query(None),
    plan_id: str | None = Query(None),
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    import uuid
    from app.models.quiz import TestResult, QuizSession, StudyPlanTemplate, UserStudyPlan
    from sqlalchemy.orm import selectinload
    
    # Check student belongs to this org
    student_stmt = select(User).where(User.id == uuid.UUID(student_id), User.org_id == user.org_id)
    res_student = await db.execute(student_stmt)
    student = res_student.scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in your organization")

    # Pre-load ALL plan templates for this student
    all_plans_q = await db.execute(
        select(UserStudyPlan)
        .options(selectinload(UserStudyPlan.template))
        .where(UserStudyPlan.user_id == student.id)
    )
    all_user_plans = all_plans_q.scalars().all()
    plan_map: dict = {up.template_id: up.template for up in all_user_plans}

    target_pids = await _resolve_target_plan_ids(student.id, plan_id, duration_months, db)

    base_stmt = (
        select(TestResult, QuizSession)
        .join(QuizSession, TestResult.session_id == QuizSession.id)
        .where(TestResult.user_id == student.id)
    )
    if target_pids:
        base_stmt = base_stmt.where(QuizSession.plan_id.in_(target_pids))

    count_q = await db.execute(
        select(func.count()).select_from(base_stmt.subquery())
    )
    total = count_q.scalar() or 0

    results_q = await db.execute(
        base_stmt.order_by(TestResult.created_at.desc()).offset(offset).limit(limit)
    )
    rows = results_q.all()

    # Build CUET template groups: duration_months -> [template, ...]
    # Used to merge topics across all subjects for a given week
    from collections import defaultdict
    cuet_by_dur: dict = defaultdict(list)
    for up in all_user_plans:
        t = up.template
        if t.exam.startswith("CUET_") or t.exam == "CUET":
            cuet_by_dur[t.duration_months].append(t)

    import json as _json
    from app.services.study_plan_utils import (
        get_topic_by_sequence,
        is_topic_wise_plan,
        parse_plan_json,
        resolve_session_test_name,
        unit_label,
    )

    parsed_plans: dict = {}

    def _plan_obj(template):
        if template is None:
            return {}
        cached = parsed_plans.get(template.id)
        if cached is None:
            cached = parse_plan_json(template.plan)
            parsed_plans[template.id] = cached
        return cached

    def _dominant_response_topic(responses) -> str:
        """Topic that accounts for the most questions in one completed test."""
        counts: dict[str, int] = {}
        for resp in responses or []:
            if not isinstance(resp, dict):
                continue
            topic = str(resp.get("topic") or "").strip()
            if not topic or topic.lower() == "general":
                continue
            counts[topic] = counts.get(topic, 0) + 1
        if not counts:
            return ""
        return max(counts, key=counts.get)

    def _extract_topics_from_template(template, week_number: int | None) -> list[str]:
        """Return list of topic strings for the given week from one template's plan JSON."""
        if not template or not week_number:
            return []
        try:
            raw = template.plan.strip()
            if raw.startswith("```"):
                raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
            plan_obj = _json.loads(raw)
            week_data = next(
                (w for w in plan_obj.get("roadmap", []) if w.get("week") == week_number),
                None,
            )
            if week_data:
                return [s.get("topic", "") for s in week_data.get("subjects", []) if s.get("topic")]
        except Exception:
            pass
        return []

    def get_week_topics(template, week_number: int | None, duration_months: int | None = None) -> str:
        """Return comma-joined topics for the week."""
        if not week_number:
            return ""
        if template and (template.exam.startswith("CUET_") or template.exam == "CUET"):
            dur = duration_months or template.duration_months
            all_cuet_templates = cuet_by_dur.get(dur, [template])
            seen: set[str] = set()
            merged: list[str] = []
            for t in all_cuet_templates:
                for topic in _extract_topics_from_template(t, week_number):
                    if topic not in seen:
                        seen.add(topic)
                        merged.append(topic)
            return ", ".join(merged)
        topics = _extract_topics_from_template(template, week_number)
        return ", ".join(topics)

    items = []
    for r, sess in rows:
        details = r.details or {}
        responses = details.get("responses", [])
        attempted = details.get("answered", len(responses))
        correct = sum(1 for resp in responses if resp.get("score", 0) > 0)
        accuracy = correct / attempted if attempted > 0 else 0.0
        mode = details.get("mode", "Mixed")

        template = plan_map.get(sess.plan_id) if sess.plan_id else None
        dur = template.duration_months if template else None
        plan_obj = _plan_obj(template)
        topic_name = ""
        if is_topic_wise_plan(plan_obj) and sess.week_number:
            entry = get_topic_by_sequence(plan_obj, int(sess.week_number))
            topic_name = str((entry or {}).get("topic") or "").strip()
            # Same label as quiz session-meta / student history
            test_name = unit_label(plan_obj, int(sess.week_number), sess.test_number or 1)
        else:
            if not topic_name:
                topic_name = get_week_topics(template, sess.week_number, dur)
            if not topic_name:
                topic_name = _dominant_response_topic(responses)
            if topic_name:
                test_name = topic_name
            else:
                test_name = resolve_session_test_name(
                    plan_obj,
                    week_number=sess.week_number,
                    test_number=sess.test_number,
                    mode=mode,
                )
        if is_topic_wise_plan(plan_obj) and not topic_name and sess.week_number:
            topic_name = test_name

        items.append({
            "id": str(r.id),
            "session_id": str(r.session_id),
            "total_score": r.total_score,
            "max_score": r.max_score,
            "theta_final": r.theta_final,
            "created_at": r.created_at.isoformat(),
            "test_name": test_name,
            "topic": topic_name or mode.capitalize(),
            "question_count": attempted,
            "accuracy": round(accuracy, 3),
            "marks": correct,
            "max_marks": result_marks(r)[1],
            "week_number": sess.week_number,
            "test_number": sess.test_number,
            "plan_id": str(sess.plan_id) if sess.plan_id else None,
        })

    return {"total": total, "results": items}


@router.get("/students/{student_id}/performance-report")
async def get_org_student_performance_report(
    student_id: str,
    duration_months: int | None = Query(None),
    plan_id: str | None = Query(None),
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    import uuid
    from app.models.quiz import PerformanceSummary, QuizSession, TestResult, UserStudyPlan, StudyPlanTemplate
    from app.services.performance_service import get_strengths_weaknesses
    from app.services.ai.gemma_client import generate_performance_report
    from sqlalchemy.orm import selectinload

    # Check student belongs to this org
    student_stmt = select(User).where(User.id == uuid.UUID(student_id), User.org_id == user.org_id)
    res_student = await db.execute(student_stmt)
    student = res_student.scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in your organization")

    target_pids = await _resolve_target_plan_ids(student.id, plan_id, duration_months, db)

    perf = await get_strengths_weaknesses(user_id=student.id, db=db, plan_ids=target_pids)
    strengths = perf.get("strengths", [])
    weaknesses = perf.get("weaknesses", [])

    # Get all topics with level tags
    result = await db.execute(
        select(PerformanceSummary).where(PerformanceSummary.user_id == student.id)
    )
    summaries = result.scalars().all()
    all_topics = []
    topic_map: dict[tuple[str, str], dict] = {}

    for s in summaries:
        stats = s.weak_topics or {}
        for topic, data in stats.items():
            avg = float(data.get("avg_score", 0.0))
            attempts = int(data.get("attempts", 0))
            subj = (data.get("subject") or s.subject or "General").strip()
            key = (subj.lower(), topic.lower())
            if key not in topic_map:
                topic_map[key] = {
                    "topic": topic,
                    "subject": subj,
                    "total_score": avg * attempts,
                    "attempts": attempts,
                }
            else:
                topic_map[key]["total_score"] += avg * attempts
                topic_map[key]["attempts"] += attempts

    # Dynamic Fallback: If no PerformanceSummary rows or topics exist, derive from TestResult + StudyPlanTemplate roadmap JSON
    if not topic_map:
        tr_stmt = (
            select(TestResult, QuizSession)
            .join(QuizSession, TestResult.session_id == QuizSession.id)
            .where(TestResult.user_id == student.id)
        )
        res_tr = await db.execute(tr_stmt)
        tr_rows = res_tr.all()

        if tr_rows:
            from app.models.quiz import UserStudyPlan, StudyPlanTemplate
            from sqlalchemy.orm import selectinload
            from collections import defaultdict
            import json as _json

            plans_stmt = (
                select(UserStudyPlan)
                .options(selectinload(UserStudyPlan.template))
                .where(UserStudyPlan.user_id == student.id)
            )
            res_plans = await db.execute(plans_stmt)
            user_plans = res_plans.scalars().all()
            plan_map = {up.template_id: up.template for up in user_plans if up.template}

            cuet_by_dur: dict = defaultdict(list)
            for up in user_plans:
                t = up.template
                if t and (t.exam.startswith("CUET_") or t.exam == "CUET"):
                    cuet_by_dur[t.duration_months].append(t)

            def _extract_topics_with_subjects(template, week_num: int | None) -> list[tuple[str, str]]:
                if not template or not week_num:
                    return []
                try:
                    raw = template.plan.strip()
                    if raw.startswith("```"):
                        raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
                    plan_obj = _json.loads(raw)
                    week_data = next((w for w in plan_obj.get("roadmap", []) if w.get("week") == week_num), None)
                    if week_data:
                        out = []
                        for s_item in week_data.get("subjects", []):
                            top = s_item.get("topic")
                            subj = s_item.get("subject") or template.exam.replace("CUET_", "").replace("_", " ").title()
                            if top:
                                out.append((subj, top.strip()))
                        return out
                except Exception:
                    pass
                return []

            for r, sess in tr_rows:
                pct = (r.total_score / r.max_score * 10.0) if (r.max_score and r.max_score > 0) else max(0.0, r.theta_final * 10.0)
                pct = min(10.0, max(0.0, pct))
                template = plan_map.get(sess.plan_id) if sess.plan_id else (user_plans[0].template if user_plans else None)

                topics_found = []
                if template and (template.exam.startswith("CUET_") or template.exam == "CUET"):
                    dur = template.duration_months if template else None
                    templates_to_check = cuet_by_dur.get(dur, [template]) if dur else ([template] if template else [])
                    for t in templates_to_check:
                        topics_found.extend(_extract_topics_with_subjects(t, sess.week_number))
                elif template:
                    topics_found.extend(_extract_topics_with_subjects(template, sess.week_number))

                for subj_name, top_name in topics_found:
                    key = (subj_name.lower(), top_name.lower())
                    if key not in topic_map:
                        topic_map[key] = {
                            "topic": top_name,
                            "subject": subj_name,
                            "total_score": pct,
                            "attempts": 1,
                        }
                    else:
                        topic_map[key]["total_score"] += pct
                        topic_map[key]["attempts"] += 1

    for key, data in topic_map.items():
        att = data["attempts"]
        avg = data["total_score"] / att if att > 0 else 0.0
        avg_rounded = round(float(avg), 2)
        level = "strong" if avg_rounded >= 7.0 else "moderate" if avg_rounded >= 5.0 else "weak"
        all_topics.append({
            "topic": data["topic"],
            "subject": data["subject"],
            "avg_score": avg_rounded,
            "attempts": att,
            "level": level,
        })

    # If get_strengths_weaknesses was empty but we computed all_topics dynamically
    if (not strengths and not weaknesses) and all_topics:
        sorted_desc = sorted(all_topics, key=lambda x: x["avg_score"], reverse=True)
        if len(all_topics) == 1:
            if sorted_desc[0]["avg_score"] >= 5.0:
                strengths = sorted_desc
                weaknesses = []
            else:
                strengths = []
                weaknesses = sorted_desc
        elif len(all_topics) <= 5:
            half = max(1, len(all_topics) // 2)
            strengths = sorted_desc[:half]
            weaknesses = sorted_desc[half:]
        else:
            strengths = sorted_desc[:5]
            str_topics = {s["topic"] for s in strengths}
            sorted_asc = sorted(all_topics, key=lambda x: x["avg_score"])
            weaknesses = [w for w in sorted_asc if w["topic"] not in str_topics][:5]

    # Cache logic
    first_summary = summaries[0] if summaries else None
    from app.services.ai.ai_status import clean_text as _clean_ai_text
    cached_report = _clean_ai_text(first_summary.ai_report if first_summary else None)

    if cached_report:
        ai_summary = cached_report
    else:
        try:
            # Tokens are attributed to the student the report is about.
            from app.services.ai.usage import usage_scope
            with usage_scope(user_id=student.id, org_id=user.org_id, feature="performance_report"):
                ai_summary = await generate_performance_report(strengths, weaknesses)
        except Exception:
            # A Gemini outage must not break this endpoint, and an error message
            # is never stored as if it were a report.
            ai_summary = None
        if first_summary is not None and ai_summary:
            first_summary.ai_report = ai_summary
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(first_summary, "ai_report")
            await db.commit()

    return {
        "top_strengths": [s["topic"] for s in strengths],
        "top_weaknesses": [w["topic"] for w in weaknesses],
        "strengths": strengths,
        "weaknesses": weaknesses,
        "all_topics": all_topics,
        "ai_summary": ai_summary,
    }


def _accumulate_topic_test_metrics(details: dict | None, buckets: dict[str, dict]) -> None:
    """Fold one completed test into per-topic score, accuracy, and test-count buckets.

    Each question is scored out of 10. A topic's score on a test is the percentage
    of marks earned on that topic's questions. Accuracy is correct answers among
    questions the student actually attempted.
    """
    responses = (details or {}).get("responses") or []
    if not isinstance(responses, list):
        return

    grouped: dict[str, dict] = {}
    for resp in responses:
        if not isinstance(resp, dict):
            continue
        topic = str(resp.get("topic") or "").strip()
        if not topic or topic.lower() == "general":
            continue
        try:
            score = float(resp.get("score") or 0)
        except (TypeError, ValueError):
            score = 0.0
        row = grouped.setdefault(
            topic,
            {"score": 0.0, "questions": 0, "correct": 0, "attempted": 0},
        )
        row["score"] += score
        row["questions"] += 1
        answered = bool(str(resp.get("answer") or "").strip())
        if answered or score > 0:
            row["attempted"] += 1
            if score > 0:
                row["correct"] += 1

    for topic, row in grouped.items():
        if row["questions"] <= 0:
            continue
        pct = row["score"] / (row["questions"] * 10.0) * 100
        key = topic.casefold()
        bucket = buckets.setdefault(
            key,
            {"topic": topic, "scores": [], "correct": 0, "attempted": 0, "tests": 0},
        )
        bucket["scores"].append(pct)
        bucket["correct"] += row["correct"]
        bucket["attempted"] += row["attempted"]
        bucket["tests"] += 1


def _topic_metric_fields(avg_on_ten: float, metrics: dict | None) -> dict:
    """Percentage metrics for the topic chart, falling back to the stored average."""
    fallback = round(avg_on_ten * 10, 1) if avg_on_ten <= 10 else round(min(avg_on_ten, 100), 1)
    if not metrics or not metrics["scores"]:
        return {
            "avg_score_pct": fallback,
            "highest_score": fallback,
            "lowest_score": fallback,
            "accuracy": fallback,
            "test_count": 0,
        }
    scores = metrics["scores"]
    attempted = metrics["attempted"]
    accuracy = round(metrics["correct"] / attempted * 100, 1) if attempted else 0.0
    return {
        "avg_score_pct": round(sum(scores) / len(scores), 1),
        "highest_score": round(max(scores), 1),
        "lowest_score": round(min(scores), 1),
        "accuracy": accuracy,
        "test_count": metrics["tests"],
    }


@router.get("/topic-breakdown")
async def get_org_topic_breakdown(
    exam: str | None = None,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """
    Org-wide aggregated topic breakdown for all students under an optional exam filter.
    Calculates weighted average scores and attempt counts per topic across all students,
    plus per-test highest, lowest, accuracy, and test count for the dashboard chart.
    """
    from app.models.quiz import PerformanceSummary, QuizSession, StudyPlanTemplate, TestResult, UserStudyPlan

    org_id = user.org_id

    # 1. Fetch all student IDs in this org
    student_stmt = select(User.id, User.metadata_).where(
        User.org_id == org_id,
        User.role == UserRole.student
    )
    res_students = await db.execute(student_stmt)
    student_rows = res_students.all()

    if not student_rows:
        return {
            "strengths": [],
            "weaknesses": [],
            "all_topics": [],
            "total_students_with_data": 0
        }

    org_student_ids = [sid for sid, _ in student_rows]
    candidate_user_ids: set[uuid.UUID] = set()
    target_template_ids: set[uuid.UUID] = set()
    dynamic_exam_subjects: set[str] = set()

    target_subject_clean: str | None = None
    is_gate_selected = False

    if exam and exam.strip():
        exam_str = exam.strip()
        EXAM_ALIAS_LOCAL: dict[str, str] = {v: k for k, v in EXAM_DISPLAY.items()}
        exam_key = EXAM_ALIAS_LOCAL.get(exam_str, exam_str)
        exam_display = EXAM_DISPLAY.get(exam_str, exam_str)

        key_upper = exam_key.upper()
        if key_upper.startswith("GATE"):
            is_gate_selected = True
        elif "_" in exam_key:
            parts = exam_key.split("_", 1)
            raw_sub = parts[1].replace("_", " ").strip().lower()
            if raw_sub and raw_sub != parts[0].lower():
                target_subject_clean = raw_sub

        match_targets = {
            exam_str.lower(),
            exam_key.lower(),
            exam_display.lower(),
            exam_str.replace(" ", "_").lower(),
            exam_str.replace("_", " ").lower()
        }

        # Check 1: Users with matching allocated_exams or selected_exams in metadata_
        for sid, meta in student_rows:
            meta_dict = meta or {}
            allocated = [str(x).lower().strip() for x in meta_dict.get("allocated_exams", [])]
            selected = [str(x).lower().strip() for x in meta_dict.get("selected_exams", [])]
            combined = allocated + selected

            if any(t in combined for t in match_targets) or any(any(t in c or c in t for c in combined) for t in match_targets):
                candidate_user_ids.add(sid)

        # Dynamically query StudyPlanTemplate IDs matching this exam
        tmpl_stmt = select(StudyPlanTemplate.id).where(
            or_(
                func.lower(StudyPlanTemplate.exam).in_(list(match_targets)),
                func.lower(StudyPlanTemplate.exam).startswith(exam_str.lower()),
                func.lower(StudyPlanTemplate.exam).startswith(exam_key.lower()),
            )
        )
        res_tmpls = await db.execute(tmpl_stmt)
        for tid in res_tmpls.scalars().all():
            target_template_ids.add(tid)

        # Dynamically query ContentRegistry subfolders & subjects matching this exam
        cr_stmt = select(ContentRegistry.subfolder, ContentRegistry.subject).where(
            or_(
                func.lower(ContentRegistry.subfolder).in_(list(match_targets)),
                func.lower(ContentRegistry.subfolder).startswith(exam_str.lower()),
                func.lower(ContentRegistry.subfolder).startswith(exam_key.lower()),
            )
        ).distinct()
        res_cr = await db.execute(cr_stmt)
        for sf, subj in res_cr.all():
            if sf:
                dynamic_exam_subjects.add(sf.strip().lower())
            if subj:
                dynamic_exam_subjects.add(subj.strip().lower())

        # Check 2: Users registered in UserStudyPlan matching this exam
        plan_stmt = (
            select(UserStudyPlan.user_id)
            .join(StudyPlanTemplate, UserStudyPlan.template_id == StudyPlanTemplate.id)
            .where(
                UserStudyPlan.user_id.in_(org_student_ids),
                UserStudyPlan.template_id.in_(list(target_template_ids)) if target_template_ids else or_(
                    func.lower(StudyPlanTemplate.exam).in_(list(match_targets)),
                    func.lower(StudyPlanTemplate.exam).contains(exam_str.lower())
                )
            )
        )
        res_plans = await db.execute(plan_stmt)
        for row in res_plans.all():
            candidate_user_ids.add(row[0])

        # Check 3: Fall back to all org students if no metadata/plan matches found
        if not candidate_user_ids:
            candidate_user_ids = set(org_student_ids)
    else:
        candidate_user_ids = set(org_student_ids)

    # 2. Fetch PerformanceSummary for candidate students
    stmt = select(PerformanceSummary).where(PerformanceSummary.user_id.in_(list(candidate_user_ids)))
    res_perf = await db.execute(stmt)
    summaries = res_perf.scalars().all()

    # Topic accumulator: topic → { subject, total_weighted_score, total_attempts, user_set }
    topic_data: dict[str, dict] = {}
    users_with_data = set()

    for s in summaries:
        stats = s.weak_topics or {}
        for topic, data in stats.items():
            avg_score = float(data.get("avg_score", 0.0))
            attempts = int(data.get("attempts", 0))
            subject = (data.get("subject") or s.subject or "General").strip()
            subj_lower = subject.lower()

            # Dynamic subject scoping per exam selection
            if is_gate_selected:
                if any(cs in subj_lower for cs in ("history", "economics", "accountancy", "biology", "chemistry", "physics", "political science")):
                    continue
            elif target_subject_clean:
                if target_subject_clean in ("gat", "general test", "general aptitude"):
                    if not any(kw in subj_lower for kw in ("gat", "general")):
                        continue
                else:
                    if not (target_subject_clean in subj_lower or subj_lower in target_subject_clean):
                        continue
            elif exam and exam.strip():
                matches_plan = s.plan_id in target_template_ids if (s.plan_id and target_template_ids) else False
                matches_subject = any(ds in subj_lower or subj_lower in ds for ds in dynamic_exam_subjects) if dynamic_exam_subjects else False
                if not (matches_plan or matches_subject):
                    continue
            elif exam and exam.strip():
                matches_plan = s.plan_id in target_template_ids if (s.plan_id and target_template_ids) else False
                matches_subject = any(ds in subj_lower or subj_lower in ds for ds in dynamic_exam_subjects) if dynamic_exam_subjects else False
                if not (matches_plan or matches_subject):
                    continue

            if topic not in topic_data:
                topic_data[topic] = {
                    "subject": subject,
                    "total_weighted_score": 0.0,
                    "total_attempts": 0,
                    "user_set": set()
                }

            topic_data[topic]["total_weighted_score"] += avg_score * attempts
            topic_data[topic]["total_attempts"] += attempts
            topic_data[topic]["user_set"].add(s.user_id)
            users_with_data.add(s.user_id)

    metric_buckets: dict[str, dict] = {}
    if candidate_user_ids and not (exam and exam.strip() and not target_template_ids):
        result_stmt = (
            select(TestResult.details)
            .join(QuizSession, TestResult.session_id == QuizSession.id)
            .where(TestResult.user_id.in_(list(candidate_user_ids)))
        )
        if target_template_ids:
            result_stmt = result_stmt.where(QuizSession.plan_id.in_(list(target_template_ids)))
        for (details,) in (await db.execute(result_stmt)).all():
            _accumulate_topic_test_metrics(details, metric_buckets)

    all_topics = []
    for topic, info in topic_data.items():
        total_att = info["total_attempts"]
        avg = round(info["total_weighted_score"] / total_att, 2) if total_att > 0 else 0.0
        level = "strong" if avg >= 7.0 else "moderate" if avg >= 5.0 else "weak"
        all_topics.append({
            "topic": topic,
            "subject": info["subject"],
            "avg_score": avg,
            "attempts": total_att,
            "student_count": len(info["user_set"]),
            "level": level,
            **_topic_metric_fields(avg, metric_buckets.get(topic.casefold())),
        })

    # Sort all_topics by avg_score descending
    all_topics.sort(key=lambda x: x["avg_score"], reverse=True)

    strengths = [t for t in all_topics if t["level"] == "strong"][:5]
    weaknesses = sorted([t for t in all_topics if t["level"] == "weak"], key=lambda x: x["avg_score"])[:5]

    # If no topics found in strong/weak categories due to mid-range scores, populate top/bottom
    if not strengths and all_topics:
        strengths = all_topics[:5]
    if not weaknesses and all_topics:
        weaknesses = sorted(all_topics, key=lambda x: x["avg_score"])[:5]

    return {
        "strengths": strengths,
        "weaknesses": weaknesses,
        "all_topics": all_topics,
        "total_students_with_data": len(users_with_data)
    }


# ---------------------------------------------------------------------------
# AI usage (LLM context length / tokens) per student
# ---------------------------------------------------------------------------

def _usage_cutoff(days: int) -> datetime | None:
    """``days=0`` means all time."""
    return datetime.utcnow() - timedelta(days=days) if days > 0 else None


def _usage_aggregates():
    from app.models.ai_usage import AiUsageLog as L
    return (
        func.coalesce(func.sum(L.input_tokens), 0),
        func.coalesce(func.sum(L.output_tokens), 0),
        func.coalesce(func.sum(L.total_tokens), 0),
        func.count(L.id),
    )


def _usage_dict(inp, out, total, calls) -> dict:
    return {
        "input_tokens": int(inp or 0),
        "output_tokens": int(out or 0),
        "total_tokens": int(total or 0),
        "calls": int(calls or 0),
    }


@router.get("/ai-usage")
async def org_ai_usage(
    days: int = Query(30, ge=0, le=3650, description="Look-back window in days; 0 = all time"),
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Token usage (input + output context length) of every student in the org.

    Counts come straight from Gemini's usage metadata for each call. Usage that
    does not belong to a current student (question-bank generation by admins,
    removed students) is reported under ``other`` so the totals always add up.
    """
    from app.models.ai_usage import AiUsageLog as L

    conds = [L.org_id == user.org_id]
    cutoff = _usage_cutoff(days)
    if cutoff:
        conds.append(L.created_at >= cutoff)

    aggs = _usage_aggregates()

    total_row = (await db.execute(select(*aggs).where(*conds))).one()

    # Per-feature breakdown for the whole org
    feat_rows = (
        await db.execute(
            select(L.feature, *aggs).where(*conds).group_by(L.feature).order_by(func.sum(L.total_tokens).desc())
        )
    ).all()

    # Usage per user (only rows tied to a user)
    per_user_rows = (
        await db.execute(
            select(L.user_id, *aggs, func.max(L.created_at))
            .where(*conds, L.user_id.isnot(None))
            .group_by(L.user_id)
        )
    ).all()
    usage_by_user = {r[0]: r for r in per_user_rows}

    # All students of the org (including those with zero usage)
    students = (
        await db.execute(
            select(User).where(User.org_id == user.org_id, User.role == UserRole.student)
        )
    ).scalars().all()

    from app.models.organization import Organization
    from app.services.ai.limits import month_usage_by_user, student_ai_settings
    org = await db.get(Organization, user.org_id)
    month_used = await month_usage_by_user(db, [s.id for s in students])

    student_items = []
    student_ids = set()
    sum_in = sum_out = sum_total = sum_calls = 0
    for s in students:
        student_ids.add(s.id)
        r = usage_by_user.get(s.id)
        d = _usage_dict(r[1], r[2], r[3], r[4]) if r else _usage_dict(0, 0, 0, 0)
        sum_in += d["input_tokens"]
        sum_out += d["output_tokens"]
        sum_total += d["total_tokens"]
        sum_calls += d["calls"]
        meta = s.metadata_ or {}
        student_items.append({
            "student_id": str(s.id),
            "name": s.name,
            "phone": s.phone,
            "class_name": meta.get("class"),
            "section": meta.get("section"),
            **d,
            "last_used": r[5].isoformat() if r and r[5] else None,
            **student_ai_settings(s, org),
            "month_used_tokens": month_used.get(s.id, 0),
        })
    student_items.sort(key=lambda x: x["total_tokens"], reverse=True)

    totals = _usage_dict(*total_row)
    other = {
        "input_tokens": max(totals["input_tokens"] - sum_in, 0),
        "output_tokens": max(totals["output_tokens"] - sum_out, 0),
        "total_tokens": max(totals["total_tokens"] - sum_total, 0),
        "calls": max(totals["calls"] - sum_calls, 0),
    }

    return {
        "period_days": days or None,
        "totals": totals,
        "by_feature": [{"feature": r[0], **_usage_dict(*r[1:5])} for r in feat_rows],
        "students": student_items,
        # Question-bank generation by admins, removed students, etc.
        "other": other,
    }


@router.get("/students/{student_id}/ai-usage")
async def org_student_ai_usage(
    student_id: str,
    days: int = Query(30, ge=0, le=3650, description="Look-back window in days; 0 = all time"),
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Token usage of one student: totals, per-feature split and the latest calls."""
    from app.models.ai_usage import AiUsageLog as L

    try:
        sid = uuid.UUID(student_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid student id")

    student = (
        await db.execute(
            select(User).where(User.id == sid, User.org_id == user.org_id, User.role == UserRole.student)
        )
    ).scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in your organization")

    conds = [L.user_id == sid]
    cutoff = _usage_cutoff(days)
    if cutoff:
        conds.append(L.created_at >= cutoff)

    aggs = _usage_aggregates()
    total_row = (await db.execute(select(*aggs).where(*conds))).one()
    feat_rows = (
        await db.execute(
            select(L.feature, *aggs).where(*conds).group_by(L.feature).order_by(func.sum(L.total_tokens).desc())
        )
    ).all()
    recent = (
        await db.execute(select(L).where(*conds).order_by(L.created_at.desc()).limit(20))
    ).scalars().all()

    return {
        "student_id": str(sid),
        "name": student.name,
        "period_days": days or None,
        "totals": _usage_dict(*total_row),
        "by_feature": [{"feature": r[0], **_usage_dict(*r[1:5])} for r in feat_rows],
        "recent": [
            {
                "created_at": c.created_at.isoformat(),
                "feature": c.feature,
                "model": c.model,
                "input_tokens": c.input_tokens,
                "output_tokens": c.output_tokens,
                "total_tokens": c.total_tokens,
            }
            for c in recent
        ],
    }


async def _org_ai_limits_payload(db: AsyncSession, org) -> dict:
    from app.services.ai.limits import month_usage_by_org, next_reset, org_ai_settings, platform_ai_enabled
    return {
        "platform_ai_enabled": await platform_ai_enabled(db),
        **org_ai_settings(org),
        "month_used_tokens": (await month_usage_by_org(db, [org.id])).get(org.id, 0),
        "limit_resets_on": next_reset().date().isoformat(),
    }


@router.get("/ai-limits")
async def get_org_ai_limits(
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """The organization's AI switch and monthly cap (set by the super admin) and its default student cap."""
    from app.models.organization import Organization
    org = await db.get(Organization, user.org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return await _org_ai_limits_payload(db, org)


@router.put("/ai-limits")
async def update_org_student_ai_defaults(
    request: OrgStudentAiDefaultsRequest,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Monthly token cap for every student without their own cap (null = unlimited)."""
    from app.models.organization import Organization
    from app.services.ai.limits import set_org_default_student_limit
    org = await db.get(Organization, user.org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    await set_org_default_student_limit(db, org, request.default_student_limit)
    return await _org_ai_limits_payload(db, org)


@router.put("/students/{student_id}/ai-limits")
async def update_student_ai_limits(
    student_id: str,
    request: AiLimitsRequest,
    user: User = Depends(require_role(["org_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Turn AI on or off for a student and set their own monthly token cap (null = use the org default)."""
    from app.models.organization import Organization
    from app.services.ai.limits import month_usage_by_user, set_student_ai_limits, student_ai_settings

    try:
        sid = uuid.UUID(student_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid student id")
    student = (
        await db.execute(
            select(User).where(User.id == sid, User.org_id == user.org_id, User.role == UserRole.student)
        )
    ).scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in your organization")

    await set_student_ai_limits(db, student, request.ai_enabled, request.monthly_token_limit)
    org = await db.get(Organization, user.org_id)
    return {
        "student_id": str(student.id),
        **student_ai_settings(student, org),
        "month_used_tokens": (await month_usage_by_user(db, [student.id])).get(student.id, 0),
    }


# ---------------------------------------------------------------------------
# Admin-view endpoints: super_admin reads any org's data by org_id
# ---------------------------------------------------------------------------

@router.get("/admin-view/{org_id}/dashboard")
async def admin_view_org_dashboard(
    org_id: str,
    exam: str | None = None,
    user: User = Depends(require_role(["super_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """
    Super-admin view of any org's dashboard metrics.
    Identical logic to org_dashboard_v2 but org_id comes from the path.
    Also returns the most_attempted_exam for the summary card.
    """
    from app.models.quiz import TestResult, QuizSession, StudyPlanTemplate, UserStudyPlan
    from sqlalchemy import and_

    try:
        org_uuid = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid org_id format")

    # ── 1. Org-wide summary cards ──────────────────────────────────────────
    res_students = await db.execute(
        select(func.count(User.id)).where(User.org_id == org_uuid, User.role == UserRole.student)
    )
    total_students = res_students.scalar() or 0

    res_tests = await db.execute(
        select(func.count(TestResult.id))
        .select_from(TestResult)
        .join(User, TestResult.user_id == User.id)
        .where(User.org_id == org_uuid)
    )
    total_tests = res_tests.scalar() or 0

    res_sessions = await db.execute(
        select(func.count(QuizSession.id), func.count(QuizSession.completed_at))
        .select_from(QuizSession)
        .join(User, QuizSession.user_id == User.id)
        .where(User.org_id == org_uuid)
    )
    sess_row = res_sessions.first()
    total_sessions = sess_row[0] if sess_row else 0
    completed_sessions = sess_row[1] if sess_row else 0
    completion_rate = round((completed_sessions / total_sessions * 100), 1) if total_sessions > 0 else 0.0

    # ── 2. Available exams ─────────────────────────────────────────────────
    res_exams = await db.execute(
        select(StudyPlanTemplate.exam)
        .select_from(StudyPlanTemplate)
        .join(UserStudyPlan, UserStudyPlan.template_id == StudyPlanTemplate.id)
        .join(User, UserStudyPlan.user_id == User.id)
        .where(User.org_id == org_uuid)
        .distinct()
    )
    raw_exams = [row[0] for row in res_exams.all()]
    available_exams = [EXAM_DISPLAY.get(e, e) for e in raw_exams]

    # ── 2b. Most attempted exam ────────────────────────────────────────────
    res_most = await db.execute(
        select(StudyPlanTemplate.exam, func.count(TestResult.id).label("test_count"))
        .select_from(TestResult)
        .join(QuizSession, TestResult.session_id == QuizSession.id)
        .join(UserStudyPlan, and_(
            QuizSession.user_id == UserStudyPlan.user_id,
            QuizSession.plan_id == UserStudyPlan.template_id,
        ))
        .join(StudyPlanTemplate, UserStudyPlan.template_id == StudyPlanTemplate.id)
        .join(User, TestResult.user_id == User.id)
        .where(User.org_id == org_uuid)
        .group_by(StudyPlanTemplate.exam)
        .order_by(func.count(TestResult.id).desc())
        .limit(1)
    )
    most_row = res_most.first()
    most_attempted_exam = EXAM_DISPLAY.get(most_row[0], most_row[0]) if most_row else None

    # ── 3. Resolve selected exam ───────────────────────────────────────────
    EXAM_ALIAS_LOCAL: dict[str, str] = {v: k for k, v in EXAM_DISPLAY.items()}
    selected_exam_key = None
    if exam:
        selected_exam_key = EXAM_ALIAS_LOCAL.get(exam, exam)
        if selected_exam_key not in raw_exams and exam in raw_exams:
            selected_exam_key = exam
    if not selected_exam_key and raw_exams:
        selected_exam_key = raw_exams[0]

    charts = (
        await _build_exam_charts(db, org_uuid, selected_exam_key, total_students)
        if selected_exam_key else {}
    )

    return {
        "total_students": total_students,
        "total_tests": total_tests,
        "completion_rate": completion_rate,
        "most_attempted_exam": most_attempted_exam,
        "available_exams": available_exams if available_exams else ["No exams"],
        "selected_exam": EXAM_DISPLAY.get(selected_exam_key, selected_exam_key) if selected_exam_key else None,
        "students_per_batch": charts.get("students_per_batch", []),
        "avg_score_per_batch": charts.get("avg_score_per_batch", []),
        "score_distribution": charts.get("score_distribution", []),
        "weekly_active_users": charts.get("weekly_active_users", []),
    }


@router.get("/admin-view/{org_id}/topic-breakdown")
async def admin_view_org_topic_breakdown(
    org_id: str,
    exam: str | None = None,
    user: User = Depends(require_role(["super_admin"])),
    db: AsyncSession = Depends(get_db),
):
    """
    Super-admin view of any org's topic breakdown.
    Identical logic to get_org_topic_breakdown but org_id comes from the path.
    """
    from app.models.quiz import PerformanceSummary, UserStudyPlan, StudyPlanTemplate

    try:
        org_uuid = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid org_id format")

    student_stmt = select(User.id, User.metadata_).where(
        User.org_id == org_uuid,
        User.role == UserRole.student
    )
    res_students = await db.execute(student_stmt)
    student_rows = res_students.all()

    if not student_rows:
        return {"strengths": [], "weaknesses": [], "all_topics": [], "total_students_with_data": 0}

    org_student_ids = [sid for sid, _ in student_rows]
    candidate_user_ids: set[uuid.UUID] = set()
    target_template_ids: set[uuid.UUID] = set()
    dynamic_exam_subjects: set[str] = set()

    target_subject_clean: str | None = None
    is_gate_selected = False

    if exam and exam.strip():
        exam_str = exam.strip()
        EXAM_ALIAS_LOCAL: dict[str, str] = {v: k for k, v in EXAM_DISPLAY.items()}
        exam_key = EXAM_ALIAS_LOCAL.get(exam_str, exam_str)
        exam_display = EXAM_DISPLAY.get(exam_str, exam_str)

        key_upper = exam_key.upper()
        if key_upper.startswith("GATE"):
            is_gate_selected = True
        elif "_" in exam_key:
            parts = exam_key.split("_", 1)
            raw_sub = parts[1].replace("_", " ").strip().lower()
            if raw_sub and raw_sub != parts[0].lower():
                target_subject_clean = raw_sub

        match_targets = {
            exam_str.lower(), exam_key.lower(), exam_display.lower(),
            exam_str.replace(" ", "_").lower(), exam_str.replace("_", " ").lower()
        }

        for sid, meta in student_rows:
            meta_dict = meta or {}
            allocated = [str(x).lower().strip() for x in meta_dict.get("allocated_exams", [])]
            selected = [str(x).lower().strip() for x in meta_dict.get("selected_exams", [])]
            combined = allocated + selected
            if any(t in combined for t in match_targets) or any(any(t in c or c in t for c in combined) for t in match_targets):
                candidate_user_ids.add(sid)

        plan_stmt = (
            select(UserStudyPlan.user_id)
            .join(StudyPlanTemplate, UserStudyPlan.template_id == StudyPlanTemplate.id)
            .where(
                UserStudyPlan.user_id.in_(org_student_ids),
                or_(
                    func.lower(StudyPlanTemplate.exam).in_(list(match_targets)),
                    func.lower(StudyPlanTemplate.exam).contains(exam_str.lower())
                )
            )
        )
        res_plans = await db.execute(plan_stmt)
        for row in res_plans.all():
            candidate_user_ids.add(row[0])

        if not candidate_user_ids:
            candidate_user_ids = set(org_student_ids)
    else:
        candidate_user_ids = set(org_student_ids)

    stmt = select(PerformanceSummary).where(PerformanceSummary.user_id.in_(list(candidate_user_ids)))
    res_perf = await db.execute(stmt)
    summaries = res_perf.scalars().all()

    topic_data: dict[str, dict] = {}
    users_with_data = set()

    for s in summaries:
        stats = s.weak_topics or {}
        for topic, data in stats.items():
            avg_score = float(data.get("avg_score", 0.0))
            attempts = int(data.get("attempts", 0))
            subject = (data.get("subject") or s.subject or "General").strip()
            subj_lower = subject.lower()

            # Dynamic subject scoping per exam selection
            if is_gate_selected:
                if any(cs in subj_lower for cs in ("history", "economics", "accountancy", "biology", "chemistry", "physics", "political science")):
                    continue
            elif target_subject_clean:
                if target_subject_clean in ("gat", "general test", "general aptitude"):
                    if not any(kw in subj_lower for kw in ("gat", "general")):
                        continue
                else:
                    if not (target_subject_clean in subj_lower or subj_lower in target_subject_clean):
                        continue

            if topic not in topic_data:
                topic_data[topic] = {"subject": subject, "total_weighted_score": 0.0, "total_attempts": 0, "user_set": set()}
            topic_data[topic]["total_weighted_score"] += avg_score * attempts
            topic_data[topic]["total_attempts"] += attempts
            topic_data[topic]["user_set"].add(s.user_id)
            users_with_data.add(s.user_id)

    all_topics = []
    for topic, info in topic_data.items():
        total_att = info["total_attempts"]
        avg = round(info["total_weighted_score"] / total_att, 2) if total_att > 0 else 0.0
        level = "strong" if avg >= 7.0 else "moderate" if avg >= 5.0 else "weak"
        all_topics.append({
            "topic": topic, "subject": info["subject"],
            "avg_score": avg, "attempts": total_att,
            "student_count": len(info["user_set"]), "level": level
        })

    all_topics.sort(key=lambda x: x["avg_score"], reverse=True)
    strengths = [t for t in all_topics if t["level"] == "strong"][:5]
    weaknesses = sorted([t for t in all_topics if t["level"] == "weak"], key=lambda x: x["avg_score"])[:5]
    if not strengths and all_topics:
        strengths = all_topics[:5]
    if not weaknesses and all_topics:
        weaknesses = sorted(all_topics, key=lambda x: x["avg_score"])[:5]

    return {
        "strengths": strengths,
        "weaknesses": weaknesses,
        "all_topics": all_topics,
        "total_students_with_data": len(users_with_data)
    }




