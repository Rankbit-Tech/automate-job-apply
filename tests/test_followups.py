"""Which applications are worth chasing, and when.

A job hunt is lost in the gap between sending an application and forgetting it existed.
This is the part of the tool that runs for weeks after the pipeline has finished.
"""

from __future__ import annotations

from datetime import timedelta

from jobpilot.models import Application, Status, utcnow
from jobpilot.pipeline.followup import DEFAULT_WAIT, follow_ups_due, is_due

NOW = utcnow()


def submitted(
    days_ago: float, *, company: str = "Acme", followed_up: float | None = None
) -> Application:
    return Application(
        company=company,
        careers_url="https://acme.test",
        role_title="SOC Analyst",
        status=Status.SUBMITTED,
        submitted_at=NOW - timedelta(days=days_ago),
        followed_up_at=NOW - timedelta(days=followed_up) if followed_up is not None else None,
    )


def test_a_recent_application_is_not_due() -> None:
    assert not is_due(submitted(2), now=NOW)


def test_an_old_application_is_due() -> None:
    assert is_due(submitted(10), now=NOW)


def test_the_wait_is_configurable() -> None:
    application = submitted(5)

    assert not is_due(application, now=NOW, wait=timedelta(days=7))
    assert is_due(application, now=NOW, wait=timedelta(days=3))


def test_exactly_at_the_wait_counts_as_due() -> None:
    assert is_due(submitted(7), now=NOW, wait=timedelta(days=7))


def test_an_application_that_was_never_sent_is_never_due() -> None:
    """Nothing to follow up on — the employer has not heard from you."""
    pending = Application(company="Acme", careers_url="https://acme.test", role_title="SOC")

    assert not is_due(pending, now=NOW)


def test_an_already_followed_up_application_is_not_due_again_immediately() -> None:
    assert not is_due(submitted(20, followed_up=1), now=NOW)


def test_it_becomes_due_again_after_another_full_wait() -> None:
    """One polite nudge, then another after the same interval — not daily pestering."""
    assert is_due(submitted(30, followed_up=10), now=NOW)


def test_an_emailed_application_is_followed_up_too() -> None:
    drafted = Application(
        company="Acme",
        careers_url="https://acme.test",
        role_title="SOC Analyst",
        status=Status.EMAIL_MANUAL,
        submitted_at=NOW - timedelta(days=14),
    )

    assert is_due(drafted, now=NOW)


def test_due_applications_come_back_oldest_first() -> None:
    """The one you have waited longest on is the one to chase first."""
    rows = [submitted(8, company="Newer"), submitted(30, company="Oldest"), submitted(2)]

    due = follow_ups_due(rows, now=NOW)

    assert [d.application.company for d in due] == ["Oldest", "Newer"]


def test_each_result_says_how_long_it_has_been() -> None:
    due = follow_ups_due([submitted(12)], now=NOW)

    assert due[0].days_waiting == 12
    assert "12 days" in due[0].describe()


def test_the_description_names_the_company_and_role() -> None:
    due = follow_ups_due([submitted(12, company="Acme Security")], now=NOW)

    text = due[0].describe()
    assert "Acme Security" in text
    assert "SOC Analyst" in text


def test_a_second_nudge_is_described_as_such() -> None:
    due = follow_ups_due([submitted(30, followed_up=10)], now=NOW)

    assert "already followed up" in due[0].describe().casefold()


def test_nothing_due_is_an_empty_list_not_an_error() -> None:
    assert follow_ups_due([submitted(1)], now=NOW) == []


def test_the_default_wait_is_a_sensible_week_or_two() -> None:
    assert timedelta(days=5) <= DEFAULT_WAIT <= timedelta(days=14)
