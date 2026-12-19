"""LLM text tasks (grading, summaries, reports) -- served by the hosted Gemini API.

Module name kept for import compatibility. No local model / Ollama is needed:
all calls go through ``gemini_client.generate_text`` which reads the API key from
the ``.env`` file only.
"""
import json
from typing import List

from app.services.ai.gemini_client import GeminiError, generate_text
from app.services.ai.limits import AiAccessDenied
from app.utils.logging import logger

async def generate_grading(
    question_text: str,
    correct_answer: str,
    student_answer: str,
    difficulty: float = 0.5,
    mode: str = "standard",
) -> dict:
    """Grade a student answer using the hosted Gemini API."""
    if mode == "pyq":
        prompt = f"""You are an expert exam grader for competitive exams like GATE.
Grade the following answer according to strict marking rules:
- MCQs: +10 for exactly correct answer, -2.5 for incorrect answer, no partial marking here.
- MSQs (Selective Marking):
    * +10 marks if ALL correct options are selected and NO incorrect ones are selected.
    * +5 marks if any subset of correct options is selected and NO incorrect ones are selected.
    * -2.5 marks if ANY incorrect option is selected, regardless of how many correct ones are selected.
- Do not provide extra marks in case of multiple options being correct.
- The max marks a question can carry is 10 only do not exceed that    
- NAT/Other: +10 for correct, 0 for incorrect.

Question: {question_text}
Correct Answer: {correct_answer}
Student Answer: {student_answer}

Return JSON with keys: "score" (float), "explanation" (brief internal reasoning).
Return ONLY the JSON object."""
    else:
        prompt = f"""
You are a STRICT exam grader. Your goal is to assign fair and consistent marks.

Question: {question_text}
Correct Answer: {correct_answer}
Student Answer: {student_answer}
Difficulty: {difficulty}

GRADING RULES (MANDATORY)

STEP 1: RELEVANCE CHECK (HARD FILTER)
- If the student answer is completely unrelated to the question, assign:
  score = 0
  explanation = "Answer is irrelevant to the question."
- If the answer is partially related, continue to STEP 2.

STEP 2: CONTENT EVALUATION (ONLY IF RELEVANT)
Evaluate based on:
1. Accuracy (MOST IMPORTANT)
2. Completeness
3. Depth of understanding

SCORING GUIDELINES:
- 9–10: Fully correct, complete, and well-explained
- 7–8: Mostly correct, minor gaps
- 5–6: Partially correct, key concepts missing
- 3–4: Weak understanding, major errors
- 1–2: Barely relevant, mostly incorrect
- 0: Completely incorrect OR irrelevant

IMPORTANT CONSTRAINTS:
- DO NOT give marks for unrelated content
- DO NOT assume missing information
- DO NOT hallucinate correctness
- Be strict and conservative in marking

OUTPUT FORMAT (STRICT JSON ONLY):
{{
  "score": float (0-10),
  "explanation": "Brief justification focusing on relevance and correctness"
}}
"""
    try:
        raw = await generate_text(
            prompt,
            temperature=0.0,
            max_output_tokens=2048,
            json_mode=True,
            timeout=60.0,
        )
        result = json.loads(raw or "{}")
        score = float(result.get("score", 0))
        return {"score": score, "explanation": ""}
    except AiAccessDenied:
        raise  # never silently score a blocked answer as 0
    except Exception as e:
        logger.error("gemini_grading_failed", error=str(e))
        return {"score": 0.0, "explanation": ""}


