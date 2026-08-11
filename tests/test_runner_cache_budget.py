"""The runner's use of the cache and the call budget."""

from __future__ import annotations

from jobpilot.config import Settings
from jobpilot.models import CandidateProfile, FitLevel, JobMatch
from jobpilot.pipeline.runner import PipelineRunner
from jobpilot.research.cache import ResearchCache
from jobpilot.research.fake import FakeLLM
from jobpilot.store.repository import ApplicationRepository

JD = "Monitor the SIEM around the clock and triage alerts raised by detection engineering."
PLAN = {"questions": ["What seniority is required?"]}
VERDICT = {
    "fit": "high",
    "confidence": 0.8,
    "summary": "Decided.",
    "claims": [
        {
            "text": "Monitor the SIEM and triage alerts raised by detection engineering.",
            "evidence_ids": ["e1"],
        }
    ],
}


def application():
    from jobpilot.models import Application

    return Application(company="Acme", careers_url="https://acme.test")


def match() -> JobMatch:
    return JobMatch(title="SOC Analyst", url="https://acme.test/jobs/1", fit=FitLevel.HIGH)


async def test_a_second_run_is_served_from_the_cache_and_spends_nothing(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    llm = FakeLLM([PLAN, VERDICT])  # exactly one run's worth of answers
    runner = PipelineRunner(settings, profile, repo, llm=llm)

    first = application()
    await runner._research_and_reconcile(first, match(), JD)
    second = application()
    await runner._research_and_reconcile(second, match(), JD)

    assert first.research is not None
    assert second.research is not None
    assert llm.usage.calls == 2  # the second run asked the model nothing


async def test_the_cached_dossier_carries_the_same_verdict(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    llm = FakeLLM([PLAN, VERDICT])
    runner = PipelineRunner(settings, profile, repo, llm=llm)

    await runner._research_and_reconcile(application(), match(), JD)
    second = application()
    await runner._research_and_reconcile(second, match(), JD)

    assert second.research is not None and second.research.verdict is not None
    assert second.research.verdict.fit is FitLevel.HIGH


async def test_disabling_the_cache_makes_the_second_run_pay_again(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    settings.research.cache_days = 0
    llm = FakeLLM([PLAN, VERDICT, PLAN, VERDICT])
    runner = PipelineRunner(settings, profile, repo, llm=llm)

    await runner._research_and_reconcile(application(), match(), JD)
    await runner._research_and_reconcile(application(), match(), JD)

    assert llm.usage.calls == 4


async def test_the_call_budget_stops_research_without_stopping_the_row(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    """Hitting the cap degrades research. It must never fail the application."""
    settings.research.max_calls_per_run = 1
    settings.research.cache_days = 0
    llm = FakeLLM([PLAN, VERDICT])
    runner = PipelineRunner(settings, profile, repo, llm=llm)

    app = application()
    result = await runner._research_and_reconcile(app, match(), JD)

    assert app.research is not None
    assert app.research.degraded
    assert result.fit is FitLevel.HIGH  # the keyword classifier still decided


async def test_a_zero_budget_means_no_model_call_at_all(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    settings.research.max_calls_per_run = 0
    settings.research.cache_days = 0
    llm = FakeLLM([])
    runner = PipelineRunner(settings, profile, repo, llm=llm)

    await runner._research_and_reconcile(application(), match(), JD)

    assert llm.usage.calls == 0


async def test_a_degraded_result_is_not_cached(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    """Otherwise a quota failure would be served back for a fortnight."""
    settings.research.max_calls_per_run = 0
    runner = PipelineRunner(settings, profile, repo, llm=FakeLLM([]))
    await runner._research_and_reconcile(application(), match(), JD)

    assert ResearchCache(settings.db_path).get("Acme", "https://acme.test/jobs/1") is None
