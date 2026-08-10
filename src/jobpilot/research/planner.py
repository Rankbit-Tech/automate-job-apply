"""Explode 'is this role a fit?' into questions that evidence can actually answer.

Without this step the agent fetches the job description and hopes. With it, every fetch
is aimed at a question we can later show the human next to its answer.
"""

from __future__ import annotations

import re
from typing import Any

from jobpilot.models import CandidateProfile
from jobpilot.research.ports import LLMBadOutput, LLMPort
from jobpilot.research.prompts import PLANNER_PROMPT

DEFAULT_MAX_QUESTIONS = 5

QUESTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["questions"],
}

_WHITESPACE = re.compile(r"\s+")


def _normalise(question: str) -> str:
    return _WHITESPACE.sub(" ", question).strip()


def _clean(raw: list[Any], limit: int) -> list[str]:
    """Strip, drop blanks, drop case-insensitive repeats, cap the count."""
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        question = _normalise(item)
        key = question.casefold()
        if not question or key in seen:
            continue
        seen.add(key)
        out.append(question)
        if len(out) == limit:
            break
    return out


async def plan_questions(
    llm: LLMPort,
    *,
    company: str,
    role_title: str,
    profile: CandidateProfile,
    max_questions: int = DEFAULT_MAX_QUESTIONS,
) -> list[str]:
    """Ask the model what it needs to know. Raises LLMBadOutput if it asks nothing useful."""
    prompt = PLANNER_PROMPT.format(
        name=profile.full_name,
        experience=profile.total_experience_decimal,
        location=profile.current_location,
        current_title=profile.current_title or "not stated",
        company=company,
        role_title=role_title,
        max_questions=max_questions,
    )

    raw = await llm.structured(prompt, QUESTION_SCHEMA)
    questions = raw.get("questions")
    if not isinstance(questions, list):
        raise LLMBadOutput(f"planner returned {type(questions).__name__}, expected a list")

    cleaned = _clean(questions, max_questions)
    if not cleaned:
        raise LLMBadOutput("planner returned no usable questions")
    return cleaned
