"""Gemini API client -- the single gateway to the hosted Gemini LLM.

Every LLM call in the backend (question generation, study plans, JD parsing,
grading, summaries, performance reports) goes through ``generate_text`` so that:

* the API key is read ONLY from settings (i.e. the ``.env`` file / environment),
* the key is sent in the ``x-goog-api-key`` header, never in the URL, so it can
  never leak through logged HTTP errors,
* transient failures (429 / 5xx / timeouts) are retried with backoff,
* the platform / organization / student AI switches and monthly limits are
  enforced (``limits.check_ai_access`` raises ``AiAccessDenied``).
"""
import asyncio
import json
import re
from typing import List, Optional

import httpx
from app.config import settings
from app.services.ai.limits import AiAccessDenied, check_ai_access
from app.services.ai.usage import current_scope, record_usage
from app.utils.logging import logger

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

# HTTP statuses worth retrying (rate limit + transient server-side errors).
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class GeminiError(RuntimeError):
    """Raised when a Gemini call fails. Messages never contain the API key."""


def _model_chain() -> List[str]:
    """Primary model first, then any configured fallbacks (deduplicated)."""
    chain: List[str] = []
    for name in [settings.GEMINI_MODEL, *settings.GEMINI_FALLBACK_MODELS.split(",")]:
        name = name.strip()
        if name and name not in chain:
            chain.append(name)
    return chain


def _endpoint(model: str) -> str:
    return f"{GEMINI_BASE_URL}/{model}:generateContent"


def _extract_text(data: dict) -> str:
    """Pull the visible answer text out of a generateContent response."""
    candidates = data.get("candidates") or []
    if not candidates:
        feedback = data.get("promptFeedback", {})
        raise GeminiError(f"Gemini returned no candidates. Feedback: {feedback}")

    candidate = candidates[0]
    parts = (candidate.get("content") or {}).get("parts") or []
    # Skip "thought" parts emitted by thinking models; join the real text parts.
    text = "".join(
        p.get("text", "") for p in parts if "text" in p and not p.get("thought")
    ).strip()
    if not text:
        raise GeminiError(
            f"Gemini returned an empty response. Finish reason: "
            f"{candidate.get('finishReason', 'UNKNOWN')}"
        )
    return text


