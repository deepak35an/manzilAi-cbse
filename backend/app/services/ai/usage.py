"""Per-student LLM token accounting.

``gemini_client.generate_text`` is the single gateway for every Gemini call. It
reports each successful response's ``usageMetadata`` here, and this module stores
one ``AiUsageLog`` row attributed to whoever the call was made for.

Attribution is declared at the call site with ``usage_scope``::

    with usage_scope(user_id=user.id, feature="grading"):
        await generate_grading(...)

Only token COUNTS are stored -- never prompts or responses. Recording failures are
logged and swallowed: usage tracking must never break an AI feature.
"""
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Optional, Union

from app.utils.logging import logger

UUIDLike = Union[str, uuid.UUID, None]


@dataclass(frozen=True)
class UsageScope:
    user_id: Optional[uuid.UUID]
    org_id: Optional[uuid.UUID]
    feature: str


_scope: ContextVar[Optional[UsageScope]] = ContextVar("ai_usage_scope", default=None)


def _as_uuid(value: UUIDLike) -> Optional[uuid.UUID]:
    if value is None or value == "":
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


@contextmanager
def usage_scope(user_id: UUIDLike = None, org_id: UUIDLike = None, feature: str = "other"):
    """Attribute every Gemini call made inside this block to ``user_id``.

    ``org_id`` is optional; when omitted it is looked up from the user.
    Set the scope in the same task that awaits the AI call (asyncio tasks copy the
    context when created, so a scope set before ``create_task`` is NOT reliable
    for work that outlives the request -- set it inside the task function).
    """
    token = _scope.set(UsageScope(_as_uuid(user_id), _as_uuid(org_id), feature))
    try:
        yield
    finally:
        _scope.reset(token)


def current_scope() -> Optional[UsageScope]:
    return _scope.get()


def parse_usage(data: dict) -> dict[str, int]:
    """Extract token counts from a generateContent response body."""
    meta = data.get("usageMetadata") or {}
    prompt = int(meta.get("promptTokenCount") or 0)
    candidates = int(meta.get("candidatesTokenCount") or 0)
    thoughts = int(meta.get("thoughtsTokenCount") or 0)
    output = candidates + thoughts  # thinking tokens are billed as output
    return {
        "input_tokens": prompt,
        "output_tokens": output,
        "thinking_tokens": thoughts,
        "total_tokens": prompt + output,
    }


async def record_usage(data: dict[str, Any], model: str) -> None:
    """Store one usage row for a successful Gemini response. Never raises."""
    try:
        counts = parse_usage(data)
        if counts["total_tokens"] <= 0:
            return

        scope = _scope.get()
        user_id = scope.user_id if scope else None
        org_id = scope.org_id if scope else None
        feature = scope.feature if scope else "other"

        from sqlalchemy import select
        from app.database import AsyncSessionLocal
        from app.models.ai_usage import AiUsageLog
        from app.models.user import User

        async with AsyncSessionLocal() as db:
            if org_id is None and user_id is not None:
                org_id = (
                    await db.execute(select(User.org_id).where(User.id == user_id))
                ).scalar_one_or_none()
            db.add(
                AiUsageLog(
                    id=uuid.uuid4(),
                    user_id=user_id,
                    org_id=org_id,
                    feature=feature,
                    model=model,
                    **counts,
                )
            )
            await db.commit()

        logger.info(
            "ai_usage_recorded",
            feature=feature,
            model=model,
            user_id=str(user_id) if user_id else None,
            **counts,
        )
    except Exception as exc:  # tracking must never break the AI call
        logger.warning("ai_usage_record_failed", error=str(exc))
