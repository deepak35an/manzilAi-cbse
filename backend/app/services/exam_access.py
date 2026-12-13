"""Two-level test access control.

1. Super admin decides which exams/tests an organization may use. Stored in
   ``organizations.config["allowed_exams"]``; a missing key means the
   organization is unrestricted (all tests), an empty list means no tests.
2. Org admin decides which of those each student may use. Stored in
   ``users.metadata["allocated_exams"]``; empty means every test the
   organization has.

A student's effective access is the intersection of both lists.
"""

import uuid
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models.content_registry import ContentAccess, ContentRegistry, SourceType, Visibility
from app.models.organization import Organization
from app.models.quiz import StudyPlanTemplate
from app.models.user import User, UserRole
from app.services.study_plan_utils import (
    EXAM_FAMILY_PREFIXES,
    canonical_exam_key,
    cbse_10_subject_label,
    exam_matches_any,
)
from app.utils.logging import logger

ORG_ALLOWED_EXAMS_KEY = "allowed_exams"
ORG_TEST_TIME_KEY = "test_time_minutes"  # default minutes (legacy scalar)
ORG_TEST_TIME_BY_EXAM_KEY = "test_time_by_exam"  # {exam_key: minutes}
DEFAULT_TEST_TIME_MINUTES = 30
MIN_TEST_TIME_MINUTES = 1
MAX_TEST_TIME_MINUTES = 180

# Shown for allocation even before question banks or plans are uploaded.
PLATFORM_EXAMS: list[str] = [
    "GATE_CSE_PYQ",
    "CUET",
    "CAT",
    "Class 10 CBSE",
    "CBSE_10_MATHEMATICS",
    "CBSE_10_SCIENCE",
    "CBSE_10_ENGLISH",
    "CBSE_10_SOCIAL_SCIENCE",
    "Class 12 CBSE",
]

_UMBRELLA_DISPLAY_KEYS: dict[str, str] = {
    "CUET": "CUET",
    "CBSE_10": "Class 10 CBSE",
    "CBSE_12": "Class 12 CBSE",
}


def org_allowed_exams(org: Optional[Organization]) -> Optional[list[str]]:
    """Exams the super admin granted to ``org``; None means unrestricted."""
    if org is None:
        return None
    value = (org.config or {}).get(ORG_ALLOWED_EXAMS_KEY)
    if value is None:
        return None
    return [str(v) for v in value]


def student_allocated_exams(user: User) -> list[str]:
    return [str(v) for v in ((user.metadata_ or {}).get("allocated_exams") or [])]


def org_can_access_exam(org: Optional[Organization], exam_key: str) -> bool:
    allowed = org_allowed_exams(org)
    return allowed is None or exam_matches_any(allowed, exam_key)


def user_can_access_exam(user: User, exam_key: str) -> bool:
    """Effective access check. Only students are restricted."""
    if user.role != UserRole.student:
        return True
    if not org_can_access_exam(user.organization, exam_key):
        return False
    allocated = student_allocated_exams(user)
    return not allocated or exam_matches_any(allocated, exam_key)


def ensure_exam_access(user: User, exam_key: str) -> None:
    if not user_can_access_exam(user, exam_key):
        raise HTTPException(
            status_code=403,
            detail=f"You do not have access to '{exam_label(exam_key)}'. Please contact your organization.",
        )


def exam_label(key: str) -> str:
    canonical = canonical_exam_key(key)
    if canonical == "GATE_CSE_PYQ":
        return "GATE CSE"
    if canonical == "CUET":
        return "CUET (all subjects)"
    if canonical == "CBSE_10":
        return "CBSE Class 10 (all subjects)"
    if canonical == "CBSE_12":
        return "CBSE Class 12 (all subjects)"
    if canonical.startswith("CUET_"):
        return "CUET - " + canonical.removeprefix("CUET_").replace("_", " ").title()
    if canonical.startswith("CBSE_10_"):
        return "CBSE Class 10 - " + cbse_10_subject_label(canonical)
    if canonical.startswith("CBSE_12_"):
        return "CBSE Class 12 - " + canonical.removeprefix("CBSE_12_").replace("_", " ").title()
    return key.replace("_", " ")