async def generate_summary(
    responses: List[dict],
    theta_final: float,
    mode: str,
) -> str:
    """Generate a performance summary using the hosted Gemini API."""
    response_summary = []
    for r in responses[:50]:
        response_summary.append({
            "question": r.get("question_text", "")[:100],
            "score": r.get("score", 0),
            "topic": r.get("topic", ""),
        })

    prompt = f"""
You are an expert educational assessment analyst and psychometric evaluation specialist.
Your task is to generate a professional student performance report based ONLY on the provided assessment data. Do not invent or assume information that is not supported by the responses.

Assessment Information
----------------------
Assessment Mode: {mode}
Final Ability Index (Theta): {theta_final:.2f}
Interpretation:
- Higher theta = higher estimated proficiency.
- Base all conclusions on the response data.

Question Performance:
{json.dumps(response_summary, indent=2)}

Instructions
------------
Write a polished assessment report using the EXACT structure below. Use clear section headers and bullet points under each section. Do not write flowing paragraphs.

## Overall Performance
- 2-3 bullet points giving an objective summary of overall performance.
- Interpret the ability index (theta) in plain terms.
- Comment on consistency and confidence based on the response pattern.

## Strengths
- List each strong topic/concept as its own bullet point.
- For each, briefly note the pattern observed (e.g., consistently correct) and what it indicates about understanding.
- Only include topics with a genuine pattern of correct responses.

## Areas Requiring Improvement (Highest Priority)
- List each weak topic as its own bullet point, in priority order (most mistakes first).
- For each topic, briefly explain why it needs attention (e.g., number/pattern of incorrect responses).
- Never list a topic as both a strength and a weakness.

## Personalized Recommendations
- One bullet point per weak topic, formatted as: **Topic** – specific learning strategy + practice approach.
- End with a single-line motivational closing statement as its own bullet.

Writing Style
-------------
- Professional and analytical, like reports from educational testing platforms.
- Objective, evidence-based, and concise.
- Use bullet points under each header — do NOT use paragraph form.
- Keep bullets short (1-2 sentences each).
- Avoid repeating the same idea across sections.
- Avoid generic advice such as "practice more" — always tie advice to specific topics.
- Reference specific topics/concepts from the data whenever possible.
- Keep the entire report between 200 and 320 words.
- Use "##" for section headers exactly as shown above.

Return plain text only (markdown headers and bullets are fine, no other formatting).
""" 
    try:
        summary = (
            await generate_text(
                prompt,
                temperature=0.4,
                max_output_tokens=4096,
                timeout=90.0,
            )
        ).strip()
        if not summary:
            raise GeminiError("AI returned an empty summary")
        logger.info("gemini_summary_generated", length=len(summary))
        return summary
    except Exception as e:
        logger.error(
            "gemini_summary_failed",
            exc_type=type(e).__name__,
            error=str(e) or repr(e),
        )
        # Re-raise: callers must NOT store a failure message as if it were a
        # real summary. They record a "failed" state and offer Regenerate.
        raise


async def generate_performance_report(
    strengths: list[dict],
    weaknesses: list[dict],
) -> str:
    """Generate an AI prose report on strengths and areas for improvement."""
    prompt = f"""
You are an experienced educational coach specializing in personalized learning and student development.
Your task is to write a professional, encouraging, and evidence-based feedback report using ONLY the information provided below.

Student Performance Summary
---------------------------
Top Strengths:
{json.dumps(strengths[:5], indent=2)}

Areas Needing Improvement:
{json.dumps(weaknesses[:5], indent=2)}

Instructions
------------
Write a well-structured report using the EXACT structure below. Use clear section headers and bullet points under each section. Do not write flowing paragraphs or narrative prose.

## Overall Reflection
- 1-2 bullet points giving a positive, balanced overview of the student's performance.
- Acknowledge that the assessment reveals both strengths and opportunities for growth.

## Strengths
- List each strong topic as its own bullet point.
- For each, briefly note what it indicates about the student's understanding.

## Growth Opportunities
- List each weak topic as its own bullet point.
- For each, briefly explain how improving it will strengthen overall performance.
- Do not repeat topics already listed under Strengths.

## Personalized Learning Advice
- One bullet point per weak topic, formatted as: **Topic** – specific strategy (e.g., spaced repetition, targeted practice, progressively harder questions, reviewing mistakes, concept revision).
- End with a single-line motivating closing statement as its own bullet.

Writing Style
-------------
- Professional, supportive, and constructive — like feedback from modern adaptive learning platforms.
- Use bullet points under each header — do NOT use paragraph form.
- Keep bullets short (1-2 sentences each).
- Avoid exaggerated praise.
- Avoid clichés such as "keep up the good work" or "practice makes perfect."
- Avoid repeating the same ideas across sections.
- Mention the actual topic names where appropriate.
- Keep the entire report between 160 and 250 words.
- Use "##" for section headers exactly as shown above.

Return plain text only .
"""

    try:
        report = (
            await generate_text(
                prompt,
                temperature=0.4,
                max_output_tokens=4096,
                timeout=90.0,
            )
        ).strip()
        if not report:
            raise GeminiError("AI returned an empty performance report")
        return report
    except Exception as e:
        logger.error("gemini_performance_report_failed", error=str(e))
        raise  # callers record a "failed" state instead of storing an error string
