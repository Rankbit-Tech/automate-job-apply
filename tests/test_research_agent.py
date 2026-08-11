"""The agent, and the promise that it can never take the pipeline down with it."""

from __future__ import annotations

import pytest

from jobpilot.models import CandidateProfile, FitLevel
from jobpilot.research.agent import ResearchAgent
from jobpilot.research.fake import FakeFetcher, FakeLLM
from jobpilot.research.ports import LLMUnavailable, RateLimited
from jobpilot.research.prompts import PROMPT_VERSION

JD_URL = "https://acme.test/jobs/soc-analyst"
JD_PAGE = """
SOC Analyst

We are hiring a SOC Analyst in Pune to monitor our SIEM and triage alerts.

The role needs two years of hands-on experience with incident response tooling.
"""

PLAN = {"questions": ["What seniority is required?"]}
VERDICT = {
    "fit": "high",
    "confidence": 0.8,
    "summary": "Matches a SOC analyst with two years.",
    "claims": [
        {"text": "SOC Analyst in Pune monitoring SIEM and triaging alerts.", "evidence_ids": ["e1"]}
    ],
}


def agent(llm: FakeLLM, pages: dict[str, str] | None = None) -> ResearchAgent:
    return ResearchAgent(llm, FakeFetcher(pages if pages is not None else {JD_URL: JD_PAGE}))


async def test_a_full_run_produces_a_cited_verdict(profile: CandidateProfile) -> None:
    llm = FakeLLM([PLAN, VERDICT])

    dossier = await agent(llm).research(
        company="Acme", role_title="SOC Analyst", role_url=JD_URL, profile=profile
    )

    assert dossier.verdict is not None
    assert dossier.verdict.fit is FitLevel.HIGH
    assert dossier.questions == ["What seniority is required?"]
    assert dossier.evidence[0].id == "e1"
    assert dossier.verdict.claims[0].evidence_ids == ["e1"]
    assert not dossier.degraded
    assert dossier.llm_calls == 2


async def test_the_dossier_records_how_it_was_produced(profile: CandidateProfile) -> None:
    llm = FakeLLM([PLAN, VERDICT])

    dossier = await agent(llm).research(
        company="Acme", role_title="SOC Analyst", role_url=JD_URL, profile=profile
    )

    assert dossier.model == "fake"
    assert dossier.prompt_version == PROMPT_VERSION


async def test_no_api_key_degrades_instead_of_raising(profile: CandidateProfile) -> None:
    llm = FakeLLM([LLMUnavailable("GEMINI_API_KEY is not set")])

    dossier = await agent(llm).research(
        company="Acme", role_title="SOC Analyst", role_url=JD_URL, profile=profile
    )

    assert dossier.degraded
    assert dossier.verdict is None
    assert "GEMINI_API_KEY" in (dossier.degraded_reason or "")


async def test_running_out_of_quota_midway_keeps_what_was_gathered(
    profile: CandidateProfile,
) -> None:
    llm = FakeLLM([PLAN, RateLimited("free tier: 50 requests per day")])

    dossier = await agent(llm).research(
        company="Acme", role_title="SOC Analyst", role_url=JD_URL, profile=profile
    )

    assert dossier.degraded
    assert dossier.verdict is None
    assert dossier.questions == ["What seniority is required?"]
    assert dossier.evidence  # the retrieval was not wasted


async def test_an_empty_page_spends_no_quota_on_a_verdict(profile: CandidateProfile) -> None:
    llm = FakeLLM([PLAN])  # a second call would run off the end of the script

    dossier = await agent(llm, pages={}).research(
        company="Acme", role_title="SOC Analyst", role_url=JD_URL, profile=profile
    )

    assert dossier.degraded
    assert dossier.degraded_reason == "no evidence retrieved"
    assert llm.usage.calls == 1


async def test_an_ungrounded_verdict_is_reported_as_degraded(profile: CandidateProfile) -> None:
    invented = {
        "fit": "high",
        "confidence": 0.99,
        "summary": "Perfect.",
        "claims": [{"text": "They sponsor visas for everyone.", "evidence_ids": ["e1"]}],
    }
    # Two attempts: the agent reflects once when the first verdict is ungrounded, so a
    # posting the model cannot ground gets asked about twice before being given up on.
    llm = FakeLLM([PLAN, invented, invented])

    dossier = await agent(llm).research(
        company="Acme", role_title="SOC Analyst", role_url=JD_URL, profile=profile
    )

    assert dossier.degraded
    assert dossier.degraded_reason == "verdict was not grounded in the evidence"
    assert dossier.rejected_claims[0].reason == "not supported by cited text"
    assert dossier.rounds == 2


async def test_extra_urls_are_researched_after_the_job_description(
    profile: CandidateProfile,
) -> None:
    fetcher = FakeFetcher(
        {JD_URL: JD_PAGE, "https://acme.test/about": "Acme runs an MDR service for banks in India."}
    )
    llm = FakeLLM([PLAN, VERDICT])

    await ResearchAgent(llm, fetcher).research(
        company="Acme",
        role_title="SOC Analyst",
        role_url=JD_URL,
        extra_urls=["https://acme.test/about"],
        profile=profile,
    )

    assert fetcher.requested == [JD_URL, "https://acme.test/about"]


async def test_a_programming_error_is_not_swallowed(profile: CandidateProfile) -> None:
    """Only LLM failures degrade. A bug must still be a bug."""

    class BrokenLLM:
        name = "broken"

        async def structured(self, prompt: str, schema: dict[str, object]) -> dict[str, object]:
            raise TypeError("someone changed the signature")

    with pytest.raises(TypeError):
        await ResearchAgent(BrokenLLM(), FakeFetcher({JD_URL: JD_PAGE})).research(
            company="Acme", role_title="SOC Analyst", role_url=JD_URL, profile=profile
        )
