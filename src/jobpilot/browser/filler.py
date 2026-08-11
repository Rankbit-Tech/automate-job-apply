"""Fill an application form and stop.

Nothing in this module clicks a submit control. `_guard_not_submit` enforces that at
runtime rather than by convention, because "the fill step accidentally submitted" is
the one bug this project cannot ship.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from playwright.async_api import Locator, Page

from jobpilot.browser import adapters, field_rules
from jobpilot.browser.blockers import detect_block
from jobpilot.browser.form_scan import Control, ScanResult, scan_best_frame
from jobpilot.browser.locators import resolve, resolve_visible, spec_for_visible
from jobpilot.browser.session import goto
from jobpilot.logging_setup import get_logger
from jobpilot.models import (
    BlockReason,
    CandidateProfile,
    FieldAction,
    FillPlan,
    LocatorSpec,
)

log = get_logger(__name__)

_SUBMIT_TEXT_RE = re.compile(
    r"submit|send application|finish application|complete application", re.IGNORECASE
)
#: How long resume-parsing ATS forms need before they repaint the fields they filled in.
_RESUME_PARSE_SETTLE_MS = 2500


class SubmitAttemptError(RuntimeError):
    """Raised if the fill path ever tries to activate a submit control."""


@dataclass(slots=True)
class FillOutcome:
    plan: FillPlan | None = None
    block: BlockReason | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.plan is not None and self.block is None


class FormFiller:
    def __init__(self, profile: CandidateProfile, resume_path: Path) -> None:
        self.profile = profile
        self.resume_path = resume_path
        #: Set for the duration of one `prepare` when the caller chose a specific CV.
        self._resume_override: Path | None = None

    def resume_to_use(self, override: Path | None) -> Path:
        """The CV for this posting: the caller's choice, else the configured one."""
        return override or self.resume_path

    async def prepare(
        self,
        page: Page,
        job_url: str,
        company: str = "",
        role: str = "",
        resume: Path | None = None,
    ) -> FillOutcome:
        """Navigate, fill everything we can, and leave the form untouched otherwise.

        `company` and `role` fill the {company}/{role} placeholders in your screening
        answers, so a "Why us?" box gets your words naming the actual employer.

        `resume` picks a CV for this posting only. Callers that pass nothing keep the single
        configured resume, so a user with one CV sees no change.
        """
        self._resume_override = resume
        outcome = FillOutcome()
        context = {
            "company": company,
            "role": role,
            "location": self.profile.current_location,
        }

        try:
            response = await goto(page, job_url)
        except Exception as exc:
            log.info("Could not open %s: %s", job_url, exc)
            outcome.block = BlockReason.NAVIGATION_FAILED
            return outcome

        block = await detect_block(page, response.status if response else None)
        if block is not None:
            outcome.block = block
            return outcome

        ats = await adapters.detect(page)
        if ats.requires_account:
            outcome.block = BlockReason.ACCOUNT_REQUIRED
            outcome.notes.append(ats.note or f"{ats.name} requires an account")
            return outcome

        scan = await scan_best_frame(page)
        if scan.quality < 3:
            await self._open_application_form(page, ats)
            block = await detect_block(page)
            if block is not None:
                outcome.block = block
                return outcome
            scan = await scan_best_frame(page)

        is_application, reason = scan.looks_like_an_application()
        if not is_application:
            outcome.block = BlockReason.NO_FORM_FOUND
            outcome.notes.append(f"No application form here — {reason}.")
            return outcome

        plan = FillPlan(form_url=page.url, ats=ats.name, frame_selector=scan.frame_selector)

        uploaded = await self._upload_resume(page, scan, plan)
        if uploaded:
            # The form may repaint with parsed values; re-read it before typing.
            await page.wait_for_timeout(_RESUME_PARSE_SETTLE_MS)
            scan = await scan_best_frame(page)
            plan.frame_selector = scan.frame_selector

        await self._fill_controls(page, scan, plan, context)

        # Prefer the button we actually saw on the page over a guessed selector.
        scanned_submit = scan.best_submit()
        if scanned_submit is not None:
            plan.submit = LocatorSpec(
                strategy="css",
                value=scanned_submit.selector,
                nth=scanned_submit.nth,
                frame_selector=scan.frame_selector,
            )
            label = scanned_submit.text[:40] or scanned_submit.selector
            plan.notes.append(f"Submit button: {label}")
        else:
            plan.submit = await spec_for_visible(
                page, adapters.merged_submit_selectors(ats), scan.frame_selector
            )
        if plan.submit is None:
            outcome.notes.append("No submit button found — the row cannot be auto-submitted.")

        plan.unfilled_required = _unfilled_required(scan, plan)
        outcome.plan = plan
        outcome.notes.extend(plan.notes)
        return outcome

    # ---- steps -------------------------------------------------------------------------

    async def _open_application_form(self, page: Page, ats: adapters.AtsProfile) -> None:
        """Click the Apply button that reveals the form. Never a submit button."""
        for selector in adapters.merged_apply_selectors(ats):
            candidate = page.locator(selector).first
            try:
                if not await candidate.is_visible(timeout=800):
                    continue
                await _guard_not_submit(candidate)
                await candidate.click(timeout=6000)
                await page.wait_for_timeout(1800)
                return
            except SubmitAttemptError:
                continue
            except Exception:
                continue

    async def _upload_resume(self, page: Page, scan: ScanResult, plan: FillPlan) -> bool:
        resume = self.resume_to_use(self._resume_override)
        if not resume.exists():
            plan.notes.append(f"Resume not found at {resume} — nothing uploaded.")
            return False

        for control in scan.application_controls():
            if control.type != "file":
                continue
            key = field_rules.classify(control)
            if key != field_rules.RESUME:
                continue

            action = FieldAction(
                field_key=field_rules.RESUME,
                kind="upload",
                locator=_spec_for(control, scan.frame_selector),
                value=str(resume),
                label_text=control.display_name,
                required=control.required,
            )
            try:
                await resolve(page, action.locator).set_input_files(str(resume))
                action.applied = True
                plan.resume_uploaded = True
            except Exception as exc:
                action.error = str(exc)[:200]
                plan.notes.append(f"Resume upload failed: {action.error}")
            plan.actions.append(action)
            return action.applied
        plan.notes.append("No resume upload field found on this form.")
        return False

    async def _fill_controls(
        self, page: Page, scan: ScanResult, plan: FillPlan, context: dict[str, str]
    ) -> None:
        controls = [c for c in scan.application_controls() if c.type != "file"]
        radio_groups = _group_radios(controls)

        for control in controls:
            if control.type == "radio":
                continue  # handled per group below
            action = self._action_for(control, scan.frame_selector, context)
            if action is None:
                continue
            await _apply(page, action)
            plan.actions.append(action)

        for group_name, group in radio_groups.items():
            action = self._radio_action(group_name, group, scan.frame_selector, context)
            if action is None:
                continue
            await _apply(page, action)
            plan.actions.append(action)

    # ---- action construction ------------------------------------------------------------

    def _action_for(
        self, control: Control, frame_selector: str | None, context: dict[str, str]
    ) -> FieldAction | None:
        key = field_rules.classify(control)

        if key == field_rules.MARKETING:
            return None
        if key == field_rules.DEMOGRAPHIC:
            return None

        if control.type == "checkbox":
            if key != field_rules.CONSENT:
                return None
            return FieldAction(
                field_key=field_rules.CONSENT,
                kind="check",
                locator=_spec_for(control, frame_selector),
                label_text=control.display_name,
                required=control.required,
            )

        # GDPR and terms fields are often a dropdown rather than a checkbox.
        if key == field_rules.CONSENT and control.type == "select":
            agree = field_rules.affirmative_option(control.options)
            if agree is None:
                return None
            target = field_rules.selection_target(agree)
            return FieldAction(
                field_key=field_rules.CONSENT,
                kind="select",
                locator=_spec_for(control, frame_selector),
                value=target.get("value") or target.get("label"),
                label_text=control.display_name,
                required=control.required,
            )

        desired = field_rules.resolve_value(control, key, self.profile, context)
        if not desired:
            return None

        if control.type == "select":
            option = field_rules.choose_option(control.options, desired, key)
            if option is None:
                return None
            target = field_rules.selection_target(option)
            return FieldAction(
                field_key=key or field_rules.SCREENING,
                kind="select",
                locator=_spec_for(control, frame_selector),
                value=target.get("value") or target.get("label"),
                label_text=control.display_name,
                required=control.required,
            )

        return FieldAction(
            field_key=key or field_rules.SCREENING,
            kind="fill",
            locator=_spec_for(control, frame_selector),
            value=desired,
            label_text=control.display_name,
            required=control.required,
        )

    def _radio_action(
        self,
        group_name: str,
        group: list[Control],
        frame_selector: str | None,
        context: dict[str, str],
    ) -> FieldAction | None:
        question = group[0].question or group[0].label
        key = field_rules.classify(group[0])
        if key == field_rules.DEMOGRAPHIC:
            return None

        desired = self.profile.screening_answer_for(question, context) or field_rules.value_for(
            key, self.profile
        )
        if not desired:
            return None

        options = [{"value": str(i), "text": c.label} for i, c in enumerate(group)]
        chosen = field_rules.choose_option(options, desired, key)
        if chosen is None:
            return None

        control = group[int(chosen["value"])]
        return FieldAction(
            field_key=key or field_rules.SCREENING,
            kind="radio",
            locator=_spec_for(control, frame_selector),
            value=control.label[:80],
            label_text=f"{question[:80]} -> {control.label[:40]}",
            required=any(c.required for c in group),
        )


