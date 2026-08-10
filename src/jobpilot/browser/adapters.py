"""Applicant-tracking-system registry.

Most careers pages are one of a dozen hosted ATS products. Recognising them buys exact
selectors for the apply button, the form root and the submit control, and — just as
usefully — tells us up front which ones demand an account so we can flag them instead
of wasting a browser slot.
"""

from __future__ import annotations

from dataclasses import dataclass

from playwright.async_api import Page


@dataclass(frozen=True, slots=True)
class AtsProfile:
    name: str
    host_patterns: tuple[str, ...] = ()
    dom_markers: tuple[str, ...] = ()
    #: Where the form lives. Greenhouse/Lever embeds put it inside an iframe.
    iframe_selector: str | None = None
    form_selector: str | None = None
    apply_buttons: tuple[str, ...] = ()
    submit_selectors: tuple[str, ...] = ()
    job_link_selector: str | None = None
    #: True when applying requires creating an account — explicitly out of scope.
    requires_account: bool = False
    note: str = ""


GENERIC = AtsProfile(
    name="generic",
    apply_buttons=(
        "a:has-text('Apply now')",
        "button:has-text('Apply now')",
        "a:has-text('Apply for this job')",
        "button:has-text('Apply for this job')",
        "a:has-text('Apply')",
        "button:has-text('Apply')",
        "[class*='apply'] a",
        "a[href*='apply']",
    ),
    submit_selectors=(
        "form button[type='submit']",
        "form input[type='submit']",
        "button:has-text('Submit application')",
        "button:has-text('Submit Application')",
        "button:has-text('Submit')",
        "input[value='Submit']",
        "button:has-text('Send application')",
        "button:has-text('Apply')",
    ),
)

