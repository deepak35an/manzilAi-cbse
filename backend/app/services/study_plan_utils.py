"""Helpers for week-wise and topic-wise study plan JSON."""

from __future__ import annotations

import json
from typing import Any, Optional


TOPIC_WISE_PLAN_TYPE = "TOPIC_WISE_TESTS"
TOPIC_WISE_TEST_SIZE = 20  # Fixed question count per topic test

# Friendly UI / org allocation labels → canonical StudyPlanTemplate.exam keys.
# Note: "CBSE Class 10" is an umbrella label — students pick a subject plan
# (CBSE_10_MATHEMATICS / SCIENCE / ENGLISH / SOCIAL_SCIENCE) during onboarding.
# The alias below is only a legacy default when a bare CBSE label is resolved.
EXAM_ALIAS: dict[str, str] = {
    "GATE": "GATE_CSE_PYQ",
    "GATE CSE": "GATE_CSE_PYQ",
    "GATE_CSE": "GATE_CSE_PYQ",
    "CBSE": "CBSE_10_SOCIAL_SCIENCE",
    "CBSE Class 10": "CBSE_10_SOCIAL_SCIENCE",
    "Class 10 CBSE": "CBSE_10_SOCIAL_SCIENCE",
    "CBSE_10": "CBSE_10_SOCIAL_SCIENCE",
    "CBSE 10": "CBSE_10_SOCIAL_SCIENCE",
}

# Labels that mean "any CBSE Class 10 subject plan is allowed"
CBSE_10_UMBRELLA_LABELS: set[str] = {
    "CBSE",
    "CBSE Class 10",
    "Class 10 CBSE",
    "CBSE_10",
    "CBSE 10",
}

# ContentRegistry.subfolder values that hold questions for a plan exam key
CONTENT_SUBFOLDER_ALIASES: dict[str, list[str]] = {
    "CBSE_10_SOCIAL_SCIENCE": ["CBSE_10_SOCIAL_SCIENCE", "CBSE_10"],
    "CBSE_10_MATHEMATICS": ["CBSE_10_MATHEMATICS", "CBSE_10"],
    "CBSE_10_SCIENCE": ["CBSE_10_SCIENCE", "CBSE_10"],
    "CBSE_10_ENGLISH": ["CBSE_10_ENGLISH", "CBSE_10"],
    "GATE_CSE_PYQ": ["GATE_CSE_PYQ"],
}


def resolve_exam_key(exam: str) -> str:
    """Map a friendly exam label to the canonical template/content key."""
    return EXAM_ALIAS.get(exam, exam)


def content_subfolders_for_exam(exam_key: str) -> list[str]:
    """Subfolders to search when loading PYQ questions for a plan exam."""
    aliases = CONTENT_SUBFOLDER_ALIASES.get(exam_key)
    if aliases:
        return list(aliases)
    # CBSE_10_* subjects fall back to CBSE_10 bank
    if exam_key.startswith("CBSE_10_"):
        return [exam_key, "CBSE_10"]
    if exam_key.startswith("CBSE_12_"):
        return [exam_key, "CBSE_12"]
    return [exam_key]


CBSE_12_UMBRELLA_LABELS: set[str] = {"Class 12 CBSE", "CBSE Class 12", "CBSE_12", "CBSE 12"}

# Umbrella exam families: a grant of the umbrella covers every subject key
# starting with the prefix (e.g. "CUET" covers "CUET_CHEMISTRY").
EXAM_FAMILY_PREFIXES: dict[str, str] = {
    "CUET": "CUET_",
    "CBSE_10": "CBSE_10_",
    "CBSE_12": "CBSE_12_",
}


def canonical_exam_key(key: str) -> str:
    """Normalise an exam label, subfolder or template key for access checks.

    Umbrella labels collapse to their family ("CBSE Class 10" → "CBSE_10",
    "CUET_PYQ" → "CUET"); other labels go through EXAM_ALIAS.
    """
    k = (key or "").strip()
    if k in CBSE_10_UMBRELLA_LABELS:
        return "CBSE_10"
    if k in CBSE_12_UMBRELLA_LABELS:
        return "CBSE_12"
    if k in ("CUET", "CUET_PYQ"):
        return "CUET"
    return EXAM_ALIAS.get(k, k)


