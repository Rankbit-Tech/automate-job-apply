"""The runner's trace: recorded during a real pass, kept on the row afterwards."""

from __future__ import annotations

from jobpilot.config import Settings
from jobpilot.models import Application, CandidateProfile, FitLevel, JobMatch
from jobpilot.pipeline.runner import PipelineRunner
from jobpilot.research.fake import FakeLLM
from jobpilot.store.repository import ApplicationRepository, EventKind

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


def application() -> Application:
    return Application(company="Acme", careers_url="https://acme.test")


def match() -> JobMatch:
    return JobMatch(title="SOC Analyst", url="https://acme.test/jobs/1", fit=FitLevel.HIGH)


async def test_the_research_step_is_timed(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    runner = PipelineRunner(settings, profile, repo, llm=FakeLLM([PLAN, VERDICT]))
    app = application()

    await runner._research_and_reconcile(app, match(), JD)

    names = [s.name for s in runner.trace_for(app).steps]
    assert "research" in names


async def test_the_step_records_what_the_research_concluded(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    runner = PipelineRunner(settings, profile, repo, llm=FakeLLM([PLAN, VERDICT]))
    app = application()

    await runner._research_and_reconcile(app, match(), JD)

    step = next(s for s in runner.trace_for(app).steps if s.name == "research")
    assert step.detail is not None
    assert "agree" in step.detail.casefold() or "high" in step.detail.casefold()


async def test_a_row_without_research_records_no_research_step(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    runner = PipelineRunner(settings, profile, repo)  # no model at all
    app = application()

    await runner._research_and_reconcile(app, match(), JD)

    assert [s.name for s in runner.trace_for(app).steps] == []


async def test_a_gated_row_records_why_it_was_settled(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    runner = PipelineRunner(settings, profile, repo)
    app = Application(company="Acme", careers_url="https://in.indeed.com/applystart?jk=abc")

    runner.claim_if_human_only(app)

    step = next(s for s in runner.trace_for(app).steps if s.name == "gated")
    assert "indeed" in (step.detail or "").casefold()


async def test_the_trace_is_written_to_the_event_log(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    """The dashboard already shows events; the trace belongs where people will look."""
    from jobpilot.models import CompanyInput

    stored = repo.upsert_from_input(
        CompanyInput(row_index=1, company="Acme", careers_url="https://acme.test")
    )
    assert stored.id is not None

    runner = PipelineRunner(settings, profile, repo, llm=FakeLLM([PLAN, VERDICT]))
    await runner._research_and_reconcile(stored, match(), JD)
    runner.save_trace(stored)

    events = repo.events(stored.id, limit=20)
    assert any(e["kind"] == EventKind.TRACE for e in events)


async def test_saving_a_trace_for_an_unsaved_row_is_harmless(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    runner = PipelineRunner(settings, profile, repo)

    runner.save_trace(application())  # no id yet — must not raise