def exam_group(key: str) -> str:
    canonical = canonical_exam_key(key)
    for family, prefix in EXAM_FAMILY_PREFIXES.items():
        if canonical == family or canonical.startswith(prefix):
            return {"CUET": "CUET", "CBSE_10": "CBSE Class 10", "CBSE_12": "CBSE Class 12"}[family]
    if canonical.startswith("GATE"):
        return "GATE"
    return "Other"


async def exam_catalog(db: AsyncSession, org_id: Optional[uuid.UUID] = None) -> list[dict]:
    """All selectable exams/tests: platform list + plan templates + PYQ banks.

    When ``org_id`` is given, PYQ subfolders are limited to content visible to
    that organization. Returns ``[{key, label, group}]`` deduplicated by
    canonical key, umbrella entries first within each group.
    """
    template_rows = await db.execute(select(StudyPlanTemplate.exam).distinct())
    template_keys = [k for k in template_rows.scalars().all() if k]

    stmt = select(ContentRegistry.subfolder).where(ContentRegistry.source_type == SourceType.pyq)
    if org_id is not None:
        stmt = stmt.outerjoin(ContentAccess).where(
            or_(ContentRegistry.visibility == Visibility.global_, ContentAccess.org_id == org_id)
        )
    subfolder_rows = await db.execute(stmt.distinct())
    subfolders = [s for s in subfolder_rows.scalars().all() if s]

    by_canonical: dict[str, str] = {}
    for key in [*PLATFORM_EXAMS, *template_keys, *subfolders]:
        canonical = canonical_exam_key(key)
        by_canonical.setdefault(canonical, _UMBRELLA_DISPLAY_KEYS.get(canonical, key))

    items = [
        {"key": key, "label": exam_label(key), "group": exam_group(key)}
        for key in by_canonical.values()
    ]
    items.sort(key=lambda i: (
        i["group"],
        canonical_exam_key(i["key"]) not in EXAM_FAMILY_PREFIXES,
        i["label"],
    ))
    return items


async def org_exam_catalog(db: AsyncSession, org: Organization) -> list[dict]:
    """Catalog entries this organization is allowed to hand out to students."""
    return [item for item in await exam_catalog(db, org.id) if org_can_access_exam(org, item["key"])]


async def set_org_allowed_exams(
    db: AsyncSession, org_id: str, allowed_exams: Optional[list[str]]
) -> Organization:
    """Super admin: restrict an organization to ``allowed_exams`` (None = all)."""
    result = await db.execute(select(Organization).where(Organization.id == uuid.UUID(org_id)))
    org = result.scalar_one_or_none()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    config = dict(org.config or {})
    if allowed_exams is None:
        config.pop(ORG_ALLOWED_EXAMS_KEY, None)
    else:
        known = {canonical_exam_key(i["key"]) for i in await exam_catalog(db)}
        cleaned = list(dict.fromkeys(e.strip() for e in allowed_exams if e and e.strip()))
        unknown = [e for e in cleaned if canonical_exam_key(e) not in known]
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown exams: {', '.join(unknown)}")
        config[ORG_ALLOWED_EXAMS_KEY] = cleaned
    org.config = config
    flag_modified(org, "config")
    await db.flush()
    logger.info("org_exam_access_updated", org_id=org_id, allowed_exams=config.get(ORG_ALLOWED_EXAMS_KEY))
    return org


def validate_student_allocation(org: Optional[Organization], allocated: list[str]) -> None:
    """Org admin may only allocate exams their organization has access to."""
    denied = [e for e in allocated if not org_can_access_exam(org, e)]
    if denied:
        raise HTTPException(
            status_code=400,
            detail=f"Your organization does not have access to: {', '.join(denied)}",
        )


def _clamp_test_minutes(raw) -> Optional[int]:
    try:
        minutes = int(raw)
    except (TypeError, ValueError):
        return None
    if minutes < MIN_TEST_TIME_MINUTES:
        return None
    return min(minutes, MAX_TEST_TIME_MINUTES)


def org_default_test_time_minutes(org: Optional[Organization]) -> int:
    """Organization-wide default countdown (used when an exam has no override)."""
    if not org:
        return DEFAULT_TEST_TIME_MINUTES
    minutes = _clamp_test_minutes((org.config or {}).get(ORG_TEST_TIME_KEY))
    return minutes if minutes is not None else DEFAULT_TEST_TIME_MINUTES