def exam_matches_any(granted: list[str], exam_key: str) -> bool:
    """True if ``exam_key`` is covered by any entry in ``granted``.

    An umbrella grant covers its subjects. A subject grant also matches its
    umbrella, so listings such as the shared ``CBSE_10`` bank stay visible to
    a student allowed only CBSE_10_MATHEMATICS.
    """
    target = canonical_exam_key(exam_key)
    for item in granted:
        grant = canonical_exam_key(item)
        if grant == target:
            return True
        grant_prefix = EXAM_FAMILY_PREFIXES.get(grant)
        if grant_prefix and target.startswith(grant_prefix):
            return True
        target_prefix = EXAM_FAMILY_PREFIXES.get(target)
        if target_prefix and grant.startswith(target_prefix):
            return True
    return False


def exam_allocation_matches(allocated: list[str], exam_key: str) -> bool:
    """True if the student may use exam_key given their allocated_exams (empty = no restriction)."""
    if not allocated:
        return True
    return exam_matches_any(allocated, exam_key)


def cbse_10_subject_label(exam_key: str) -> str:
    """CBSE_10_MATHEMATICS → Mathematics."""
    if exam_key.startswith("CBSE_10_"):
        return exam_key.removeprefix("CBSE_10_").replace("_", " ").title()
    return exam_key.replace("_", " ").title()


def parse_plan_json(raw: str | None) -> dict:
    """Parse a StudyPlanTemplate.plan string (plain JSON or fenced Markdown)."""
    if not raw:
        return {}
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1]
        if "```" in text:
            text = text.rsplit("```", 1)[0]
        text = text.strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def is_topic_wise_plan(plan_obj: dict | None = None, raw: str | None = None) -> bool:
    """True when the plan uses TOPIC_WISE_TESTS instead of a week roadmap."""
    obj = plan_obj if plan_obj is not None else parse_plan_json(raw)
    if not obj:
        return False
    if obj.get("plan_type") == TOPIC_WISE_PLAN_TYPE:
        return True
    # Heuristic: topic list present and no roadmap weeks
    topics = obj.get("topics")
    roadmap = obj.get("roadmap")
    return isinstance(topics, list) and topics and not roadmap


def get_topic_by_sequence(plan_obj: dict, sequence: int) -> Optional[dict]:
    """Return the topic entry whose sequence matches (1-based)."""
    topics = plan_obj.get("topics") or []
    for item in topics:
        if not isinstance(item, dict):
            continue
        if item.get("sequence") == sequence:
            return item
    # Fallback: treat list order as sequence
    if 1 <= sequence <= len(topics) and isinstance(topics[sequence - 1], dict):
        return topics[sequence - 1]
    return None


def topic_to_match_target(topic: dict) -> dict:
    """Build a match_questions_for_targets target from a topic-wise plan entry."""
    subtopics = topic.get("subtopics") or []
    if isinstance(subtopics, list) and subtopics and isinstance(subtopics[0], dict):
        names = [s.get("name") or s.get("subtopic") or "" for s in subtopics]
    else:
        names = [s for s in subtopics if isinstance(s, str)]
    return {
        "subject": (topic.get("subject") or "").lower().strip(),
        "topic": (topic.get("topic") or "").lower().strip(),
        "subtopics": [s.lower().strip() for s in names if s],
    }


def extract_week_targets(plan_obj: dict, week_number: int) -> list[dict]:
    """Extract match targets from a classic week-wise roadmap entry."""
    targets: list[dict] = []
    week_data = next(
        (w for w in plan_obj.get("roadmap", []) if w.get("week") == week_number),
        None,
    )
    if not week_data:
        return targets
    for sb in week_data.get("subjects", []):
        targets.append({
            "subject": (sb.get("subject") or "").lower().strip(),
            "topic": (sb.get("topic") or "").lower().strip(),
            "subtopics": [s.lower().strip() for s in sb.get("subtopics", []) if s],
        })
    return targets