REGISTRY: tuple[AtsProfile, ...] = (
    AtsProfile(
        name="greenhouse",
        host_patterns=("greenhouse.io", "boards.greenhouse.io", "job-boards.greenhouse.io"),
        dom_markers=("#grnhse_app", "iframe[src*='greenhouse.io']", "#application_form"),
        iframe_selector="iframe[src*='greenhouse.io']",
        form_selector="form#application_form, form[action*='greenhouse'], main form",
        apply_buttons=(
            "a#apply_button",
            "a:has-text('Apply for this job')",
            "button:has-text('Apply')",
        ),
        submit_selectors=(
            "#submit_app",
            "input[type='submit'][value*='Submit']",
            "button:has-text('Submit application')",
        ),
        job_link_selector="a[href*='/jobs/'], .opening a",
    ),
    AtsProfile(
        name="lever",
        host_patterns=("jobs.lever.co", "lever.co"),
        dom_markers=(".application-form", "form[action*='lever']"),
        form_selector="form.application-form, form[action*='lever']",
        apply_buttons=("a.postings-btn", "a:has-text('Apply for this job')", "a[href$='/apply']"),
        submit_selectors=("button[type='submit']", "input[type='submit']"),
        job_link_selector="a.posting-title, a[href*='jobs.lever.co']",
    ),
    AtsProfile(
        name="ashby",
        host_patterns=("jobs.ashbyhq.com", "ashbyhq.com"),
        dom_markers=("[class*='ashby']",),
        form_selector="form",
        apply_buttons=("button:has-text('Apply for this Job')", "a:has-text('Apply')"),
        submit_selectors=("button:has-text('Submit Application')", "button[type='submit']"),
    ),
    AtsProfile(
        name="workable",
        host_patterns=("apply.workable.com", "workable.com"),
        dom_markers=("[data-ui='application-form']",),
        form_selector="form[data-ui='application-form'], form",
        apply_buttons=("button:has-text('Apply for this job')", "a:has-text('Apply')"),
        submit_selectors=("button[data-ui='submit-application']", "button[type='submit']"),
    ),
    AtsProfile(
        name="smartrecruiters",
        host_patterns=("smartrecruiters.com",),
        dom_markers=("#application-form", "[class*='smart-recruiters']"),
        form_selector="#application-form, form",
        apply_buttons=('button:has-text("interested")', "a:has-text('Apply')"),
        submit_selectors=("button[type='submit']", "button:has-text('Submit')"),
    ),
    AtsProfile(
        name="recruitee",
        host_patterns=("recruitee.com",),
        form_selector="form",
        apply_buttons=("a:has-text('Apply')", "button:has-text('Apply')"),
        submit_selectors=("button[type='submit']",),
    ),
    AtsProfile(
        name="teamtailor",
        host_patterns=("teamtailor.com",),
        form_selector="form#job-application, form",
        apply_buttons=("a:has-text('Apply for this job')", "a:has-text('Apply')"),
        submit_selectors=("button[type='submit']",),
    ),
    AtsProfile(
        name="zoho_recruit",
        host_patterns=("zohorecruit.com", "recruit.zoho.com", "zohorecruit.in"),
        dom_markers=("form[name='zsFormSubmit']", "[id*='zsForm']"),
        form_selector="form[name='zsFormSubmit'], form",
        apply_buttons=("a:has-text('Apply Now')", "button:has-text('Apply Now')"),
        submit_selectors=("input[type='submit']", "button[type='submit']"),
    ),
    AtsProfile(
        name="keka",
        host_patterns=("keka.com",),
        dom_markers=("[class*='keka']",),
        form_selector="form",
        apply_buttons=("button:has-text('Apply')", "a:has-text('Apply')"),
        submit_selectors=("button[type='submit']", "button:has-text('Submit')"),
    ),
    AtsProfile(
        name="darwinbox",
        host_patterns=("darwinbox.in", "darwinbox.com"),
        form_selector="form",
        apply_buttons=("a:has-text('Apply')", "button:has-text('Apply')"),
        submit_selectors=("button[type='submit']", "input[type='submit']"),
    ),
    AtsProfile(
        name="freshteam",
        host_patterns=("freshteam.com",),
        form_selector="form",
        apply_buttons=("a:has-text('Apply for this job')", "a:has-text('Apply')"),
        submit_selectors=("button[type='submit']", "input[type='submit']"),
    ),
    AtsProfile(
        name="jazzhr",
        host_patterns=("applytojob.com", "jazz.co"),
        form_selector="form",
        apply_buttons=("a:has-text('Apply')",),
        submit_selectors=("button[type='submit']", "input[type='submit']"),
    ),
    AtsProfile(
        name="breezy",
        host_patterns=("breezy.hr",),
        form_selector="form",
        apply_buttons=("a:has-text('Apply for this Job')", "a:has-text('Apply')"),
        submit_selectors=("button[type='submit']",),
    ),
    # --- account-gated: flag, never fight -------------------------------------------
    AtsProfile(
        name="workday",
        host_patterns=("myworkdayjobs.com", "workday.com"),
        requires_account=True,
        note="Workday requires creating a candidate account before applying.",
    ),
    AtsProfile(
        name="taleo",
        host_patterns=("taleo.net", "oraclecloud.com/hcmUI"),
        requires_account=True,
        note="Taleo/Oracle requires a candidate profile before applying.",
    ),
    AtsProfile(
        name="successfactors",
        host_patterns=("successfactors.com", "sapsf.com"),
        requires_account=True,
        note="SAP SuccessFactors requires an account.",
    ),
    AtsProfile(
        name="icims",
        host_patterns=("icims.com",),
        requires_account=True,
        note="iCIMS typically requires an account.",
    ),
    AtsProfile(
        name="job_board",
        host_patterns=("naukri.com", "instahyre.com", "linkedin.com", "indeed.com", "glassdoor"),
        requires_account=True,
        note="Job board behind a login — apply from your own logged-in session.",
    ),
)

_BY_NAME: dict[str, AtsProfile] = {p.name: p for p in (*REGISTRY, GENERIC)}


def by_name(name: str) -> AtsProfile:
    return _BY_NAME.get(name, GENERIC)


def detect_from_url(url: str) -> AtsProfile | None:
    lowered = (url or "").casefold()
    for profile in REGISTRY:
        if any(host in lowered for host in profile.host_patterns):
            return profile
    return None


async def detect(page: Page) -> AtsProfile:
    """URL first (cheap and unambiguous), then DOM markers for embedded widgets."""
    found = detect_from_url(page.url)
    if found:
        return found

    for profile in REGISTRY:
        for marker in profile.dom_markers:
            try:
                if await page.locator(marker).count() > 0:
                    return profile
            except Exception:
                continue
    return GENERIC


def merged_submit_selectors(profile: AtsProfile) -> tuple[str, ...]:
    """ATS-specific selectors first, generic fallbacks after."""
    seen: dict[str, None] = {}
    for selector in (*profile.submit_selectors, *GENERIC.submit_selectors):
        seen.setdefault(selector, None)
    return tuple(seen)


def merged_apply_selectors(profile: AtsProfile) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for selector in (*profile.apply_buttons, *GENERIC.apply_buttons):
        seen.setdefault(selector, None)
    return tuple(seen)
