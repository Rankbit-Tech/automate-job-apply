"""End-to-end browser tests against local HTML fixtures.

These are the tests that matter most: they prove the fill step leaves the form
unsubmitted, and that submission needs a human confirmation object.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from playwright.async_api import Error as PlaywrightError

from jobpilot.browser.careers import CareersExplorer
from jobpilot.browser.filler import FormFiller, SubmitAttemptError, _guard_not_submit
from jobpilot.browser.form_scan import scan_best_frame
from jobpilot.browser.session import ArtifactWriter, BrowserSession
from jobpilot.browser.submitter import (
    HumanConfirmation,
    MissingConfirmationError,
    submit_application,
)
from jobpilot.config import BrowserConfig, MatchingConfig
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import BlockReason, CandidateProfile, FitLevel

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
async def browser() -> AsyncIterator[BrowserSession]:
    config = BrowserConfig(headless=True, nav_timeout_ms=20_000, action_timeout_ms=8_000)
    try:
        async with BrowserSession(config) as session:
            yield session
    except PlaywrightError as exc:  # pragma: no cover - depends on local install
        pytest.skip(f"Chromium is not installed: {exc}")


@pytest.fixture
def resume(tmp_path: Path) -> Path:
    path = tmp_path / "resume.pdf"
    path.write_bytes(b"%PDF-1.4\n% jobpilot test resume\n")
    return path


@pytest.fixture
async def filled_plan(browser: BrowserSession, profile: CandidateProfile, resume: Path, form_url: str):
    filler = FormFiller(profile, resume)
    async with browser.page() as page:
        outcome = await filler.prepare(page, form_url)
        submitted = await page.evaluate("window.__submitted")
        values = await page.evaluate(
            """() => ({
                first: document.querySelector('#fn').value,
                last: document.querySelector('#ln').value,
                email: document.querySelector('#em').value,
                phone: document.querySelector('#ph').value,
                location: document.querySelector('#loc').value,
                experience: document.querySelector('#exp').value,
                notice: document.querySelector('#np').value,
                ctc: document.querySelector('#ectc').value,
                linkedin: document.querySelector('#li').value,
                cover: document.querySelector('#cl').value,
                gender: document.querySelector('#gender').value,
                consent: document.querySelector('[name=consent]').checked,
                newsletter: document.querySelector('[name=newsletter]').checked,
                relocateYes: document.querySelector('[name=relocate][value=yes]').checked,
                resumeName: document.querySelector('#cv').files[0]?.name || ''
            })"""
        )
    return outcome, submitted, values


class TestFillStopsBeforeSubmit:
    async def test_form_is_not_submitted(self, filled_plan) -> None:
        _, submitted, _ = filled_plan
        assert submitted is False

    async def test_plan_is_ready(self, filled_plan) -> None:
        outcome, _, _ = filled_plan
        assert outcome.ok, outcome.block
        assert outcome.plan is not None
        assert outcome.plan.submit is not None
        assert outcome.plan.unfilled_required == []
        assert outcome.plan.resume_uploaded is True

    async def test_identity_fields(self, filled_plan, profile: CandidateProfile) -> None:
        _, _, values = filled_plan
        assert values["first"] == profile.first_name
        assert values["last"] == profile.last_name
        assert values["email"] == profile.email
        assert values["phone"] == profile.phone
        assert values["location"] == profile.current_location
        assert values["linkedin"] == profile.linkedin_url

    async def test_number_select_and_textarea(self, filled_plan) -> None:
        _, _, values = filled_plan
        assert values["experience"] == "2"
        assert values["notice"] == "1m"  # "30 days" resolved to the "1 month" option
        assert values["ctc"] == "8 LPA"
        assert values["cover"].startswith("SOC analyst")

    async def test_resume_is_attached(self, filled_plan) -> None:
        _, _, values = filled_plan
        assert values["resumeName"] == "resume.pdf"

    async def test_consent_ticked_marketing_untouched(self, filled_plan) -> None:
        _, _, values = filled_plan
        assert values["consent"] is True
        assert values["newsletter"] is False

    async def test_screening_radio_answered(self, filled_plan) -> None:
        _, _, values = filled_plan
        assert values["relocateYes"] is True

    async def test_demographics_left_blank(self, filled_plan) -> None:
        _, _, values = filled_plan
        assert values["gender"] == ""


class TestSubmissionGate:
    async def test_submit_requires_a_human_confirmation(
        self, browser: BrowserSession, filled_plan, tmp_path: Path
    ) -> None:
        outcome, _, _ = filled_plan
        assert outcome.plan is not None
        artifacts = ArtifactWriter(tmp_path, "acme")

        async with browser.page() as page:
            with pytest.raises(MissingConfirmationError):
                await submit_application(page, outcome.plan, object(), artifacts)  # type: ignore[arg-type]

    async def test_forged_confirmation_source_is_rejected(
        self, browser: BrowserSession, filled_plan, tmp_path: Path
    ) -> None:
        outcome, _, _ = filled_plan
        assert outcome.plan is not None
        forged = HumanConfirmation(application_id=1, confirmed_at=None, source="script")  # type: ignore[arg-type]

        async with browser.page() as page:
            with pytest.raises(MissingConfirmationError):
                await submit_application(page, outcome.plan, forged, ArtifactWriter(tmp_path, "acme"))

    async def test_confirmed_submit_sends_the_form(
        self, browser: BrowserSession, filled_plan, tmp_path: Path
    ) -> None:
        outcome, _, _ = filled_plan
        assert outcome.plan is not None
        confirmation = HumanConfirmation.from_dashboard(1, note="test")

        async with browser.page() as page:
            result = await submit_application(
                page, outcome.plan, confirmation, ArtifactWriter(tmp_path, "acme")
            )
            assert await page.evaluate("window.__submitted") is True

        assert result.ok is True
        assert result.screenshot_before and Path(result.screenshot_before).exists()
        assert result.screenshot_after and Path(result.screenshot_after).exists()

    async def test_guard_refuses_submit_controls(self, browser: BrowserSession, form_url: str) -> None:
        async with browser.page() as page:
            await page.goto(form_url)
            with pytest.raises(SubmitAttemptError):
                await _guard_not_submit(page.locator("#submit_app"))


class TestHostileForm:
    """Regression tests for the failure modes seen on a real 94-company run."""

    @pytest.fixture
    def profile(self, profile: CandidateProfile) -> CandidateProfile:
        """Jay, with the details and answer templates a real form asks for."""
        return profile.model_copy(
            update={
                "current_company": "Rankbit Tech",
                "current_title": "Security Analyst",
                "screening_answers": {
                    **profile.screening_answers,
                    "why {company}": "{company} runs the detection work I want to grow in.",
                    "what specifically about this role": "The {role} work is where my experience sits.",
                },
            }
        )

    @pytest.fixture
    async def filled(self, browser: BrowserSession, profile: CandidateProfile, resume: Path):
        url = (FIXTURES / "hostile_form.html").as_uri()
        async with browser.page() as page:
            outcome = await FormFiller(profile, resume).prepare(
                page, url, company="Acme Security", role="SOC Analyst L1"
            )
            state = await page.evaluate(
                """() => ({
                    submitted: window.__submitted,
                    // The *committed* value, i.e. what the React-style handler saw.
                    first: document.querySelector('#d-fn').__committed,
                    last: document.querySelector('#d-ln').__committed,
                    email: document.querySelector('#d-em').__committed,
                    phone: document.querySelector('#d-ph').__committed,
                    location: document.querySelector('#d-loc').__committed,
                    notice: document.querySelector('#d-np').value,
                    consent: document.querySelector('#d-consent').checked,
                    company: document.querySelector('#d-cc').__committed,
                    country: document.querySelector('#d-country').value,
                    gdpr: document.querySelector('#d-gdpr').value,
                    why: document.querySelector('#d-why').value,
                    interest: document.querySelector('#d-interest').value,
                    hiddenFirst: document.querySelector('#application-mobile [name=first_name]').value,
                    alertEmail: document.querySelector('#alert-email').value,
                    search: document.querySelector('#q').value,
                    resume: document.querySelector('#d-cv').files.length
                })"""
            )
        return outcome, state

    async def test_it_is_ready_not_manual(self, filled) -> None:
        outcome, _ = filled
        assert outcome.block is None, outcome.notes
        assert outcome.plan is not None
        assert outcome.plan.unfilled_required == []

    async def test_react_controlled_inputs_actually_commit(self, filled) -> None:
        """`fill()` alone leaves these blank — the native-setter fallback is what works."""
        _, state = filled
        assert state["first"] == "Jay"
        assert state["last"] == "Rathod"
        assert state["email"] == "jay@example.com"
        assert state["phone"] == "+919000000000"
        assert state["location"] == "Ahmedabad, Gujarat, India"

    async def test_current_company_is_answered_from_the_profile(self, filled) -> None:
        _, state = filled
        assert state["company"] == "Rankbit Tech"

    async def test_an_unlabelled_dropdown_is_answered_from_its_options(self, filled) -> None:
        """Labelled only "Select..." — the options are what identify it as country."""
        _, state = filled
        assert state["country"] == "in"

    async def test_gdpr_consent_dropdown_is_agreed(self, filled) -> None:
        _, state = filled
        assert state["gdpr"] == "y"

    async def test_the_essay_boxes_use_your_words_with_the_employer_filled_in(
        self, filled
    ) -> None:
        _, state = filled
        assert state["why"] == "Acme Security runs the detection work I want to grow in."
        assert state["interest"] == "The SOC Analyst L1 work is where my experience sits."

    async def test_the_hidden_duplicate_form_is_not_the_one_we_filled(self, filled) -> None:
        _, state = filled
        assert state["hiddenFirst"] == ""

    async def test_styled_checkbox_gets_ticked_via_its_label(self, filled) -> None:
        _, state = filled
        assert state["consent"] is True

    async def test_resume_and_dropdown(self, filled) -> None:
        _, state = filled
        assert state["resume"] == 1
        assert state["notice"] == "30"

    async def test_the_decoy_forms_are_left_alone(self, filled) -> None:
        _, state = filled
        assert state["alertEmail"] == ""
        assert state["search"] == ""

    async def test_a_plain_button_is_found_as_the_submit(self, filled) -> None:
        outcome, _ = filled
        assert outcome.plan is not None and outcome.plan.submit is not None
        assert "Submit application" in " ".join(outcome.plan.notes)

    async def test_invisible_recaptcha_is_not_a_blocker(self, filled) -> None:
        outcome, _ = filled
        assert outcome.block is not BlockReason.CAPTCHA

    async def test_filling_still_does_not_submit(self, filled) -> None:
        _, state = filled
        assert state["submitted"] is False

    async def test_confirm_replays_and_submits_the_hostile_form(
        self, browser: BrowserSession, filled, tmp_path: Path
    ) -> None:
        """The real failure was 'Refit failed for consent — nothing was submitted',
        over and over, because replay could not re-tick a styled checkbox or re-fill a
        React input. Confirm has to survive the same page the fill step survived."""
        outcome, _ = filled
        assert outcome.plan is not None

        async with browser.page() as page:
            result = await submit_application(
                page,
                outcome.plan,
                HumanConfirmation.from_dashboard(1),
                ArtifactWriter(tmp_path, "hostile"),
            )
            submitted = await page.evaluate("window.__submitted")

        assert result.ok is True, result.message
        assert submitted is True
        assert result.confirmation_text is not None  # the page said "has been received"

    async def test_a_job_alert_form_alone_is_not_an_application(
        self, browser: BrowserSession, profile: CandidateProfile, resume: Path
    ) -> None:
        """Confirming a newsletter signup thinking it was an application is the worst
        possible outcome, so a page with only a decoy form must report no form."""
        async with browser.page() as page:
            await page.goto((FIXTURES / "hostile_form.html").as_uri())
            await page.evaluate("document.getElementById('application-desktop').remove()")
            scan = await scan_best_frame(page)
            ok, reason = scan.looks_like_an_application()
        assert ok is False
        assert "alert" in reason or "Subscribe" in reason


class TestCareersDiscovery:
    async def test_finds_the_relevant_role_and_skips_the_rest(self, browser: BrowserSession) -> None:
        explorer = CareersExplorer(RoleClassifier(MatchingConfig()))
        async with browser.page() as page:
            result = await explorer.discover(page, (FIXTURES / "careers.html").as_uri())

        titles = [m.title for m in result.matches]
        assert result.best is not None
        assert result.best.title == "SOC Analyst L1"
        assert result.best.fit is FitLevel.HIGH
        assert "Frontend Developer" not in titles
        assert "Security Guard" not in titles
        assert "SOC Analyst Intern" not in titles
        assert "Cloud Security Engineer" in titles

    async def test_marketing_and_blog_links_are_never_roles(
        self, browser: BrowserSession
    ) -> None:
        """A blog headline containing 'cybersecurity' once became a High-fit 'role',
        and its newsletter box got filled in and submitted."""
        explorer = CareersExplorer(RoleClassifier(MatchingConfig()))
        async with browser.page() as page:
            result = await explorer.discover(page, (FIXTURES / "careers.html").as_uri())

        titles = [m.title for m in result.matches]
        assert not any("Blog" in t for t in titles)
        assert not any("Whitepaper" in t for t in titles)
        assert not any("Our Services" in t for t in titles)

    async def test_collects_the_careers_mailbox(self, browser: BrowserSession) -> None:
        explorer = CareersExplorer(RoleClassifier(MatchingConfig()))
        async with browser.page() as page:
            result = await explorer.discover(page, (FIXTURES / "careers.html").as_uri())
        assert result.hr_email == "careers@acme.example"
