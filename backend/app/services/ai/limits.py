"""Three-level control over LLM usage, enforced before every Gemini call.

1. Platform: the super admin can switch AI off for everyone
   (``platform_settings["ai_enabled"]``; a missing row means on).
2. Organization: the super admin can switch AI off for an organization and cap
   its monthly tokens (``organizations.config["ai_enabled"]`` and
   ``["ai_monthly_token_limit"]``).
3. Student: the org admin can switch AI off for a student and cap their monthly
   tokens (``users.metadata["ai_enabled"]`` and ``["ai_monthly_token_limit"]``).
   Students without their own cap use the organization's default
   (``organizations.config["ai_default_student_limit"]``).

Limits are total tokens (input + output) per calendar month (UTC), counted from
``ai_usage_logs``. A limit of ``None`` means unlimited. The check runs before a
call, so the call that crosses a limit is allowed to finish; the next one is
refused.
"""
import uuid
from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models.ai_usage import AiUsageLog
from app.models.organization import Organization
from app.models.platform_setting import PlatformSetting
from app.models.user import User, UserRole
from app.utils.logging import logger

PLATFORM_AI_ENABLED_KEY = "ai_enabled"
AI_ENABLED_KEY = "ai_enabled"
AI_LIMIT_KEY = "ai_monthly_token_limit"
ORG_DEFAULT_STUDENT_LIMIT_KEY = "ai_default_student_limit"

MAX_TOKEN_LIMIT = 1_000_000_000_000


class AiAccessDenied(RuntimeError):
    """The caller is not allowed to use AI right now (switched off or over its limit)."""


def month_start(now: Optional[datetime] = None) -> datetime:
    now = now or datetime.utcnow()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def next_reset(now: Optional[datetime] = None) -> datetime:
    start = month_start(now)
    return start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)


def _limit(raw) -> Optional[int]:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def validate_limit(limit: Optional[int]) -> Optional[int]:
    if limit is None:
        return None
    if limit < 1 or limit > MAX_TOKEN_LIMIT:
        raise HTTPException(status_code=400, detail="Token limit must be a positive number (leave empty for unlimited).")
    return int(limit)


# ---------------------------------------------------------------------------
# reading settings
# ---------------------------------------------------------------------------

def org_ai_settings(org: Optional[Organization]) -> dict:
    config = (org.config if org else None) or {}
    return {
        "ai_enabled": config.get(AI_ENABLED_KEY) is not False,
        "monthly_token_limit": _limit(config.get(AI_LIMIT_KEY)),
        "default_student_limit": _limit(config.get(ORG_DEFAULT_STUDENT_LIMIT_KEY)),
    }


def student_ai_settings(student: User, org: Optional[Organization]) -> dict:
    """``monthly_token_limit`` is the student's own cap; ``effective_limit`` falls back to the org default."""
    meta = student.metadata_ or {}
    own = _limit(meta.get(AI_LIMIT_KEY))
    return {
        "ai_enabled": meta.get(AI_ENABLED_KEY) is not False,
        "monthly_token_limit": own,
        "effective_limit": own if own is not None else org_ai_settings(org)["default_student_limit"],
    }


async def platform_ai_enabled(db: AsyncSession) -> bool:
    row = await db.get(PlatformSetting, PLATFORM_AI_ENABLED_KEY)
    return row is None or row.value is not False


async def month_usage_by_org(db: AsyncSession, org_ids: Optional[list[uuid.UUID]] = None) -> dict[uuid.UUID, int]:
    stmt = (
        select(AiUsageLog.org_id, func.coalesce(func.sum(AiUsageLog.total_tokens), 0))
        .where(AiUsageLog.created_at >= month_start(), AiUsageLog.org_id.isnot(None))
        .group_by(AiUsageLog.org_id)
    )
    if org_ids is not None:
        stmt = stmt.where(AiUsageLog.org_id.in_(org_ids))
    return {oid: int(total) for oid, total in (await db.execute(stmt)).all()}


