"""A platform-gated row should resolve instantly, and say what it needs."""

from __future__ import annotations

from jobpilot.config import Settings
from jobpilot.models import Application, BlockReason, CandidateProfile, Status
from jobpilot.pipeline.runner import PipelineRunner
from jobpilot.store.repository import ApplicationRepository


def runner(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> PipelineRunner:
    return PipelineRunner(settings, profile, repo)


def application(url: str) -> Application:
    return Application(company="Acme", careers_url=url)


def test_an_indeed_apply_url_is_marked_for_you_without_opening_a_browser(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    app = application("https://in.indeed.com/applystart?jk=abc")

    handled = runner(settings, profile, repo).claim_if_human_only(app)

    assert handled is True
    assert app.status is Status.NEEDS_MANUAL
    assert "Indeed" in (app.error_message or "")


def test_a_linkedin_url_is_marked_too(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    app = application("https://www.linkedin.com/jobs/view/1")

    assert runner(settings, profile, repo).claim_if_human_only(app) is True
    assert app.status is Status.NEEDS_MANUAL


def test_an_employer_ats_url_is_left_for_the_pipeline(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    app = application("https://boards.greenhouse.io/stripe/jobs/1")

    assert runner(settings, profile, repo).claim_if_human_only(app) is False
    assert app.status is Status.PENDING


def test_an_indeed_search_url_is_not_claimed(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    app = application("https://in.indeed.com/jobs?q=SOC+Analyst")

    assert runner(settings, profile, repo).claim_if_human_only(app) is False


def test_the_row_records_why_a_human_is_needed(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    app = application("https://in.indeed.com/viewjob?jk=abc")

    runner(settings, profile, repo).claim_if_human_only(app)

    assert app.block_reason is BlockReason.ACCOUNT_REQUIRED
    assert app.processed_at is not None
    assert "open it yourself" in (app.error_message or "").casefold()
