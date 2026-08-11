"""Orchestrate the per-company pipeline.

Every company is independent: one bad site fails its own row, gets retried, and the
batch continues. The runner's job ends at READY_TO_SUBMIT — moving past that is the
dashboard's business.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from playwright.async_api import Page

from jobpilot.browser.blockers import HUMAN_MESSAGES
from jobpilot.browser.careers import CareersExplorer, DiscoveryResult
from jobpilot.browser.filler import FormFiller
from jobpilot.browser.session import ArtifactWriter, BrowserSession
from jobpilot.browsing.gated import human_only_reason
from jobpilot.config import Settings
from jobpilot.logging_setup import get_logger
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.matching.resumes import ResumeLibrary, best_resume
from jobpilot.models import (
    Application,
    BlockReason,
    CandidateProfile,
    Channel,
    FitLevel,
    JobMatch,
    ResearchDossier,
    Status,
    utcnow,
)
from jobpilot.pipeline.email_draft import build_email_draft
from jobpilot.pipeline.reconcile import Reconciliation, reconcile
from jobpilot.pipeline.trace import RunTrace, TraceStep
from jobpilot.research.agent import ResearchAgent
from jobpilot.research.budget import CallBudget
from jobpilot.research.cache import ResearchCache
from jobpilot.research.fetcher import TextFetcher
from jobpilot.research.ports import LLMPort
from jobpilot.store.repository import ApplicationRepository, EventKind

log = get_logger(__name__)

#: Blocks where a human simply has to take over.
_MANUAL_BLOCKS = {
    BlockReason.CAPTCHA,
    BlockReason.LOGIN_REQUIRED,
    BlockReason.ACCOUNT_REQUIRED,
    BlockReason.OTP_REQUIRED,
}


@dataclass(slots=True)
class RunSummary:
    started_at: datetime = field(default_factory=utcnow)
    finished_at: datetime | None = None
    processed: int = 0
    ready: int = 0
    email: int = 0
    manual: int = 0
    no_match: int = 0
    errors: int = 0
    researched: int = 0
    disagreements: int = 0

    def as_dict(self) -> dict[str, object]:
        return {
            "processed": self.processed,
            "ready_to_submit": self.ready,
            "email_manual": self.email,
            "needs_manual": self.manual,
            "no_match": self.no_match,
            "errors": self.errors,
            "researched": self.researched,
            "disagreements": self.disagreements,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }


class PipelineRunner:
    def __init__(
        self,
        settings: Settings,
        profile: CandidateProfile,
        repo: ApplicationRepository,
        *,
        llm: LLMPort | None = None,
    ) -> None:
        self.settings = settings
        self.profile = profile
        self.repo = repo
        self.classifier = RoleClassifier(settings.matching)
        self.explorer = CareersExplorer(self.classifier)
        self.filler = FormFiller(profile, settings.resume_path)
        #: Optional. When `data/input/resumes/` holds several CVs, each posting gets the
        #: one whose wording matches it best; otherwise every row gets the single resume.
        self.resumes = ResumeLibrary.from_directory(settings.resumes_dir)
        #: None disables the research pass entirely. Callers build it with
        #: `research.factory.build_llm`, which itself returns None without an API key.
        #: Wrapped in a per-run ceiling so one large batch cannot spend the day's free tier.
        self.llm = (
            CallBudget(llm, limit=settings.research.max_calls_per_run) if llm is not None else None
        )
        self.cache = ResearchCache(settings.db_path) if settings.research.cache_days else None
        #: One trace per row, keyed by identity because a row has no id until it is saved.
        self._traces: dict[int, RunTrace] = {}

    def resume_for(self, description: str) -> Path:
        """The CV to send with this posting.

        Sending a GRC resume to a SOC opening is worse than not applying — the employer
        reads it and concludes you did not read the posting.
        """
        chosen = best_resume(self.resumes, description)
        return chosen.path if chosen else self.settings.resume_path

    def trace_for(self, app: Application) -> RunTrace:
        """The step-by-step record for this row, created on first use."""
        return self._traces.setdefault(id(app), RunTrace())

    def save_trace(self, app: Application) -> None:
        """Append the trace to the event log, where the dashboard already looks."""
        trace = self._traces.get(id(app))
        if not trace or not trace.steps or app.id is None:
            return
        slowest = trace.slowest()
        self.repo.add_event(
            app.id,
            EventKind.TRACE,
            f"{len(trace.steps)} steps in {trace.total_ms / 1000:.1f}s"
            + (f", slowest {slowest.name}" if slowest else ""),
            detail=trace.as_json(),
        )

    async def run(self, applications: list[Application]) -> RunSummary:
        summary = RunSummary()
        if not applications:
            summary.finished_at = utcnow()
            return summary

        self.settings.ensure_dirs()
        semaphore = asyncio.Semaphore(self.settings.browser.concurrency)

        async with BrowserSession(self.settings.browser) as browser:

            async def worker(app: Application) -> None:
                async with semaphore:
                    await self._process_with_retries(browser, app, summary)

            await asyncio.gather(*(worker(a) for a in applications), return_exceptions=True)

        summary.finished_at = utcnow()
        log.info(
            "Run finished: %d processed, %d ready, %d email, %d manual, %d no-match, %d errors",
            summary.processed,
            summary.ready,
            summary.email,
            summary.manual,
            summary.no_match,
            summary.errors,
        )
        return summary

    # ---- per company ------------------------------------------------------------------

    async def _process_with_retries(
        self, browser: BrowserSession, app: Application, summary: RunSummary
    ) -> None:
        attempts = self.settings.pipeline.retries_per_company + 1
        last_error: Exception | None = None

        # Settled without opening a browser at all — no navigation, no retries.
        if self.claim_if_human_only(app):
            self.repo.save(app)
            self.save_trace(app)
            summary.processed += 1
            _tally(summary, app.status)
            return

        for attempt in range(1, attempts + 1):
            app.attempts = attempt
            try:
                async with browser.page() as page:
                    await self._process(page, app, summary)
                summary.processed += 1
                _tally(summary, app.status)
                return
            except Exception as exc:  # one site must never kill the batch
                last_error = exc
                log.warning("%s failed (attempt %d/%d): %s", app.company, attempt, attempts, exc)
                if attempt < attempts:
                    await asyncio.sleep(self.settings.pipeline.retry_backoff_seconds * attempt)

        app.status = Status.ERROR
        app.error_message = str(last_error)[:500] if last_error else "unknown error"
        app.processed_at = utcnow()
        self.repo.save(app)
        if app.id:
            self.repo.add_event(app.id, EventKind.ERROR, app.error_message)
        summary.processed += 1
        summary.errors += 1

    def claim_if_human_only(self, app: Application) -> bool:
        """Settle a platform-gated row immediately. True when this row is now finished.

        Indeed's apply pages sit behind a Cloudflare challenge and Naukri's behind Akamai;
        LinkedIn's terms forbid automated access altogether. Handing those to the filler
        costs three navigations and two retries per row and ends in "navigation failed",
        which reads as a bug. Saying so up front is faster and honest.
        """
        reason = human_only_reason(app.careers_url)
        if reason is None:
            return False

        self.trace_for(app).steps.append(TraceStep(name="gated", detail=reason[:120]))
        app.status = Status.NEEDS_MANUAL
        app.channel = Channel.MANUAL
        app.block_reason = BlockReason.ACCOUNT_REQUIRED
        app.error_message = reason
        app.role_url = app.role_url or app.careers_url
        app.processed_at = utcnow()
        return True

    async def _process(
        self, page: Page, app: Application, summary: RunSummary | None = None
    ) -> None:
        assert app.id is not None
        self.repo.set_status(app.id, Status.RUNNING, message="Processing")
        app.status = Status.RUNNING
        app.error_message = None
        artifacts = ArtifactWriter(self.settings.artifacts_dir, app.company)

        trace = self.trace_for(app)

        async with trace.step("discovery") as step:
            discovery = await self.explorer.discover(page, app.careers_url)
            step.note(
                f"{len(discovery.matches)} candidate role(s)"
                + (f", blocked: {discovery.block}" if discovery.block else "")
            )

        if discovery.block in _MANUAL_BLOCKS:
            self._mark_manual(app, discovery.block, discovery.final_url)
            self.repo.save(app)
            self.save_trace(app)
            return

        async with trace.step("pick role") as step:
            picked = await self._pick_role(page, discovery)
            step.note(f"{picked[0].title} ({picked[0].fit})" if picked else "nothing relevant")

        if picked is None:
            self._mark_no_role(app, discovery)
            self.repo.save(app)
            self.save_trace(app)
            return

        best, description = picked
        app.role_title = best.title
        app.role_url = best.url
        app.fit = best.fit
        app.matched_keywords = best.matched_keywords

        agreement = await self._research_and_reconcile(app, best, description)
        if summary is not None and app.research is not None:
            summary.researched += 1
            if agreement.needs_review:
                summary.disagreements += 1

        resume = self.resume_for(description)
        async with trace.step("fill") as step:
            outcome = await self.filler.prepare(
                page, best.url, company=app.company, role=best.title, resume=resume
            )
            note = outcome.plan.summary() if outcome.plan else f"blocked: {outcome.block}"
            if len(self.resumes.resumes) > 1:
                note += f", resume {resume.stem}"
            step.note(note)

        app.screenshot_path = await artifacts.screenshot(page, f"{best.title}-form")

        if outcome.block is not None:
            if discovery.hr_email:
                self._mark_email(app, discovery, best)
            else:
                self._mark_manual(app, outcome.block, best.url)
            app.notes.extend(outcome.notes)
            app.page_html_path = await artifacts.save_html(page, "blocked-page")
            self.repo.save(app)
            return

        plan = outcome.plan
        assert plan is not None
        app.fill_plan = plan
        app.channel = Channel.FORM
        app.notes = [*app.notes, *outcome.notes, plan.summary()]
        app.processed_at = utcnow()

        if plan.submit is None:
            app.status = Status.NEEDS_MANUAL
            app.block_reason = BlockReason.NO_FORM_FOUND
            app.error_message = "Form filled but no submit button was found."
        elif not plan.looks_like_an_application:
            # A newsletter box or a search field. Marking this ready would show a
            # screenshot, say it is ready, and invite a click that applies to nothing.
            app.status = Status.NEEDS_MANUAL
            app.block_reason = BlockReason.NO_FORM_FOUND
            app.error_message = (
                f"This page has no application form — {len(plan.actions)} field(s) and no "
                f"resume upload, which is a newsletter or search box rather than a job "
                f"application. Open the link and check."
            )
        elif plan.unfilled_required:
            app.status = Status.NEEDS_MANUAL
            app.error_message = "Required fields we could not answer: " + ", ".join(
                plan.unfilled_required[:6]
            )
        else:
            app.status = Status.READY_TO_SUBMIT
            app.error_message = None

        self.repo.save(app)
        if app.id:
            self.repo.add_event(app.id, EventKind.FILLED, plan.summary())
        self.save_trace(app)

    # ---- role selection ---------------------------------------------------------------

    async def _pick_role(
        self, page: Page, discovery: DiscoveryResult
    ) -> tuple[JobMatch, str] | None:
        """Re-score the top candidates against the full posting text, best first.

        Returns the posting text alongside the match so the research pass can reuse it
        instead of downloading the same page a second time.
        """
        for match in discovery.matches[: self.settings.pipeline.max_jobs_per_company + 2]:
            description = await self.explorer.describe(page, match.url)
            if not description:
                return match, ""
            refined = self.classifier.classify(match.title, description)
            if refined.fit is FitLevel.NONE:
                log.debug("Dropped %s after reading the posting: %s", match.title, refined.reason)
                continue
            match.fit = refined.fit
            match.score = refined.score
            match.matched_keywords = refined.matched_keywords
            match.reason = refined.reason
            return match, description
        return None

    # ---- research ---------------------------------------------------------------------

    async def _research_and_reconcile(
        self, app: Application, match: JobMatch, description: str
    ) -> Reconciliation:
        """Attach a dossier and a plain-English note. Never changes the fit."""
        if self.llm is None or not description:
            # Nothing to time — recording an empty step would only add noise.
            app.research = None
            return reconcile(match.fit, None)

        async with self.trace_for(app).step("research") as step:
            app.research = await self._research(app, match, description)

            result = reconcile(
                match.fit,
                app.research,
                min_confidence=self.settings.research.min_confidence,
            )
            step.note(result.note or str(result.agreement))

        if result.note:
            app.notes.append(result.note)
        return result

    async def _research(
        self, app: Application, match: JobMatch, description: str
    ) -> ResearchDossier | None:
        if self.llm is None or not description:
            return None

        max_age = timedelta(days=self.settings.research.cache_days)
        if self.cache is not None:
            cached = self.cache.get(app.company, match.url, max_age=max_age)
            if cached is not None:
                log.debug("research: served from cache for %s / %s", app.company, match.title)
                return cached

        agent = ResearchAgent(
            self.llm,
            TextFetcher({match.url: description}),
            max_questions=self.settings.research.max_questions,
            max_snippets=self.settings.research.max_snippets,
            min_support=self.settings.research.min_support,
        )

        try:
            dossier = await agent.research(
                company=app.company,
                role_title=match.title,
                role_url=match.url,
                profile=self.profile,
            )
        except Exception as exc:
            # The agent already absorbs model and network failures. Anything reaching here
            # is a bug in the research layer, and a bug there must not cost a fill.
            log.warning("Research failed for %s / %s: %s", app.company, match.title, exc)
            return None

        # Only a usable dossier is stored; the cache drops degraded ones itself so a
        # quota failure is not served back for a fortnight.
        if self.cache is not None:
            self.cache.put(app.company, match.url, dossier)
        return dossier

    # ---- status transitions -----------------------------------------------------------

    def _mark_manual(self, app: Application, block: BlockReason | None, url: str) -> None:
        app.status = Status.NEEDS_MANUAL
        app.channel = Channel.MANUAL
        app.block_reason = block
        app.role_url = app.role_url or url or app.careers_url
        app.error_message = HUMAN_MESSAGES.get(block or BlockReason.NO_FORM_FOUND, "")
        app.processed_at = utcnow()

    def _mark_email(
        self, app: Application, discovery: DiscoveryResult, match: JobMatch | None
    ) -> None:
        email = discovery.hr_email
        assert email is not None
        app.status = Status.EMAIL_MANUAL
        app.channel = Channel.EMAIL
        app.email_draft = build_email_draft(
            company=app.company,
            to_email=email,
            profile=self.profile,
            role_title=match.title if match else None,
            source_url=discovery.final_url or app.careers_url,
        )
        app.error_message = None
        app.processed_at = utcnow()

    def _mark_no_role(self, app: Application, discovery: DiscoveryResult) -> None:
        if discovery.block is not None:
            self._mark_manual(app, discovery.block, discovery.final_url)
            return
        if discovery.hr_email:
            self._mark_email(app, discovery, None)
            app.notes.append("No matching opening listed; drafted a general application email.")
            return
        app.status = Status.NO_MATCH
        app.channel = Channel.UNKNOWN
        app.fit = FitLevel.NONE
        app.processed_at = utcnow()


def _tally(summary: RunSummary, status: Status) -> None:
    if status is Status.READY_TO_SUBMIT:
        summary.ready += 1
    elif status is Status.EMAIL_MANUAL:
        summary.email += 1
    elif status is Status.NEEDS_MANUAL:
        summary.manual += 1
    elif status is Status.NO_MATCH:
        summary.no_match += 1
    elif status is Status.ERROR:
        summary.errors += 1
