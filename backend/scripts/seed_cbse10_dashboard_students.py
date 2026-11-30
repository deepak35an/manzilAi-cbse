"""
Seed 100 Class 10 students with Indian names and demo test scores.

Creates students in one organization, enrolls each of them in the four
CBSE Class 10 subject plans, and writes completed tests spread across the
last six months so the org dashboard can show:

  - student count and the student performance table
  - tests this month, average score, and active tests
  - the six-month performance trend and competency mix
  - topic scores for Science, Mathematics, English, and Social Science

The exam filter lists each subject separately:
  CBSE_10_SCIENCE, CBSE_10_MATHEMATICS, CBSE_10_ENGLISH, CBSE_10_SOCIAL_SCIENCE

Safe to re-run. Students created by this script are tagged in metadata
and replaced on the next run. Other students are left untouched.

Usage (from the backend directory):

    python -m scripts.seed_cbse10_dashboard_students
    python -m scripts.seed_cbse10_dashboard_students --org "My School"

Docker:

    docker compose exec backend python -m scripts.seed_cbse10_dashboard_students
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.models.organization import Organization
from app.models.quiz import (
    PerformanceSummary,
    QuizSession,
    StudyPlanTemplate,
    TestResult,
    UserResponse,
    UserStudyPlan,
)
from app.models.student_credentials import StudentCredentials
from app.models.user import User, UserRole
from app.utils.credentials import encrypt_password, hash_password


SEED_TAG = "cbse10_dashboard"
QUESTIONS_PER_TEST = 20
SHARED_PASSWORD = "Demo@1234"
PHONE_START = 9800000001

# Stored subject must match the dashboard topic filter, which turns
# CBSE_10_SCIENCE into the phrase "10 science" and keeps a topic only when
# that phrase contains the subject (or the other way around).
SUBJECTS = (
    {
        "exam": "CBSE_10_SCIENCE",
        "subject": "10 Science",
        "offset": 0.0,
        "topics": [
            "Chemical Reactions and Equations",
            "Acids, Bases and Salts",
            "Life Processes",
            "Heredity",
            "Our Environment",
            "Light – Reflection and Refraction",
            "Electricity",
            "Magnetic Effects of Electric Current",
        ],
    },
    {
        "exam": "CBSE_10_MATHEMATICS",
        "subject": "10 Mathematics",
        "offset": -4.0,
        "topics": [
            "Real Numbers",
            "Polynomials",
            "Quadratic Equations",
            "Arithmetic Progressions",
            "Triangles",
            "Circles",
            "Statistics",
            "Probability",
        ],
    },
    {
        "exam": "CBSE_10_ENGLISH",
        "subject": "10 English",
        "offset": 3.0,
        "topics": [
            "Tenses",
            "Letter Writing",
            "Reported Speech",
            "Determiners",
            "A Letter to God",
            "Nelson Mandela: Long Walk to Freedom",
            "The Necklace",
            "Vocabulary",
        ],
    },
    {
        "exam": "CBSE_10_SOCIAL_SCIENCE",
        "subject": "10 Social Science",
        "offset": 1.0,
        "topics": [
            "Nationalism in India",
            "Resources and Development",
            "Agriculture",
            "Power Sharing",
            "Federalism",
            "Political Parties",
            "Development",
            "Money and Credit",
        ],
    },
)

FIRST_NAMES = [
    "Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Reyansh", "Krishna", "Ishaan",
    "Shaurya", "Atharv", "Advik", "Kabir", "Ansh", "Dhruv", "Ayaan", "Rohan",
    "Rahul", "Amit", "Vikram", "Karan", "Nikhil", "Suresh", "Rajesh", "Anil",
    "Manoj", "Deepak", "Sanjay", "Prakash", "Ravi", "Arun", "Mohan", "Gaurav",
    "Harsh", "Yash", "Dev", "Kunal", "Varun", "Akash", "Siddharth", "Abhishek",
    "Manish", "Piyush", "Tarun", "Naveen", "Sandeep", "Vivek", "Rohit", "Ankit",
    "Kartik", "Aanya", "Diya", "Ananya", "Myra", "Sara", "Aadhya", "Kiara",
    "Navya", "Anika", "Saanvi", "Priya", "Neha", "Pooja", "Anjali", "Kavya",
    "Isha", "Meera", "Riya", "Shreya", "Aditi", "Nisha", "Swati", "Divya",
    "Lakshmi", "Sunita", "Geeta", "Rekha", "Tanvi", "Ishita", "Pallavi", "Sneha",
    "Ritu", "Komal", "Nandini", "Aisha", "Fatima", "Zoya", "Simran", "Harpreet",
    "Jaspreet", "Kiran", "Asha", "Lata", "Radha", "Parvati", "Gauri", "Bhavna",
    "Padmini", "Sita", "Anushka", "Trisha", "Mahi", "Ira", "Avni", "Myra",
]

LAST_NAMES = [
    "Sharma", "Verma", "Gupta", "Singh", "Patel", "Reddy", "Nair", "Iyer",
    "Menon", "Pillai", "Joshi", "Kulkarni", "Deshmukh", "Patil", "Rao", "Naidu",
    "Chatterjee", "Banerjee", "Mukherjee", "Das", "Bose", "Sen", "Ghosh", "Roy",
    "Khan", "Ansari", "Qureshi", "Sheikh", "Yadav", "Chauhan", "Thakur", "Mishra",
    "Tiwari", "Pandey", "Dubey", "Shukla", "Agarwal", "Bansal", "Malhotra", "Kapoor",
    "Khanna", "Mehta", "Shah", "Trivedi", "Choudhary", "Bhatt", "Kaul", "Dutta",
    "Sinha", "Prasad",
]


def _slug(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum()) or "student"


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _abilities(rng: random.Random, count: int) -> list[float]:
    """Percentage-like ability, mixed across the four competency bands."""
    specs = ((0.18, 32, 49), (0.34, 50, 69), (0.32, 70, 84), (0.16, 85, 96))
    values: list[float] = []
    for fraction, low, high in specs:
        band_count = int(round(count * fraction))
        values.extend(rng.uniform(low, high) for _ in range(band_count))
    while len(values) < count:
        values.append(rng.uniform(55, 78))
    values = values[:count]
    rng.shuffle(values)
    return values


def _student_names(count: int) -> list[tuple[str, str]]:
    names: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    i = 0
    while len(names) < count:
        first = FIRST_NAMES[i % len(FIRST_NAMES)]
        last = LAST_NAMES[(i * 3) % len(LAST_NAMES)]
        # A repeated first name gets a different surname, then a numeric distinction.
        if (first, last) in seen:
            last = LAST_NAMES[(i * 7 + 1) % len(LAST_NAMES)]
        pair = (first, last)
        if pair in seen:
            pair = (f"{first}", f"{last}")
            suffix = 2
            while pair in seen:
                pair = (first, f"{last}{suffix}")
                suffix += 1
        seen.add(pair)
        names.append(pair)
        i += 1
    return names


def _topics_for(exam_key: str, fallback: list[str]) -> list[str]:
    path = (
        Path(__file__).resolve().parent.parent
        / "pipelines"
        / "output"
        / f"{exam_key}_topicwise_test_plan.json"
    )
    if not path.exists():
        return fallback
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback
    names = [item.get("topic") for item in plan.get("topics") or [] if item.get("topic")]
    if len(names) < 4:
        return fallback
    if len(names) <= 8:
        return names
    step = len(names) / 8
    return [names[int(i * step)] for i in range(8)]


def _plan_text(exam_key: str, subject: str, topics: list[str]) -> str:
    path = (
        Path(__file__).resolve().parent.parent
        / "pipelines"
        / "output"
        / f"{exam_key}_topicwise_test_plan.json"
    )
    if path.exists():
        return path.read_text(encoding="utf-8")
    return json.dumps(
        {
            "exam": exam_key,
            "plan_type": "TOPIC_WISE_TESTS",
            "total_topics": len(topics),
            "topics": [
                {"sequence": index + 1, "subject": subject, "topic": topic}
                for index, topic in enumerate(topics)
            ],
        }
    )


def _when(rng: random.Random, now: datetime, months_ago: int) -> datetime:
    year, month = now.year, now.month - months_ago
    while month <= 0:
        month += 12
        year -= 1
    if months_ago == 0:
        if rng.random() < 0.7:
            day = rng.randint(max(1, now.day - 6), now.day)
        else:
            day = rng.randint(1, now.day)
    else:
        if month == 12:
            last_day = 31
        else:
            last_day = (datetime(year, month + 1, 1) - timedelta(days=1)).day
        day = rng.randint(1, last_day)
    return datetime(year, month, day, rng.randint(8, 20), rng.randint(0, 59), rng.randint(0, 59))


def _months_for(index: int, inactive: bool) -> list[int]:
    """Months-ago values. 0 is the current month. Inactive students stop before it."""
    start = index % 3
    chosen = sorted({(start + step) % 6 for step in (0, 2, 3, 5)})
    if inactive:
        older = [month for month in chosen if month >= 2]
        for extra in (5, 4, 3, 2):
            if extra not in older:
                older.append(extra)
            if len(older) >= 4:
                break
        return sorted(older)
    if 0 not in chosen:
        chosen[0] = 0
    return sorted(set(chosen))


def _responses(topics: list[str], correct: int) -> list[dict]:
    rows = []
    for number in range(QUESTIONS_PER_TEST):
        topic = topics[number % len(topics)]
        rows.append(
            {
                "question_text": f"{topic} — question {number + 1}",
                "answer": "A" if number < correct else "C",
                "correct_answer": "A",
                "score": 10.0 if number < correct else 0.0,
                "topic": topic,
            }
        )
    return rows


async def _resolve_org(session: AsyncSession, org_arg: str | None) -> Organization:
    if org_arg:
        stmt = select(Organization).where(
            or_(
                Organization.slug == org_arg,
                func.lower(Organization.name) == org_arg.lower(),
            )
        )
        org = (await session.execute(stmt)).scalar_one_or_none()
        if org is None:
            known = (await session.execute(select(Organization.name, Organization.slug))).all()
            lines = "\n".join(f"  - {name} (slug: {slug})" for name, slug in known) or "  (none)"
            raise SystemExit(f"No organization named '{org_arg}'.\nOrganizations:\n{lines}")
        return org

    orgs = (await session.execute(select(Organization).order_by(Organization.created_at))).scalars().all()
    if not orgs:
        raise SystemExit("No organization exists yet. Create one, then run this script with --org.")
    if len(orgs) == 1:
        return orgs[0]

    admin = (
        await session.execute(
            select(User).where(User.role == UserRole.org_admin, User.org_id.is_not(None)).limit(1)
        )
    ).scalar_one_or_none()
    if admin is not None:
        match = next((org for org in orgs if org.id == admin.org_id), None)
        if match is not None:
            print(f"Several organizations found. Using the org admin's organization: {match.name}")
            return match

    lines = "\n".join(f"  - {org.name} (slug: {org.slug})" for org in orgs)
    raise SystemExit(f"Several organizations found. Pass one with --org.\n{lines}")


async def _clear_previous(session: AsyncSession, org_id: uuid.UUID) -> int:
    user_ids = (
        await session.execute(
            select(User.id).where(
                User.org_id == org_id,
                User.role == UserRole.student,
                User.metadata_["demo_seed"].astext == SEED_TAG,
            )
        )
    ).scalars().all()
    if not user_ids:
        return 0

    session_ids = (
        await session.execute(select(QuizSession.id).where(QuizSession.user_id.in_(user_ids)))
    ).scalars().all()
    if session_ids:
        await session.execute(delete(UserResponse).where(UserResponse.session_id.in_(session_ids)))
        await session.execute(delete(TestResult).where(TestResult.session_id.in_(session_ids)))
    await session.execute(delete(TestResult).where(TestResult.user_id.in_(user_ids)))
    await session.execute(delete(QuizSession).where(QuizSession.user_id.in_(user_ids)))
    await session.execute(delete(PerformanceSummary).where(PerformanceSummary.user_id.in_(user_ids)))
    await session.execute(delete(UserStudyPlan).where(UserStudyPlan.user_id.in_(user_ids)))
    await session.execute(delete(StudentCredentials).where(StudentCredentials.user_id.in_(user_ids)))
    await session.execute(delete(User).where(User.id.in_(user_ids)))
    return len(user_ids)


async def _ensure_templates(session: AsyncSession) -> dict[str, StudyPlanTemplate]:
    templates: dict[str, StudyPlanTemplate] = {}
    for spec in SUBJECTS:
        topics = _topics_for(spec["exam"], spec["topics"])
        spec["topics"] = topics
        existing = (
            await session.execute(
                select(StudyPlanTemplate)
                .where(
                    StudyPlanTemplate.exam == spec["exam"],
                    StudyPlanTemplate.duration_months.is_(None),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing is None:
            existing = StudyPlanTemplate(
                id=uuid.uuid4(),
                exam=spec["exam"],
                duration_months=None,
                plan=_plan_text(spec["exam"], spec["subject"], topics),
            )
            session.add(existing)
            await session.flush()
            print(f"Created study plan template {spec['exam']}")
        templates[spec["exam"]] = existing
    return templates


async def seed(org_arg: str | None, count: int, password: str) -> None:
    rng = random.Random(42)
    now = datetime.utcnow()
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        org = await _resolve_org(session, org_arg)
        removed = await _clear_previous(session, org.id)
        if removed:
            print(f"Removed {removed} previous demo students from {org.name}")

        templates = await _ensure_templates(session)
        taken = set((await session.execute(select(StudentCredentials.username))).scalars().all())
        abilities = _abilities(rng, count)
        names = _student_names(count)
        password_hash = hash_password(password)
        password_enc = encrypt_password(password)
        inactive_cutoff = max(8, count // 8)

        created_users = 0
        created_tests = 0
        sample_logins: list[str] = []

        for index in range(count):
            first_name, last_name = names[index]
            phone = str(PHONE_START + index)
            section = ("A", "B", "C", "D")[index % 4]
            inactive = index < inactive_cutoff
            ability = abilities[index]
            user_id = uuid.uuid4()
            username = f"{_slug(first_name)}.{_slug(last_name)}{phone[-4:]}"
            suffix = 2
            while username in taken:
                username = f"{_slug(first_name)}.{_slug(last_name)}{phone[-4:]}-{suffix}"
                suffix += 1
            taken.add(username)

            student = User(
                id=user_id,
                phone=phone,
                email=f"{_slug(first_name)}.{_slug(last_name)}.{phone[-4:]}@cbse10.demo",
                first_name=first_name,
                last_name=last_name,
                role=UserRole.student,
                org_id=org.id,
                created_at=now - timedelta(days=rng.randint(40, 120)),
                metadata_={
                    "class": "10",
                    "section": section,
                    "allocated_exams": ["CBSE Class 10"],
                    "demo_seed": SEED_TAG,
                },
            )
            session.add(student)
            session.add(
                StudentCredentials(
                    id=uuid.uuid4(),
                    user_id=user_id,
                    username=username,
                    hashed_password=password_hash,
                    encrypted_password=password_enc,
                )
            )
            if len(sample_logins) < 5:
                sample_logins.append(username)

            for spec in SUBJECTS:
                template = templates[spec["exam"]]
                topics = spec["topics"]
                session.add(
                    UserStudyPlan(
                        id=uuid.uuid4(),
                        user_id=user_id,
                        template_id=template.id,
                        completed_weeks=list(range(1, rng.randint(2, 6))),
                        current_week=rng.randint(3, 8),
                        created_at=now - timedelta(days=rng.randint(30, 100)),
                    )
                )

                topic_scores: dict[str, dict] = {}
                for topic_index, topic in enumerate(topics):
                    # Spread topics from weak to strong so the chart is not flat.
                    tilt = (-2.4, -1.4, -0.6, 0.0, 0.5, 1.1, 1.6, 2.2)[topic_index]
                    avg = _clamp(ability / 10 + spec["offset"] / 10 + tilt + rng.uniform(-0.35, 0.35), 2.0, 9.6)
                    topic_scores[topic] = {
                        "avg_score": round(avg, 2),
                        "attempts": rng.randint(12, 36),
                        "subject": spec["subject"],
                        "last_updated": now.isoformat(),
                    }
                session.add(
                    PerformanceSummary(
                        id=uuid.uuid4(),
                        user_id=user_id,
                        plan_id=template.id,
                        subject=spec["subject"],
                        avg_theta=round((ability - 50) / 25, 3),
                        total_attempts=sum(item["attempts"] for item in topic_scores.values()),
                        weak_topics=topic_scores,
                        updated_at=now - timedelta(days=rng.randint(0, 10)),
                    )
                )

                for months_ago in _months_for(index, inactive):
                    target = _clamp(
                        ability + spec["offset"] + (5 - months_ago) * 1.2 + rng.uniform(-6, 6),
                        22,
                        98,
                    )
                    correct = max(4, min(QUESTIONS_PER_TEST, round(target / 100 * QUESTIONS_PER_TEST)))
                    taken_at = _when(rng, now, months_ago)
                    session_id = uuid.uuid4()
                    session.add(
                        QuizSession(
                            id=session_id,
                            user_id=user_id,
                            plan_id=template.id,
                            week_number=(index % len(topics)) + 1,
                            test_number=1,
                            theta=round((correct / QUESTIONS_PER_TEST) * 4 - 2, 3),
                            mode="subject",
                            started_at=taken_at - timedelta(minutes=rng.randint(18, 40)),
                            completed_at=taken_at,
                        )
                    )
                    session.add(
                        TestResult(
                            id=uuid.uuid4(),
                            session_id=session_id,
                            user_id=user_id,
                            total_score=float(correct * 10),
                            max_score=float(QUESTIONS_PER_TEST * 10),
                            theta_final=round((correct / QUESTIONS_PER_TEST) * 4 - 2, 3),
                            ai_summary=f"Class 10 {spec['subject']} topic test: {correct}/{QUESTIONS_PER_TEST} correct.",
                            details={"responses": _responses(topics, correct)},
                            created_at=taken_at,
                        )
                    )
                    created_tests += 1

            # A few in-progress tests keep the Active Tests card from reading zero.
            if index < 8:
                spec = SUBJECTS[index % len(SUBJECTS)]
                session.add(
                    QuizSession(
                        id=uuid.uuid4(),
                        user_id=user_id,
                        plan_id=templates[spec["exam"]].id,
                        week_number=1,
                        test_number=1,
                        theta=0.0,
                        mode="subject",
                        started_at=now - timedelta(hours=rng.randint(1, 30)),
                        completed_at=None,
                    )
                )

            created_users += 1
            if created_users % 25 == 0:
                print(f"Prepared {created_users}/{count} students")

        await session.commit()

    await engine.dispose()
    print()
    print(f"Organization : {org.name}")
    print(f"Students     : {created_users} (Class 10, sections A–D)")
    print(f"Tests        : {created_tests} across Science, Mathematics, English, Social Science")
    print(f"Password     : {password}")
    print("Sample logins:")
    for username in sample_logins:
        print(f"  {username}")
    print()
    print("On the org dashboard, use the exam filter and pick one of:")
    for spec in SUBJECTS:
        print(f"  {spec['exam']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Class 10 students and test scores for the org dashboard.")
    parser.add_argument("--org", help="Organization name or slug. Optional when only one org exists.")
    parser.add_argument("--count", type=int, default=100, help="How many students to create (default 100).")
    parser.add_argument("--password", default=SHARED_PASSWORD, help=f"Shared login password (default {SHARED_PASSWORD}).")
    args = parser.parse_args()
    if args.count < 1:
        raise SystemExit("--count must be at least 1")
    asyncio.run(seed(args.org, args.count, args.password))


if __name__ == "__main__":
    main()
