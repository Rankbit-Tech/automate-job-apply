"""A filled form is only an application if it looks like one.

Found in a real run: four rows reached "Ready to submit" and were confirmed, and not one
was a job application. A product page with zero fields. A blog search box that searched the
blog for the candidate's name. A newsletter form that redirected to /wp-admin. A services
page whose "Enter your mail" box received a person's name.

The damage is not a wasted run — it is that the human is shown a screenshot, told the form
is ready, and clicks Confirm believing they applied. Every check here exists because that
happened.
"""

from __future__ import annotations

import pytest

from jobpilot.models import FieldAction, FillPlan, LocatorSpec


def action(key: str, *, applied: bool = True, label: str | None = None) -> FieldAction:
    return FieldAction(
        field_key=key,
        kind="fill",
        locator=LocatorSpec(strategy="css", value=f"[name={key}]"),
        value="x" if applied else None,
        label_text=label or key.replace("_", " ").title(),
        applied=applied,
    )


def plan(*actions: FieldAction, resume: bool = False, submit: bool = True) -> FillPlan:
    return FillPlan(
        form_url="https://acme.test/apply",
        submit=LocatorSpec(strategy="css", value="#submit") if submit else None,
        actions=list(actions),
        resume_uploaded=resume,
    )


# ---- the four real failures ------------------------------------------------------------


def test_a_form_with_no_fields_is_not_an_application() -> None:
    """CrowdStrike: 0/0 fields, marked ready to submit, confirmed by a human."""
    assert not plan().looks_like_an_application


def test_a_single_text_box_is_not_an_application() -> None:
    """CloudSEK: one field, which turned out to be the blog's search box."""
    assert not plan(action("search")).looks_like_an_application


def test_a_lone_email_box_is_a_newsletter_not_an_application() -> None:
    """Network Intelligence: one email field, redirected to /wp-admin after submit."""
    assert not plan(action("email")).looks_like_an_application


def test_a_field_whose_label_is_css_is_not_trusted() -> None:
    """A real label never contains braces. This one was `.is-list-active { color: #334155`."""
    assert not plan(
        action("a", label=".is-list-active { color: #334155 !important; }"),
        action("b"),
        action("c"),
    ).looks_like_an_application


# ---- what a real application looks like -------------------------------------------------


def test_a_resume_upload_makes_it_an_application() -> None:
    """The strongest single signal: newsletters do not ask for a CV."""
    assert plan(action("email"), action("name"), resume=True).looks_like_an_application


def test_enough_real_detail_fields_make_it_an_application() -> None:
    assert plan(
        action("first_name"), action("last_name"), action("email"), action("phone")
    ).looks_like_an_application


def test_fields_that_were_not_filled_do_not_count_towards_the_threshold() -> None:
    """Three empty boxes are not evidence of anything."""
    assert not plan(
        action("first_name", applied=False),
        action("last_name", applied=False),
        action("email", applied=False),
        action("phone"),
    ).looks_like_an_application


def test_a_form_with_no_submit_control_is_never_submittable() -> None:
    assert not plan(
        action("first_name"), action("last_name"), action("email"), submit=False
    ).is_submittable


# ---- the gate the pipeline actually uses ------------------------------------------------


def test_submittable_now_requires_looking_like_an_application() -> None:
    """This is the check that would have stopped all four."""
    assert not plan(action("email")).is_submittable
    assert plan(action("email"), action("name"), resume=True).is_submittable


def test_an_unanswered_required_field_still_blocks_submission() -> None:
    """The existing guard must survive the new one."""
    ready = plan(action("first_name"), action("last_name"), action("email"), resume=True)
    ready.unfilled_required = ["Notice period"]

    assert not ready.is_submittable


@pytest.mark.parametrize("count", [2, 3])
def test_two_or_three_fields_without_a_resume_are_not_enough(count: int) -> None:
    """A contact-us form has a name, an email and a message."""
    assert not plan(*[action(f"f{i}") for i in range(count)]).looks_like_an_application
