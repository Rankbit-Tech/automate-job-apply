"""The only code path in the project that clicks a submit button.

It cannot run without a `HumanConfirmation`, which is minted in exactly one place: the
dashboard's confirm endpoint, in response to a click. There is no flag, env var or CLI
option that reaches this module.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from playwright.async_api import Page

from jobpilot.browser import adapters
from jobpilot.browser.blockers import detect_block
from jobpilot.browser.filler import apply_actions
from jobpilot.browser.form_scan import scan_best_frame
from jobpilot.browser.locators import resolve_visible
from jobpilot.browser.session import ArtifactWriter, goto
from jobpilot.logging_setup import get_logger
from jobpilot.models import FillPlan, SubmitOutcome, utcnow

log = get_logger(__name__)

_CONFIRM_SOURCE = "dashboard"

_SUCCESS_RE = re.compile(
    r"thank you|thanks for (applying|your application)|"
    r"application (has been )?(received|submitted|sent)|"
    r"successfully (submitted|applied|sent)|we(?:'ve| have) received your application|"
    r"your application (has been|was) (received|submitted)|submitted successfully",
    re.IGNORECASE,
)

_CONFIRM_URL_RE = re.compile(
    r"thank[-_]?you|thanks|confirm|success|submitted|received|complete|applied",
    re.IGNORECASE,
)

_ERROR_SELECTORS = (
    "[aria-invalid='true']",
    ".error:visible",
    ".field-error:visible",
    ".invalid-feedback:visible",
    "[class*='error-message']:visible",
)

_POLL_TIMEOUT_MS = 20_000
_POLL_INTERVAL_MS = 750


@dataclass(frozen=True, slots=True)
class HumanConfirmation:
    """Proof that a person clicked Confirm & Submit for this row."""

    application_id: int
    confirmed_at: datetime
    source: str = _CONFIRM_SOURCE
    note: str = ""

    @classmethod
    def from_dashboard(cls, application_id: int, note: str = "") -> HumanConfirmation:
        return cls(application_id=application_id, confirmed_at=utcnow(), note=note)


class MissingConfirmationError(RuntimeError):
    """Raised when something tries to submit without a human's click."""


async def submit_application(
    page: Page,
    plan: FillPlan,
    confirmation: HumanConfirmation,
    artifacts: ArtifactWriter,
) -> SubmitOutcome:
    """Replay the saved plan on a fresh page load, then click submit once."""
    if not isinstance(confirmation, HumanConfirmation) or confirmation.source != _CONFIRM_SOURCE:
        raise MissingConfirmationError("submit_application requires a dashboard confirmation")
    if plan.submit is None:
        return SubmitOutcome(ok=False, message="No submit control was recorded for this form.")

    try:
        response = await goto(page, plan.form_url)
    except Exception as exc:
        return SubmitOutcome(ok=False, message=f"Could not reopen the form: {exc}")

    block = await detect_block(page, response.status if response else None)
    if block is not None:
        return SubmitOutcome(ok=False, message=f"Form is now blocked ({block.value}).")

    ats = adapters.by_name(plan.ats)
    scan = await scan_best_frame(page)
    if scan.quality < 3:
        await _reopen_form(page, ats)
        scan = await scan_best_frame(page)
    if scan.quality < 3:
        return SubmitOutcome(
            ok=False,
            message="The application form is no longer on that page — apply manually.",
        )

    await apply_actions(page, plan.actions)

    failed = [a for a in plan.actions if not a.applied]
    screenshot_before = await artifacts.screenshot(page, "pre-submit")
    if failed:
        return SubmitOutcome(
            ok=False,
            message=(
                "Refit failed for "
                + ", ".join(f"{a.field_key}" for a in failed[:5])
                + " — nothing was submitted. Open the form and finish it manually."
            ),
            screenshot_before=screenshot_before,
        )

    submit = await resolve_visible(page, plan.submit)
    try:
        await submit.scroll_into_view_if_needed(timeout=4000)
        await submit.click(timeout=15_000)
    except Exception as exc:
        return SubmitOutcome(
            ok=False,
            message=f"Submit click failed, nothing was sent: {str(exc).splitlines()[0][:200]}",
            screenshot_before=screenshot_before,
        )

    # The click happened. From here the outcome is reported, never retried.
    result = await _await_result(page, plan.form_url)
    screenshot_after = await artifacts.screenshot(page, "post-submit")

    return SubmitOutcome(
        ok=result.accepted,
        message=result.message,
        confirmation_text=result.confirmation_text,
        final_url=page.url,
        screenshot_before=screenshot_before,
        screenshot_after=screenshot_after,
        submitted_at=utcnow() if result.accepted else None,
    )


@dataclass(slots=True)
class _ClickResult:
    accepted: bool
    message: str
    confirmation_text: str | None = None


async def _await_result(page: Page, original_url: str) -> _ClickResult:
    """Poll for a success message, a navigation, or visible validation errors."""
    waited = 0
    while waited < _POLL_TIMEOUT_MS:
        try:
            text = (await page.inner_text("body", timeout=4000))[:20_000]
        except Exception:
            text = ""

        match = _SUCCESS_RE.search(text)
        if match:
            snippet = text[max(0, match.start() - 60) : match.end() + 120].strip()
            return _ClickResult(True, "Application submitted.", snippet)

        # A bare redirect proves nothing — a marketing form that bounces you to the
        # homepage looks identical to a real submission from here. Only a URL that
        # actually says "thank you" counts as confirmation.
        if page.url.rstrip("/") != original_url.rstrip("/") and _CONFIRM_URL_RE.search(page.url):
            return _ClickResult(True, f"Submitted — confirmation page at {page.url}", page.url)

        errors = await _visible_errors(page)
        if errors:
            return _ClickResult(
                False,
                "The form rejected the submission: " + "; ".join(errors[:4]),
            )

        await page.wait_for_timeout(_POLL_INTERVAL_MS)
        waited += _POLL_INTERVAL_MS

    moved = page.url.rstrip("/") != original_url.rstrip("/")
    where = f" The page moved to {page.url}." if moved else ""
    return _ClickResult(
        True,
        "Submit was clicked but the site never confirmed it." + where + " Check the "
        "screenshot and the employer's site before assuming this application went in.",
    )


async def _visible_errors(page: Page) -> list[str]:
    messages: list[str] = []
    for selector in _ERROR_SELECTORS:
        try:
            locator = page.locator(selector)
            for index in range(min(await locator.count(), 4)):
                text = (await locator.nth(index).inner_text(timeout=800)).strip()
                if text:
                    messages.append(text[:120])
        except Exception:
            continue
    return list(dict.fromkeys(messages))


async def _reopen_form(page: Page, ats: adapters.AtsProfile) -> None:
    for selector in adapters.merged_apply_selectors(ats):
        candidate = page.locator(selector).first
        try:
            if await candidate.is_visible(timeout=800):
                await candidate.click(timeout=6000)
                await page.wait_for_timeout(1800)
                return
        except Exception:
            continue
