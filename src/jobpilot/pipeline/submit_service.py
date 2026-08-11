"""Human-confirmed submission.

Entered only from the dashboard's confirm endpoints. The status machine does the heavy
lifting: a row can only leave READY_TO_SUBMIT through an atomic compare-and-set, so a
double click, two open tabs, or a re-run cannot submit the same application twice.
"""

from __future__ import annotations

import asyncio

from jobpilot.browser.session import ArtifactWriter, BrowserSession
from jobpilot.browser.submitter import HumanConfirmation, submit_application
from jobpilot.config import Settings
from jobpilot.logging_setup import get_logger
from jobpilot.models import Application, Status, SubmitOutcome, utcnow
from jobpilot.store.repository import ApplicationRepository, EventKind

log = get_logger(__name__)

#: Even a batch confirm stays gentle — these are real applications to real employers.
_MAX_PARALLEL_SUBMITS = 2


class SubmissionService:
    def __init__(self, settings: Settings, repo: ApplicationRepository) -> None:
        self.settings = settings
        self.repo = repo

    async def submit_one(self, application_id: int, note: str = "") -> SubmitOutcome:
        # Check readiness before paying for a browser launch.
        rejection = self._reject_reason(application_id)
        if rejection is not None:
            return rejection
        try:
            async with BrowserSession(self.settings.browser) as browser:
                return await self._submit(browser, application_id, note)
        except Exception as exc:
            # A failure here means the browser never got going or died on teardown, so
            # nothing was sent. Report it as an outcome; never as a 500 to the person
            # who just clicked Confirm & Submit.
            log.exception("Submission could not run for application %d", application_id)
            self._release(application_id)
            return SubmitOutcome(ok=False, message=f"Could not run the browser: {exc}")

    async def submit_many(
        self, application_ids: list[int], note: str = ""
    ) -> dict[int, SubmitOutcome]:
        results: dict[int, SubmitOutcome] = {}
        if not application_ids:
            return results

        semaphore = asyncio.Semaphore(_MAX_PARALLEL_SUBMITS)
        async with BrowserSession(self.settings.browser) as browser:

            async def one(app_id: int) -> None:
                async with semaphore:
                    results[app_id] = await self._submit(browser, app_id, note)

            await asyncio.gather(*(one(i) for i in application_ids), return_exceptions=True)
        return results

    # ---- internals ---------------------------------------------------------------------

    def _release(self, application_id: int) -> None:
        """Hand a row back if it was claimed but never got as far as a submit click."""
        self.repo.compare_and_set_status(
            application_id, Status.SUBMITTING, Status.READY_TO_SUBMIT
        )

    def _reject_reason(self, application_id: int) -> SubmitOutcome | None:
        app = self.repo.get(application_id)
        if app is None:
            return SubmitOutcome(ok=False, message=f"No application with id {application_id}")
        if not app.can_submit:
            return SubmitOutcome(
                ok=False,
                message=f"{app.company} is '{app.status_label()}', not ready to submit.",
            )
        return None

    async def _submit(
        self, browser: BrowserSession, application_id: int, note: str
    ) -> SubmitOutcome:
        rejection = self._reject_reason(application_id)
        if rejection is not None:
            return rejection
        app = self.repo.get(application_id)
        assert app is not None

        # The gate. Only one caller can win this transition.
        if not self.repo.compare_and_set_status(
            application_id, Status.READY_TO_SUBMIT, Status.SUBMITTING
        ):
            return SubmitOutcome(
                ok=False, message="Another submission for this row is already in progress."
            )

        confirmation = HumanConfirmation.from_dashboard(application_id, note)
        self.repo.add_event(
            application_id,
            EventKind.HUMAN_CONFIRMED,
            f"Human clicked Confirm & Submit for {app.company}",
            note or None,
        )

        artifacts = ArtifactWriter(self.settings.artifacts_dir, app.company)
        assert app.fill_plan is not None

        try:
            async with browser.page() as page:
                outcome = await submit_application(page, app.fill_plan, confirmation, artifacts)
        except Exception as exc:
            log.exception("Submission crashed for %s", app.company)
            outcome = SubmitOutcome(ok=False, message=f"Submission failed: {exc}")

        self._record(app, outcome)
        return outcome

    def _record(self, app: Application, outcome: SubmitOutcome) -> None:
        assert app.id is not None
        app.submitted_screenshot_path = outcome.screenshot_after or outcome.screenshot_before

        if outcome.ok:
            app.status = Status.SUBMITTED
            app.submitted_at = outcome.submitted_at or utcnow()
            # An unconfirmed submit stays flagged on the row. The click is irreversible,
            # so the status has to move, but "we could not verify this" must not vanish.
            app.error_message = None if outcome.confirmation_text else outcome.message
            if outcome.confirmation_text is None:
                app.notes.append(outcome.message)
            self.repo.save(app)
            self.repo.add_event(
                app.id, EventKind.SUBMITTED, outcome.message, outcome.confirmation_text
            )
            log.info("Submitted %s — %s", app.company, outcome.message)
            return

        # Nothing was sent: hand the row back so the human can retry or take over.
        app.status = Status.READY_TO_SUBMIT
        app.error_message = outcome.message
        self.repo.save(app)
        self.repo.add_event(app.id, EventKind.SUBMIT_FAILED, outcome.message)
        log.warning("Submit failed for %s — %s", app.company, outcome.message)
