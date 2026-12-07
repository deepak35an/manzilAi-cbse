"""Tracks the state of AI generations so Gemini is called once per result.

Successful AI output is persisted in PostgreSQL (``TestResult.ai_summary`` /
``PerformanceSummary.ai_report``) and never re-requested. This module only tracks
the *transient* state of a generation in Redis so the app can tell apart:

* ``generating`` -- a call is in flight (don't start another one)
* ``failed``     -- the last attempt failed; wait for the user to click Regenerate
* ``None``       -- nothing recorded

Failures are NEVER written to the database as if they were real content.
"""
from typing import Optional

from app.utils.logging import logger

GENERATING = "generating"
FAILED = "failed"

GENERATING_TTL_SECONDS = 600          # safety net if the worker dies mid-call
FAILED_TTL_SECONDS = 7 * 24 * 3600    # keep "failed" until user regenerates

# Text older versions of the app stored in the DB when Gemini/Ollama failed.
# Treated as "no content" so those rows show a Regenerate button instead.
_FAILURE_PLACEHOLDER_PREFIXES = (
    "Unable to generate summary",
    "Summary generation failed",
    "Unable to generate performance report",
    "Performance report generation failed",
)


def summary_key(session_id: str) -> str:
    return f"ai:summary:{session_id}"


def report_key(user_id) -> str:
    return f"ai:report:{user_id}"


def cuet_report_key(user_id) -> str:
    return f"ai:cuet_report:{user_id}"


def clean_text(text: Optional[str]) -> Optional[str]:
    """Return ``text`` unless it is empty or a stored failure placeholder."""
    if not text or not text.strip():
        return None
    if text.strip().startswith(_FAILURE_PLACEHOLDER_PREFIXES):
        return None
    return text


def _redis():
    try:
        from app.redis_client import get_redis_pool

        return get_redis_pool()
    except Exception:
        return None


async def get_state(key: str) -> Optional[str]:
    r = _redis()
    if r is None:
        return None
    try:
        return await r.get(key)
    except Exception as exc:
        logger.warning("ai_status_get_failed", key=key, error=str(exc))
        return None


async def claim(key: str) -> bool:
    """Atomically mark ``key`` as generating. False if someone else already did."""
    r = _redis()
    if r is None:
        return True  # no Redis -> no de-duplication, but still works
    try:
        return bool(await r.set(key, GENERATING, ex=GENERATING_TTL_SECONDS, nx=True))
    except Exception as exc:
        logger.warning("ai_status_claim_failed", key=key, error=str(exc))
        return True


async def set_failed(key: str) -> None:
    r = _redis()
    if r is None:
        return
    try:
        await r.set(key, FAILED, ex=FAILED_TTL_SECONDS)
    except Exception as exc:
        logger.warning("ai_status_set_failed_error", key=key, error=str(exc))


async def clear(key: str) -> None:
    r = _redis()
    if r is None:
        return
    try:
        await r.delete(key)
    except Exception as exc:
        logger.warning("ai_status_clear_failed", key=key, error=str(exc))