# --------------------------------------------------------------------------------------
# Applying actions (shared with the submit replay)
# --------------------------------------------------------------------------------------


#: React and friends ignore a plain value assignment, so we go through the native
#: setter and fire the events their onChange handlers actually listen for.
_REACT_SET_VALUE_JS = """
(el, value) => {
  const proto = el instanceof HTMLTextAreaElement
    ? HTMLTextAreaElement.prototype
    : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
  setter.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
  el.dispatchEvent(new Event('blur', { bubbles: true }));
  return el.value;
}
"""

_CLICK_LABEL_JS = """
(el) => {
  if (el.labels && el.labels.length) { el.labels[0].click(); return true; }
  const wrapper = el.closest('label');
  if (wrapper) { wrapper.click(); return true; }
  el.click();
  return true;
}
"""


async def _apply(page: Page, action: FieldAction) -> None:
    try:
        locator = await _best_match(page, action)
        if action.kind == "upload":
            await locator.set_input_files(action.value or "")
        elif action.kind == "select":
            await _select(locator, action.value or "")
        elif action.kind in {"check", "radio"}:
            await _guard_not_submit(locator)
            await _tick(locator)
        elif action.kind == "uncheck":
            await locator.uncheck(timeout=6000, force=True)
        elif action.kind == "fill":
            await _type_into(locator, action.value or "")
        elif action.kind == "click":
            await _guard_not_submit(locator)
            await locator.click(timeout=6000)
        action.applied = True
        action.error = None
    except Exception as exc:
        action.applied = False
        action.error = str(exc).splitlines()[0][:200]
        log.debug(
            "Field %s (%s) failed: %s",
            action.field_key,
            action.locator.describe(),
            action.error,
        )


