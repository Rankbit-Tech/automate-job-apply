"""Turning one vague 'is this a fit?' into answerable sub-questions."""

from __future__ import annotations

import pytest

from jobpilot.models import CandidateProfile
from jobpilot.research.fake import FakeLLM
from jobpilot.research.planner import plan_questions
from jobpilot.research.ports import LLMBadOutput


async def plan(llm: FakeLLM, profile: CandidateProfile, **kw: object) -> list[str]:
    return await plan_questions(
        llm, company="Acme", role_title="SOC Analyst", profile=profile, **kw
    )


async def test_returns_the_questions_the_model_proposed(profile: CandidateProfile) -> None:
    llm = FakeLLM([{"questions": ["What seniority is required?", "Is it a 24x7 shift role?"]}])

    assert await plan(llm, profile) == [
        "What seniority is required?",
        "Is it a 24x7 shift role?",
    ]


async def test_question_count_is_capped(profile: CandidateProfile) -> None:
    llm = FakeLLM([{"questions": [f"Question {i}?" for i in range(12)]}])

    assert len(await plan(llm, profile, max_questions=4)) == 4


async def test_blank_and_duplicate_questions_are_dropped(profile: CandidateProfile) -> None:
    llm = FakeLLM(
        [
            {
                "questions": [
                    "What seniority is required?",
                    "   ",
                    "what seniority is required?",
                    "Is a clearance needed?",
                ]
            }
        ]
    )

    assert await plan(llm, profile) == [
        "What seniority is required?",
        "Is a clearance needed?",
    ]


async def test_prompt_carries_the_company_role_and_candidate_context(
    profile: CandidateProfile,
) -> None:
    llm = FakeLLM([{"questions": ["What seniority is required?"]}])

    await plan(llm, profile)

    prompt = llm.prompts[0]
    assert "Acme" in prompt
    assert "SOC Analyst" in prompt
    assert "2.4" in prompt  # the candidate's years of experience


async def test_a_model_that_proposes_nothing_usable_is_an_error(
    profile: CandidateProfile,
) -> None:
    llm = FakeLLM([{"questions": ["", "  "]}])

    with pytest.raises(LLMBadOutput):
        await plan(llm, profile)


async def test_a_missing_questions_key_is_an_error(profile: CandidateProfile) -> None:
    llm = FakeLLM([{"unexpected": "shape"}])

    with pytest.raises(LLMBadOutput):
        await plan(llm, profile)
