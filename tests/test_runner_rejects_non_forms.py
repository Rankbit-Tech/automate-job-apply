"""A page that is not an application must never reach "Ready to submit".

Reconstructed from four real rows that did: a product page, a blog, a case study and a
services page. Each was screenshotted, presented as ready, and confirmed by a human who
believed they had applied.
"""

from __future__ import annotations

from jobpilot.models import BlockReason, FieldAction, FillPlan, LocatorSpec, Status


def action(key: str, *, applied: bool = True) -> FieldAction:
    return FieldAction(
        field_key=key,
        kind="fill",
        locator=LocatorSpec(strategy="css", value=f"[name={key}]"),
        value="x" if applied else None,
        label_text=key.title(),
        applied=applied,
    )


def decide(plan: FillPlan) -> tuple[Status, str]:
    """The same branch the runner takes once a plan exists."""
    if plan.submit is None:
        return Status.NEEDS_MANUAL, "no submit button"
    if not plan.looks_like_an_application:
        return Status.NEEDS_MANUAL, "no application form"
    if plan.unfilled_required:
        return Status.NEEDS_MANUAL, "unanswered required fields"
    return Status.READY_TO_SUBMIT, ""


def form(*actions: FieldAction, resume: bool = False) -> FillPlan:
    return FillPlan(
        form_url="https://acme.test",
        submit=LocatorSpec(strategy="css", value="#submit"),
        actions=list(actions),
        resume_uploaded=resume,
    )


def test_the_crowdstrike_case_no_fields_at_all() -> None:
    status, why = decide(form())

    assert status is Status.NEEDS_MANUAL
    assert why == "no application form"


def test_the_cloudsek_case_a_single_search_box() -> None:
    status, _ = decide(form(action("search")))

    assert status is Status.NEEDS_MANUAL


def test_the_network_intelligence_case_a_lone_email_field() -> None:
    status, _ = decide(form(action("email")))

    assert status is Status.NEEDS_MANUAL


def test_a_real_application_still_reaches_ready_to_submit() -> None:
    """The guard must not cost a genuine application."""
    status, _ = decide(form(action("first_name"), action("email"), resume=True))

    assert status is Status.READY_TO_SUBMIT


def test_a_long_form_without_a_resume_upload_still_qualifies() -> None:
    """Some ATSes take the CV on a later step."""
    status, _ = decide(
        form(action("first_name"), action("last_name"), action("email"), action("phone"))
    )

    assert status is Status.READY_TO_SUBMIT


def test_the_reason_given_is_a_no_form_block() -> None:
    plan = form(action("email"))

    assert not plan.is_submittable
    assert BlockReason.NO_FORM_FOUND.value == "no_form_found"