async def _best_match(page: Page, action: FieldAction) -> Locator:
    """File inputs are hidden by design; everything else prefers a visible match."""
    if action.kind == "upload":
        return resolve(page, action.locator)
    return await resolve_visible(page, action.locator)


async def _type_into(locator: Locator, value: str) -> None:
    """Fill, then prove it took — escalating through three strategies."""
    with contextlib.suppress(Exception):
        await locator.scroll_into_view_if_needed(timeout=2500)

    try:
        await locator.fill(value, timeout=6000)
        if await _value_of(locator) == value:
            return
    except Exception as exc:
        log.debug("fill() failed, trying to type: %s", str(exc).splitlines()[0][:120])

    try:
        await locator.click(timeout=4000)
        await locator.press_sequentially(value, delay=12, timeout=8000)
        if await _value_of(locator) == value:
            return
    except Exception as exc:
        log.debug("typing failed, trying the native setter: %s", str(exc).splitlines()[0][:120])

    result = await locator.evaluate(_REACT_SET_VALUE_JS, value)
    if result != value:
        raise RuntimeError(f"field would not accept a value (ended up {result!r})")


async def _value_of(locator: Locator) -> str | None:
    try:
        return await locator.input_value(timeout=2000)
    except Exception:
        return None


async def _tick(locator: Locator) -> None:
    """Check a box, including the styled ones that hide the real input."""
    try:
        await locator.check(timeout=4000)
        if await locator.is_checked():
            return
    except Exception:
        pass
    try:
        await locator.check(timeout=3000, force=True)
        if await locator.is_checked():
            return
    except Exception:
        pass

    await locator.evaluate(_CLICK_LABEL_JS)
    if not await locator.is_checked():
        raise RuntimeError("checkbox would not tick")