async def generate_text(
    prompt: str,
    *,
    temperature: float = 0.3,
    max_output_tokens: int = 8192,
    top_p: Optional[float] = None,
    json_mode: bool = False,
    timeout: float = 60.0,
    retries: int = 3,
) -> str:
    """Send ``prompt`` to Gemini and return the response text.

    Raises ``AiAccessDenied`` if AI is switched off or a monthly limit is used up
    for the current ``usage_scope``, and ``GeminiError`` if the key is missing or
    the call ultimately fails.
    """
    scope = current_scope()
    await check_ai_access(scope.user_id if scope else None, scope.org_id if scope else None)

    api_key = (settings.GEMINI_API_KEY or "").strip()
    if not api_key:
        raise GeminiError(
            "GEMINI_API_KEY is not set. Add it to the backend .env file."
        )

    generation_config: dict = {
        "temperature": temperature,
        "maxOutputTokens": max_output_tokens,
    }
    if top_p is not None:
        generation_config["topP"] = top_p
    if json_mode:
        generation_config["responseMimeType"] = "application/json"

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": generation_config,
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}

    models = _model_chain()
    last_error = "unknown error"
    for model_idx, model in enumerate(models):
        is_last_model = model_idx == len(models) - 1
        # Spend fewer retries on a model if a fallback is still available.
        model_retries = retries if is_last_model else min(retries, 2)

        for attempt in range(1, model_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.post(
                        _endpoint(model), json=payload, headers=headers
                    )

                if response.status_code == 200:
                    if model_idx > 0:
                        logger.warning("gemini_used_fallback_model", model=model)
                    body = response.json()
                    # Count tokens even if the text turns out to be empty/blocked:
                    # the prompt was still consumed.
                    await record_usage(body, model)
                    return _extract_text(body)

                # Do NOT use raise_for_status(): its message embeds the request URL.
                last_error = f"{model} HTTP {response.status_code}: {(response.text or '')[:300]}"
                if response.status_code in (400, 404) and not is_last_model:
                    break  # bad/unknown model name -> try the next model
                if response.status_code not in _RETRYABLE_STATUS:
                    raise GeminiError(f"Gemini API request failed ({last_error})")
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = f"{model} {type(exc).__name__}: network error talking to Gemini"

            if attempt < model_retries:
                delay = 2 ** (attempt - 1)  # 1s, 2s, ...
                logger.warning(
                    "gemini_retrying", model=model, attempt=attempt, delay=delay,
                    reason=last_error,
                )
                await asyncio.sleep(delay)

        if not is_last_model:
            logger.warning(
                "gemini_model_failed__trying_fallback", model=model, reason=last_error
            )

    raise GeminiError(f"Gemini API failed on models {models} ({last_error})")


def _strip_code_fence(text: str) -> str:
    """Remove a leading ```json ... ``` fence if the model added one."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return text


async def extract_questions_from_text(
    text: str,
    source_type: str = "standard",
    subject: Optional[str] = None,
    num_questions: int = 20,
) -> List[dict]:
    """Extract structured questions from markdown text using Gemini."""
    prompt = f"""You are an expert question bank generator. Extract or generate {num_questions} questions from the following text.

Source type: {source_type}
Subject: {subject or "General"}

Return a JSON array of questions. Each question must have:
- "question_number": sequential integer starting at 1
- "type": one of "MCQ", "MSQ", "NAT", "subjective"
- "subject": the broad subject area
- "topic": the topic within the subject
- "subtopic": a more specific subtopic
- "difficulty": float 0.0 to 1.0
- "question": the question text
- "answer": the correct answer
- "a": first option text (for MCQ/MSQ, null for others)
- "b": second option text (for MCQ/MSQ, null for others)
- "c": third option text (for MCQ, null for others)
- "d": fourth option text (for MCQ, null for others)
- "source_chunk": brief excerpt of the source text used

Text:
{text[:8000]}

Return ONLY the JSON array, no other text."""

    try:
        raw = await generate_text(prompt, temperature=0.3, max_output_tokens=8192, timeout=60)
        return json.loads(_strip_code_fence(raw))
    except AiAccessDenied:
        raise
    except Exception as e:
        logger.error("gemini_extraction_failed", error=str(e))
        return []


async def generate_skill_questions(
    skills: List[str],
    difficulty: str = "medium",
    count: int = 10,
) -> List[dict]:
    """Generate skill-targeted questions for job evaluation."""
    diff_map = {"easy": "0.2-0.4", "medium": "0.4-0.7", "hard": "0.7-1.0"}
    diff_range = diff_map.get(difficulty, "0.4-0.7")

    prompt = f"""Generate {count} assessment questions to evaluate the following skills: {', '.join(skills)}.

Difficulty range: {diff_range}
Distribute questions evenly across skills.

Return a JSON array where each question has:
- "question_number": sequential integer starting at 1
- "type": one of "MCQ", "subjective"
- "subject": "Job Skills"
- "topic": the skill being assessed
- "subtopic": specific aspect of the skill
- "difficulty": float in range {diff_range}
- "question": the question text
- "answer": the correct answer
- "a": first option (for MCQ, null for subjective)
- "b": second option (for MCQ, null for subjective)
- "c": third option (for MCQ, null for subjective)
- "d": fourth option (for MCQ, null for subjective)
- "source_chunk": null

Return ONLY the JSON array."""

    try:
        raw = await generate_text(prompt, temperature=0.4, max_output_tokens=8192, timeout=60)
        return json.loads(_strip_code_fence(raw))
    except AiAccessDenied:
        raise
    except Exception as e:
        logger.error("gemini_skill_questions_failed", error=str(e))
        return []


async def parse_job_description(jd_text: str) -> dict:
    """Extract skills and metadata from a job description using Gemini."""
    prompt = f"""Analyze this job description and extract:
1. A list of required skills
2. The experience level (entry/mid/senior)
3. The role title

Job Description:
{jd_text[:4000]}

Return JSON with keys: "skills" (array of strings), "experience_level" (string), "role_title" (string).
Return ONLY the JSON object."""

    try:
        raw = await generate_text(prompt, temperature=0.2, max_output_tokens=2048, timeout=30)
        return json.loads(_strip_code_fence(raw))
    except AiAccessDenied:
        raise
    except Exception as e:
        logger.error("gemini_jd_parse_failed", error=str(e))
        return {"skills": [], "experience_level": "unknown", "role_title": "unknown"}


async def generate_study_plan(
    duration_weeks: int,
    topic_table_str: str,
    topic_proficiency: Optional[dict] = None,
) -> str:
    """Generate a study plan using Gemini based on duration and topic inventory."""
    from prompt import PLAN_PROMPT, PRIORITY_DATA

    proficiency_note = ""
    if topic_proficiency:
        lines = [f"  - {k}: {v}/5" for k, v in topic_proficiency.items()]
        proficiency_note = (
            "\n\nStudent self-reported topic proficiency (1=beginner, 5=expert):\n"
            + "\n".join(lines)
            + "\nPrioritize weaker topics (rated 1-2) in early weeks. "
            "Distribute stronger topics (4-5) across later weeks as revision."
        )

    prompt = PLAN_PROMPT.format(
        duration=duration_weeks,
        topic_table=topic_table_str + proficiency_note,
        priority_data=PRIORITY_DATA
    )
    logger.info("generating_study_plan_gemini", duration=duration_weeks, prompt_len=len(prompt))

    try:
        raw_text = await generate_text(
            prompt,
            temperature=0.1,
            max_output_tokens=16384,
            top_p=0.95,
            timeout=180.0,
        )

        # Attempt to extract JSON block if it exists
        json_match = re.search(r"(\{[\s\S]*\})", raw_text)
        if json_match:
            return json_match.group(1)

        return raw_text
    except AiAccessDenied:
        raise
    except Exception as e:
        logger.error("gemini_plan_failed", error=str(e))
        return json.dumps({
            "error": "LLM_GENERATION_FAILED",
            "message": str(e),
            "roadmap": []
        })
