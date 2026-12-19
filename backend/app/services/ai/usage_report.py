"""Read-side reporting over ``ai_usage_logs`` for the super admin.

Platform-wide and per-organization token usage (input + output), a time series
for charts, and an optional cost estimate.  Only token COUNTS are ever read --
the log never contains prompts or responses.
"""
import uuid
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.ai_usage import AiUsageLog as L
from app.models.organization import Organization
from app.models.user import User, UserRole
from app.services.ai.limits import month_usage_by_org, next_reset, org_ai_settings, platform_ai_enabled


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _pricing() -> dict:
    inp = float(settings.GEMINI_INPUT_PRICE_PER_M or 0)
    out = float(settings.GEMINI_OUTPUT_PRICE_PER_M or 0)
    return {
        "configured": inp > 0 or out > 0,
        "currency": "USD",
        "input_per_million": inp,
        "output_per_million": out,
    }


def _cost(input_tokens: int, output_tokens: int) -> float:
    inp = float(settings.GEMINI_INPUT_PRICE_PER_M or 0)
    out = float(settings.GEMINI_OUTPUT_PRICE_PER_M or 0)
    return round((input_tokens / 1_000_000) * inp + (output_tokens / 1_000_000) * out, 6)


def _aggs():
    return (
        func.coalesce(func.sum(L.input_tokens), 0),
        func.coalesce(func.sum(L.output_tokens), 0),
        func.coalesce(func.sum(L.total_tokens), 0),
        func.count(L.id),
    )


def _usage(inp, out, total, calls) -> dict:
    inp, out = int(inp or 0), int(out or 0)
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "total_tokens": int(total or 0),
        "calls": int(calls or 0),
        "cost": _cost(inp, out),
    }


def _cutoff(days: int) -> datetime | None:
    """``days=0`` means all time."""
    return datetime.utcnow() - timedelta(days=days) if days > 0 else None


def _granularity(days: int) -> str:
    return "day" if 0 < days <= 90 else "month"


def _next_month(d: date) -> date:
    return date(d.year + (1 if d.month == 12 else 0), 1 if d.month == 12 else d.month + 1, 1)


async def _series(db: AsyncSession, conds: list, days: int) -> list[dict]:
    """Zero-filled time series (daily up to 90 days, monthly beyond)."""
    gran = _granularity(days)
    now = datetime.utcnow()
    bucket = func.date_trunc(gran, L.created_at)
    rows = (
        await db.execute(
            select(bucket.label("bucket"), *_aggs()).where(*conds).group_by(bucket)
        )
    ).all()
    data = {(r[0].date() if isinstance(r[0], datetime) else r[0]): r for r in rows if r[0]}

    cutoff = _cutoff(days)
    if gran == "day":
        start = (cutoff or now).date()
        end = now.date()
        step = lambda d: d + timedelta(days=1)  # noqa: E731
        label = lambda d: d.strftime("%b %d")  # noqa: E731
    else:
        if cutoff:
            start = date(cutoff.year, cutoff.month, 1)
        elif data:
            start = min(data)
        else:
            return []
        end = date(now.year, now.month, 1)
        step = _next_month
        label = lambda d: d.strftime("%b %Y")  # noqa: E731

    points = []
    d = start
    while d <= end:
        r = data.get(d)
        u = _usage(r[1], r[2], r[3], r[4]) if r else _usage(0, 0, 0, 0)
        points.append({"bucket": d.isoformat(), "label": label(d), **u})
        d = step(d)
    return points


async def _by_feature(db: AsyncSession, conds: list) -> list[dict]:
    rows = (
        await db.execute(
            select(L.feature, *_aggs())
            .where(*conds)
            .group_by(L.feature)
            .order_by(func.sum(L.total_tokens).desc())
        )
    ).all()
    return [{"feature": r[0], **_usage(*r[1:5])} for r in rows]


# ---------------------------------------------------------------------------
# platform-wide
# ---------------------------------------------------------------------------