def extract_targets_for_unit(
    plan_obj: dict,
    unit_number: int,
    *,
    topic_wise: bool | None = None,
) -> tuple[list[dict], list[str], dict[str, Any]]:
    """
    Resolve match targets for a week number or topic sequence.

    Returns (targets, topic_labels, meta) where meta may include topic_id,
    priority, question_count, weightage.
    """
    if topic_wise is None:
        topic_wise = is_topic_wise_plan(plan_obj)

    if topic_wise:
        topic = get_topic_by_sequence(plan_obj, unit_number)
        if not topic:
            return [], [], {}
        label = topic.get("topic") or ""
        return (
            [topic_to_match_target(topic)],
            [label] if label else [],
            {
                "topic_id": topic.get("topic_id"),
                "priority": topic.get("priority", ""),
                "subject": topic.get("subject", ""),
                "question_count": (topic.get("test") or {}).get("question_count")
                or topic.get("question_count"),
                "subtopics": topic.get("subtopics") or [],
            },
        )

    targets = extract_week_targets(plan_obj, unit_number)
    labels = [t["topic"] for t in targets if t.get("topic")]
    week_data = next(
        (w for w in plan_obj.get("roadmap", []) if w.get("week") == unit_number),
        None,
    )
    weightage = week_data.get("weightage", 0) if week_data else 0
    return targets, labels, {"weightage": weightage}


def unit_label(plan_obj: dict | None, unit_number: int, test_number: int = 1) -> str:
    """Human-readable label for a week or topic-unit test (shared across APIs)."""
    if plan_obj and is_topic_wise_plan(plan_obj):
        _, labels, _ = extract_targets_for_unit(plan_obj, unit_number, topic_wise=True)
        return labels[0] if labels else f"Topic {unit_number}"
    return f"W-{unit_number} Test {test_number}"


def resolve_session_test_name(
    plan_obj: dict | None,
    *,
    week_number: int | None,
    test_number: int | None = 1,
    exam_title: str | None = None,
    mode: str | None = None,
) -> str:
    """Canonical display name for a quiz/test session — same string everywhere."""
    if week_number:
        return unit_label(plan_obj, int(week_number), test_number or 1)
    if exam_title:
        return exam_title
    if mode:
        return f"{str(mode).upper()} Evaluation"
    return "Evaluation"


def tests_required_for_plan(plan_obj: dict, duration_months: int | None) -> int:
    """How many sub-tests unlock the unit (week or topic). Topic-wise = 1."""
    if is_topic_wise_plan(plan_obj):
        return 1
    months = duration_months if duration_months is not None else 6
    return 2 if months >= 12 else 3


def total_units_for_template(plan_obj: dict, duration_months: int | None) -> int:
    """Total weeks or topics in the plan."""
    if is_topic_wise_plan(plan_obj):
        topics = plan_obj.get("topics") or []
        return int(plan_obj.get("total_topics") or len(topics))
    months = duration_months if duration_months is not None else 0
    return months * 4


def _question_stable_id(q: dict) -> str:
    """Match quiz_engine._get_question_id for exclude/compare."""
    num = str(q.get("question_number", q.get("id", "")))
    src = q.get("source_file", "")
    if src:
        return f"{src}::{num}"
    return num


def sample_topic_test_questions(
    questions: list[dict],
    *,
    size: int = TOPIC_WISE_TEST_SIZE,
    seed: str | None = None,
    exclude_ids: set[str] | None = None,
) -> list[dict]:
    """Pick up to ``size`` questions for a topic-wise test.

    Prefers questions whose IDs are not in ``exclude_ids`` (previous attempts).
    If not enough fresh questions remain, fills the rest from previously seen ones.
    """
    if not questions:
        return []

    import hashlib
    import random

    rng = random.Random(
        int(hashlib.md5((seed or "topic-test").encode()).hexdigest()[:8], 16)
    )
    excluded = exclude_ids or set()
    fresh = [q for q in questions if _question_stable_id(q) not in excluded]
    seen = [q for q in questions if _question_stable_id(q) in excluded]
    rng.shuffle(fresh)
    rng.shuffle(seen)

    selected = fresh[:size]
    if len(selected) < size:
        selected.extend(seen[: size - len(selected)])
    return selected