async def _select(locator: Locator, value: str) -> None:
    try:
        await locator.select_option(value=value, timeout=6000)
    except Exception:
        await locator.select_option(label=value, timeout=6000)


async def apply_actions(page: Page, actions: list[FieldAction]) -> None:
    """Re-apply a stored plan. Uploads go first so resume parsing cannot overwrite us."""
    ordered = sorted(actions, key=lambda a: 0 if a.kind == "upload" else 1)
    for index, action in enumerate(ordered):
        await _apply(page, action)
        if action.kind == "upload" and index == 0:
            await page.wait_for_timeout(_RESUME_PARSE_SETTLE_MS)


async def _guard_not_submit(locator: Locator) -> None:
    """Refuse to activate anything that looks like it submits the application."""
    try:
        text = ((await locator.inner_text(timeout=1200)) or "").strip()
    except Exception:
        text = ""
    try:
        value = (await locator.get_attribute("value", timeout=800)) or ""
        control_type = (await locator.get_attribute("type", timeout=800)) or ""
    except Exception:
        value, control_type = "", ""

    if control_type.casefold() == "submit" or _SUBMIT_TEXT_RE.search(f"{text} {value}"):
        raise SubmitAttemptError(f"Refusing to click a submit control: {text or value!r}")


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------


def _spec_for(control: Control, frame_selector: str | None) -> LocatorSpec:
    return LocatorSpec(
        strategy="css",
        value=control.selector,
        nth=control.nth,
        frame_selector=frame_selector,
    )


def _group_radios(controls: list[Control]) -> dict[str, list[Control]]:
    groups: dict[str, list[Control]] = {}
    for control in controls:
        if control.type != "radio":
            continue
        groups.setdefault(control.name or control.question[:40], []).append(control)
    return groups


def _unfilled_required(scan: ScanResult, plan: FillPlan) -> list[str]:
    """Required controls we could not answer — the reason a row needs a human."""
    filled = {(a.locator.value, a.locator.nth) for a in plan.actions if a.applied}
    controls = scan.application_controls()
    # Answering one radio in a group satisfies the whole group.
    covered_groups = {
        c.name for c in controls if c.type == "radio" and c.name and (c.selector, c.nth) in filled
    }

    missing: list[str] = []
    for control in controls:
        if not control.required or control.disabled:
            continue
        if (control.selector, control.nth) in filled:
            continue
        if control.type == "radio" and control.name in covered_groups:
            continue
        missing.append(control.display_name)
    return list(dict.fromkeys(missing))[:12]