async def platform_usage(db: AsyncSession, days: int) -> dict:
    cutoff = _cutoff(days)
    conds = [L.created_at >= cutoff] if cutoff else []

    total_row = (await db.execute(select(*_aggs()).where(*conds))).one()
    totals = _usage(*total_row)

    by_model_rows = (
        await db.execute(
            select(L.model, *_aggs())
            .where(*conds)
            .group_by(L.model)
            .order_by(func.sum(L.total_tokens).desc())
        )
    ).all()

    # Usage per organization (rows tied to an org)
    per_org_rows = (
        await db.execute(
            select(L.org_id, *_aggs(), func.max(L.created_at))
            .where(*conds, L.org_id.isnot(None))
            .group_by(L.org_id)
        )
    ).all()
    usage_by_org = {r[0]: r for r in per_org_rows}

    # Every org (including those with no usage) with its student count
    student_counts = dict(
        (
            await db.execute(
                select(User.org_id, func.count(User.id))
                .where(User.role == UserRole.student, User.org_id.isnot(None))
                .group_by(User.org_id)
            )
        ).all()
    )
    orgs = (await db.execute(select(Organization))).scalars().all()
    month_used = await month_usage_by_org(db)

    org_items = []
    attributed_total = 0
    for org in orgs:
        oid = org.id
        r = usage_by_org.get(oid)
        u = _usage(r[1], r[2], r[3], r[4]) if r else _usage(0, 0, 0, 0)
        attributed_total += u["total_tokens"]
        ai = org_ai_settings(org)
        org_items.append({
            "org_id": str(oid),
            "name": org.name,
            "is_active": bool(org.is_active),
            "students": int(student_counts.get(oid, 0)),
            **u,
            "last_used": r[5].isoformat() if r and r[5] else None,
            "ai_enabled": ai["ai_enabled"],
            "monthly_token_limit": ai["monthly_token_limit"],
            "month_used_tokens": month_used.get(oid, 0),
        })
    for item in org_items:
        item["share_pct"] = (
            round(item["total_tokens"] / totals["total_tokens"] * 100, 1)
            if totals["total_tokens"] else 0.0
        )
    org_items.sort(key=lambda x: x["total_tokens"], reverse=True)

    # Usage not tied to a live org (platform-level generation, deleted orgs)
    sum_in = sum(i["input_tokens"] for i in org_items)
    sum_out = sum(i["output_tokens"] for i in org_items)
    sum_calls = sum(i["calls"] for i in org_items)
    unattributed = _usage(
        max(totals["input_tokens"] - sum_in, 0),
        max(totals["output_tokens"] - sum_out, 0),
        max(totals["total_tokens"] - attributed_total, 0),
        max(totals["calls"] - sum_calls, 0),
    )

    return {
        "period_days": days or None,
        "granularity": _granularity(days),
        "pricing": _pricing(),
        "ai_enabled": await platform_ai_enabled(db),
        "limit_resets_on": next_reset().date().isoformat(),
        "totals": totals,
        "by_feature": await _by_feature(db, conds),
        "by_model": [{"model": r[0] or "unknown", **_usage(*r[1:5])} for r in by_model_rows],
        "organizations": org_items,
        "unattributed": unattributed,
        "series": await _series(db, conds, days),
    }


# ---------------------------------------------------------------------------
# one organization
# ---------------------------------------------------------------------------

async def organization_usage(db: AsyncSession, org_id: str, days: int) -> dict:
    try:
        oid = uuid.UUID(org_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid org_id format")

    org = (
        await db.execute(select(Organization).where(Organization.id == oid))
    ).scalar_one_or_none()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    conds = [L.org_id == oid]
    cutoff = _cutoff(days)
    if cutoff:
        conds.append(L.created_at >= cutoff)

    totals = _usage(*(await db.execute(select(*_aggs()).where(*conds))).one())

    per_user_rows = (
        await db.execute(
            select(L.user_id, *_aggs(), func.max(L.created_at))
            .where(*conds, L.user_id.isnot(None))
            .group_by(L.user_id)
            .order_by(func.sum(L.total_tokens).desc())
            .limit(25)
        )
    ).all()
    user_ids = [r[0] for r in per_user_rows]
    users = {}
    if user_ids:
        users = {
            u.id: u
            for u in (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
        }
    top_users = []
    for r in per_user_rows:
        u = users.get(r[0])
        top_users.append({
            "user_id": str(r[0]),
            "name": u.name if u else "",
            "phone": u.phone if u else "",
            "role": u.role.value if u and hasattr(u.role, "value") else (str(u.role) if u else ""),
            **_usage(*r[1:5]),
            "last_used": r[5].isoformat() if r[5] else None,
        })

    listed = {k: sum(t[k] for t in top_users) for k in ("input_tokens", "output_tokens", "total_tokens", "calls")}
    other = _usage(
        max(totals["input_tokens"] - listed["input_tokens"], 0),
        max(totals["output_tokens"] - listed["output_tokens"], 0),
        max(totals["total_tokens"] - listed["total_tokens"], 0),
        max(totals["calls"] - listed["calls"], 0),
    )

    return {
        "org_id": str(oid),
        "name": org.name,
        "period_days": days or None,
        "granularity": _granularity(days),
        "pricing": _pricing(),
        "totals": totals,
        "by_feature": await _by_feature(db, conds),
        "users": top_users,
        # Question-bank generation, removed students, and users beyond the top 25
        "other": other,
        "series": await _series(db, conds, days),
    }
