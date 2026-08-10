"""The model's verdict, after the citation guard has been through it."""

from __future__ import annotations

import pytest

from jobpilot.models import CandidateProfile, Evidence, FitLevel
from jobpilot.research.fake import FakeLLM
from jobpilot.research.ports import LLMBadOutput
from jobpilot.research.verdict import Assessment, assess

JD = "We are hiring a SOC Analyst in Pune with two years of experience in SIEM monitoring."


def evidence() -> list[Evidence]:
    return [Evidence(id="e1", url="https://acme.test/jd", snippet=JD)]


async def run(llm: FakeLLM, profile: CandidateProfile) -> Assessment:
    return await assess(
        llm,
        company="Acme",
        role_title="SOC Analyst",
        profile=profile,
        questions=["What seniority is required?"],
        evidence=evidence(),
    )


async def test_a_grounded_verdict_survives_intact(profile: CandidateProfile) -> None:
    llm = FakeLLM(
        [
            {
                "fit": "high",
                "confidence": 0.9,
                "summary": "Direct match.",
                "claims": [
                    {"text": "SOC Analyst role in Pune needing two years.", "evidence_ids": ["e1"]}
                ],
            }
        ]
    )

    result = await run(llm, profile)

    assert result.verdict.fit is FitLevel.HIGH
    assert result.verdict.confidence == 0.9
    assert result.rejected == []
    assert result.is_grounded


async def test_unsupported_claims_are_stripped_from_the_verdict(
    profile: CandidateProfile,
) -> None:
    llm = FakeLLM(
        [
            {
                "fit": "high",
                "confidence": 0.9,
                "summary": "Direct match.",
                "claims": [
                    {"text": "SOC Analyst role in Pune needing two years.", "evidence_ids": ["e1"]},
                    {"text": "The company pays above market rate.", "evidence_ids": ["e1"]},
                ],
            }
        ]
    )

    result = await run(llm, profile)

    assert [c.text for c in result.verdict.claims] == [
        "SOC Analyst role in Pune needing two years."
    ]
    assert result.rejected[0].reason == "not supported by cited text"


async def test_confidence_cannot_exceed_the_share_of_claims_that_survived(
    profile: CandidateProfile,
) -> None:
    """Half the reasoning was invented, so at most half the confidence is earned."""
    llm = FakeLLM(
        [
            {
                "fit": "high",
                "confidence": 0.95,
                "summary": "Direct match.",
                "claims": [
                    {"text": "SOC Analyst role in Pune needing two years.", "evidence_ids": ["e1"]},
                    {"text": "The company pays above market rate.", "evidence_ids": ["e1"]},
                ],
            }
        ]
    )

    result = await run(llm, profile)

    assert result.verdict.confidence == 0.5


async def test_a_verdict_with_nothing_left_is_not_grounded(profile: CandidateProfile) -> None:
    llm = FakeLLM(
        [
            {
                "fit": "high",
                "confidence": 0.99,
                "summary": "Great match.",
                "claims": [{"text": "They sponsor visas for everyone.", "evidence_ids": ["e1"]}],
            }
        ]
    )

    result = await run(llm, profile)

    assert result.verdict.claims == []
    assert result.verdict.confidence == 0.0
    assert not result.is_grounded


async def test_confidence_is_clamped_into_range(profile: CandidateProfile) -> None:
    llm = FakeLLM(
        [
            {
                "fit": "stretch",
                "confidence": 7.5,
                "summary": "Partly a match.",
                "claims": [
                    {"text": "SOC Analyst role in Pune needing two years.", "evidence_ids": ["e1"]}
                ],
            }
        ]
    )

    result = await run(llm, profile)

    assert result.verdict.confidence == 1.0


async def test_an_unknown_fit_value_is_an_error(profile: CandidateProfile) -> None:
    llm = FakeLLM([{"fit": "excellent", "confidence": 0.9, "claims": []}])

    with pytest.raises(LLMBadOutput):
        await run(llm, profile)


async def test_prompt_shows_the_model_each_evidence_id_and_snippet(
    profile: CandidateProfile,
) -> None:
    llm = FakeLLM([{"fit": "none", "confidence": 0.2, "summary": "No.", "claims": []}])

    await run(llm, profile)

    prompt = llm.prompts[0]
    assert "e1" in prompt
    assert "SIEM monitoring" in prompt
    assert "What seniority is required?" in prompt