def org_test_time_by_exam_map(org: Optional[Organization]) -> dict[str, int]:
    """Return cleaned per-exam minute overrides from org config."""
    if not org:
        return {}
    raw = (org.config or {}).get(ORG_TEST_TIME_BY_EXAM_KEY) or {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for key, value in raw.items():
        if not key or not isinstance(key, str):
            continue
        minutes = _clamp_test_minutes(value)
        if minutes is not None:
            out[canonical_exam_key(key.strip())] = minutes
    return out


def org_test_time_minutes(org: Optional[Organization], exam: Optional[str] = None) -> int:
    """Countdown minutes for an exam; falls back to org default then 30."""
    default = org_default_test_time_minutes(org)
    if not exam:
        return default
    by_exam = org_test_time_by_exam_map(org)
    key = canonical_exam_key(exam)
    if key in by_exam:
        return by_exam[key]
    # CUET subject keys share the CUET umbrella override when present
    if key.startswith("CUET_") and "CUET" in by_exam:
        return by_exam["CUET"]
    if key.startswith("CBSE_10_") and "CBSE_10" in by_exam:
        return by_exam["CBSE_10"]
    if key.startswith("CBSE_12_") and "CBSE_12" in by_exam:
        return by_exam["CBSE_12"]
    return default


async def resolve_test_time_minutes(
    db: AsyncSession, user: User, exam: Optional[str] = None
) -> int:
    """Resolve the student's org test duration for a specific exam."""
    if not user.org_id:
        return DEFAULT_TEST_TIME_MINUTES
    result = await db.execute(select(Organization).where(Organization.id == user.org_id))
    org = result.scalar_one_or_none()
    return org_test_time_minutes(org, exam)


def _validate_minutes(minutes: int) -> int:
    if minutes < MIN_TEST_TIME_MINUTES or minutes > MAX_TEST_TIME_MINUTES:
        raise HTTPException(
            status_code=400,
            detail=f"Test time must be between {MIN_TEST_TIME_MINUTES} and {MAX_TEST_TIME_MINUTES} minutes.",
        )
    return minutes


async def set_org_test_times(
    db: AsyncSession,
    org_id: uuid.UUID,
    default_minutes: Optional[int] = None,
    exam_times: Optional[dict[str, int]] = None,
) -> tuple[int, dict[str, int]]:
    """Org admin: set default and/or per-exam test durations."""
    result = await db.execute(select(Organization).where(Organization.id == org_id))
    org = result.scalar_one_or_none()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    config = dict(org.config or {})

    if default_minutes is not None:
        config[ORG_TEST_TIME_KEY] = _validate_minutes(default_minutes)

    if exam_times is not None:
        cleaned: dict[str, int] = {}
        for key, value in exam_times.items():
            if not key or not str(key).strip():
                continue
            cleaned[canonical_exam_key(str(key).strip())] = _validate_minutes(int(value))
        config[ORG_TEST_TIME_BY_EXAM_KEY] = cleaned

    org.config = config
    flag_modified(org, "config")
    await db.flush()
    default = org_default_test_time_minutes(org)
    by_exam = org_test_time_by_exam_map(org)
    logger.info(
        "org_test_time_updated",
        org_id=str(org_id),
        default_test_time_minutes=default,
        exam_times=by_exam,
    )
    return default, by_exam


async def org_settings_exam_rows(db: AsyncSession, org: Organization) -> list[dict]:
    """Exams this org can configure, each with its effective test time."""
    catalog = await org_exam_catalog(db, org)
    by_exam = org_test_time_by_exam_map(org)
    default = org_default_test_time_minutes(org)
    rows: list[dict] = []
    seen: set[str] = set()
    for item in catalog:
        key = canonical_exam_key(item["key"])
        if key in seen:
            continue
        seen.add(key)
        rows.append({
            "exam": key,
            "label": item.get("label") or key.replace("_", " "),
            "test_time_minutes": by_exam.get(key, default),
            "is_custom": key in by_exam,
        })
    return rows