async def month_usage_by_user(db: AsyncSession, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not user_ids:
        return {}
    stmt = (
        select(AiUsageLog.user_id, func.coalesce(func.sum(AiUsageLog.total_tokens), 0))
        .where(AiUsageLog.created_at >= month_start(), AiUsageLog.user_id.in_(user_ids))
        .group_by(AiUsageLog.user_id)
    )
    return {uid: int(total) for uid, total in (await db.execute(stmt)).all()}


# ---------------------------------------------------------------------------
# writing settings
# ---------------------------------------------------------------------------

async def set_platform_ai_enabled(db: AsyncSession, enabled: bool) -> bool:
    row = await db.get(PlatformSetting, PLATFORM_AI_ENABLED_KEY)
    if row is None:
        db.add(PlatformSetting(key=PLATFORM_AI_ENABLED_KEY, value=bool(enabled)))
    else:
        row.value = bool(enabled)
        row.updated_at = datetime.utcnow()
    await db.flush()
    logger.info("platform_ai_toggled", enabled=bool(enabled))
    return bool(enabled)


def _set_config(org: Organization, updates: dict) -> None:
    config = dict(org.config or {})
    for key, value in updates.items():
        if value is None:
            config.pop(key, None)
        else:
            config[key] = value
    org.config = config
    flag_modified(org, "config")


async def set_org_ai_limits(
    db: AsyncSession, org_id: str, ai_enabled: bool, monthly_token_limit: Optional[int]
) -> Organization:
    """Super admin: switch AI on/off for an organization and set its monthly cap."""
    try:
        oid = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid org_id format")
    org = (await db.execute(select(Organization).where(Organization.id == oid))).scalar_one_or_none()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    _set_config(org, {
        AI_ENABLED_KEY: None if ai_enabled else False,
        AI_LIMIT_KEY: validate_limit(monthly_token_limit),
    })
    await db.flush()
    logger.info("org_ai_limits_updated", org_id=org_id, ai_enabled=ai_enabled, limit=monthly_token_limit)
    return org


async def set_org_default_student_limit(db: AsyncSession, org: Organization, limit: Optional[int]) -> Organization:
    """Org admin: monthly cap for every student without their own cap."""
    _set_config(org, {ORG_DEFAULT_STUDENT_LIMIT_KEY: validate_limit(limit)})
    await db.flush()
    logger.info("org_default_student_ai_limit_updated", org_id=str(org.id), limit=limit)
    return org


async def set_student_ai_limits(
    db: AsyncSession, student: User, ai_enabled: bool, monthly_token_limit: Optional[int]
) -> User:
    """Org admin: switch AI on/off for a student and set their own monthly cap."""
    meta = dict(student.metadata_ or {})
    if ai_enabled:
        meta.pop(AI_ENABLED_KEY, None)
    else:
        meta[AI_ENABLED_KEY] = False
    limit = validate_limit(monthly_token_limit)
    if limit is None:
        meta.pop(AI_LIMIT_KEY, None)
    else:
        meta[AI_LIMIT_KEY] = limit
    student.metadata_ = meta
    flag_modified(student, "metadata_")
    await db.flush()
    logger.info("student_ai_limits_updated", student_id=str(student.id), ai_enabled=ai_enabled, limit=limit)
    return student


# ---------------------------------------------------------------------------
# enforcement
# ---------------------------------------------------------------------------

def _reset_label() -> str:
    return next_reset().strftime("%d %b %Y")


async def ensure_ai_allowed(db: AsyncSession, user_id: Optional[uuid.UUID], org_id: Optional[uuid.UUID]) -> None:
    """Raise ``AiAccessDenied`` if AI is off or a monthly limit is used up for this caller."""
    if not await platform_ai_enabled(db):
        raise AiAccessDenied("AI features are currently turned off by the platform administrator.")

    user = await db.get(User, user_id) if user_id else None
    if org_id is None and user is not None:
        org_id = user.org_id
    org = await db.get(Organization, org_id) if org_id else None

    if org is not None:
        org_settings = org_ai_settings(org)
        if not org_settings["ai_enabled"]:
            raise AiAccessDenied("AI features are turned off for your organization.")
        org_limit = org_settings["monthly_token_limit"]
        if org_limit is not None:
            used = (await month_usage_by_org(db, [org.id])).get(org.id, 0)
            if used >= org_limit:
                raise AiAccessDenied(
                    f"Your organization has used its monthly AI limit. It resets on {_reset_label()}."
                )

    if user is not None and user.role == UserRole.student:
        settings = student_ai_settings(user, org)
        if not settings["ai_enabled"]:
            raise AiAccessDenied("AI features are turned off for your account. Please contact your organization.")
        limit = settings["effective_limit"]
        if limit is not None:
            used = (await month_usage_by_user(db, [user.id])).get(user.id, 0)
            if used >= limit:
                raise AiAccessDenied(
                    f"You have used your monthly AI limit. It resets on {_reset_label()}."
                )


async def check_ai_access(user_id: Optional[uuid.UUID], org_id: Optional[uuid.UUID]) -> None:
    """``ensure_ai_allowed`` in its own DB session (used by the Gemini gateway).

    A failure to read the settings (e.g. the database is unreachable) is logged
    and the call is allowed, so an infrastructure hiccup does not look like a
    policy decision.
    """
    from app.database import AsyncSessionLocal

    try:
        async with AsyncSessionLocal() as db:
            await ensure_ai_allowed(db, user_id, org_id)
    except AiAccessDenied as exc:
        logger.info(
            "ai_access_denied",
            user_id=str(user_id) if user_id else None,
            org_id=str(org_id) if org_id else None,
            reason=str(exc),
        )
        raise
    except Exception as exc:
        logger.warning("ai_access_check_failed", error=str(exc))
