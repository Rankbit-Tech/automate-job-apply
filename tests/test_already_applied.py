"""Never apply to the same role twice.

Sources overlap: a Greenhouse board, an Indeed search and a pasted link can all deliver the
same opening under three different URLs. Applying twice is worse than a wasted run — it
reaches the employer, and it makes you look like a bot to a human reader.

The check is on (company, role), not URL, precisely because the URLs differ.
"""

from __future__ import annotations

from jobpilot.models import Application, Status
from jobpilot.pipeline.dedupe import already_applied, application_key


def applied(company: str, role: str, status: Status = Status.SUBMITTED) -> Application:
    return Application(
        company=company, careers_url="https://x.test", role_title=role, status=status
    )


def test_the_key_ignores_case_and_spacing() -> None:
    assert application_key("Acme Security", "SOC  Analyst") == application_key(
        "acme security", "soc analyst"
    )


def test_a_role_already_submitted_is_recognised() -> None:
    history = [applied("Acme", "SOC Analyst")]

    assert already_applied("Acme", "SOC Analyst", history)


def test_the_same_role_at_a_different_company_is_not_a_duplicate() -> None:
    history = [applied("Acme", "SOC Analyst")]

    assert not already_applied("Globex", "SOC Analyst", history)


def test_a_different_role_at_the_same_company_is_not_a_duplicate() -> None:
    history = [applied("Acme", "SOC Analyst")]

    assert not already_applied("Acme", "Security Engineer", history)


def test_a_row_that_was_only_filled_does_not_block_a_retry() -> None:
    """Ready-to-submit is not applied. Blocking it would strand the row forever."""
    history = [applied("Acme", "SOC Analyst", Status.READY_TO_SUBMIT)]

    assert not already_applied("Acme", "SOC Analyst", history)


def test_an_emailed_application_counts_as_applied() -> None:
    """The draft was sent by hand, but it still reached the employer."""
    history = [applied("Acme", "SOC Analyst", Status.EMAIL_MANUAL)]

    assert already_applied("Acme", "SOC Analyst", history)


def test_a_row_with_no_role_title_never_blocks_anything() -> None:
    history = [applied("Acme", "")]

    assert not already_applied("Acme", "SOC Analyst", history)
    assert not already_applied("Acme", "", history)


def test_punctuation_in_a_title_does_not_defeat_the_match() -> None:
    history = [applied("Acme", "SOC Analyst (L1)")]

    assert already_applied("Acme", "SOC Analyst L1", history)


def test_an_empty_history_blocks_nothing() -> None:
    assert not already_applied("Acme", "SOC Analyst", [])
