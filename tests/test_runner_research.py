"""The research step inside the pipeline, tested without a browser.

`_research_and_reconcile` is a deliberate seam: it takes the posting text the role picker
already fetched, so the pipeline never downloads the same page twice, and it can be tested
with no Chromium and no network.
"""

from __future__ import annotations

from jobpilot.config import Settings
from jobpilot.models import Application, CandidateProfile, FitLevel, JobMatch
from jobpilot.pipeline.reconcile import Agreement
from jobpilot.pipeline.runner import PipelineRunner
from jobpilot.research.fake import FakeLLM
from jobpilot.store.repository import ApplicationRepository

JD = "Monitor the SIEM around the clock and triage alerts raised by detection engineering."

PLAN = {"questions": ["What seniority is required?"]}


def verdict(fit: str, confidence: float = 0.8) -> dict[str, object]:
    return {
        "fit": fit,
        "confidence": confidence,
        "summary": "Decided.",
        "claims": [
            {
                "text": "Monitor the SIEM and triage alerts raised by detection engineering.",
                "evidence_ids": ["e1"],
            }
        ],
    }


def application() -> Application:
    return Application(company="Acme", careers_url="https://acme.test")


def match() -> JobMatch:
    return JobMatch(title="SOC Analyst", url="https://acme.test/jobs/1", fit=FitLevel.HIGH)


def runner(
    settings: Settings,
    profile: CandidateProfile,
    repo: ApplicationRepository,
    llm: object | None = None,
) -> PipelineRunner:
    return PipelineRunner(settings, profile, repo, llm=llm)


async def test_without_a_model_the_pipeline_is_untouched(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    app = application()

    result = await runner(settings, profile, repo)._research_and_reconcile(app, match(), JD)

    assert app.research is None
    assert app.notes == []
    assert result.agreement is Agreement.UNAVAILABLE
    assert result.fit is FitLevel.HIGH


async def test_an_agreeing_verdict_is_stored_and_noted(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    llm = FakeLLM([PLAN, verdict("high")])
    app = application()

    result = await runner(settings, profile, repo, llm)._research_and_reconcile(app, match(), JD)

    assert app.research is not None
    assert app.research.verdict is not None
    assert result.agreement is Agreement.AGREE
    assert not result.needs_review
    assert any("agrees" in n for n in app.notes)


async def test_a_disagreement_is_flagged_but_does_not_change_the_fit(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    llm = FakeLLM([PLAN, verdict("none")])
    app = application()
    role = match()

    result = await runner(settings, profile, repo, llm)._research_and_reconcile(app, role, JD)

    assert result.needs_review
    assert result.fit is FitLevel.HIGH  # the keyword classifier still decides
    assert role.fit is FitLevel.HIGH  # and the match itself is not rewritten
    assert any("research says none" in n for n in app.notes)


async def test_a_bug_in_research_never_costs_a_fill(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    """Research is an enrichment. If it explodes, the row still gets filled."""

    class BrokenLLM:
        name = "broken"

        async def structured(self, prompt: str, schema: dict[str, object]) -> dict[str, object]:
            raise TypeError("someone changed the signature")

    app = application()

    result = await runner(settings, profile, repo, BrokenLLM())._research_and_reconcile(
        app, match(), JD
    )

    assert app.research is None
    assert result.fit is FitLevel.HIGH
    assert result.agreement is Agreement.UNAVAILABLE


async def test_an_empty_posting_spends_no_quota(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    llm = FakeLLM([])  # any call at all would trip the empty script
    app = application()

    await runner(settings, profile, repo, llm)._research_and_reconcile(app, match(), "")

    assert app.research is None
    assert llm.usage.calls == 0


async def test_the_posting_is_not_downloaded_a_second_time(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    """The text comes from the role picker, so research adds no navigation."""
    llm = FakeLLM([PLAN, verdict("high")])
    app = application()

    await runner(settings, profile, repo, llm)._research_and_reconcile(app, match(), JD)

    assert app.research is not None
    assert app.research.evidence[0].url == "https://acme.test/jobs/1"
    assert "SIEM" in app.research.evidence[0].snippet
