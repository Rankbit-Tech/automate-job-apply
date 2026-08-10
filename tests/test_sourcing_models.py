"""The one shape every source normalises into."""

from __future__ import annotations

from typing import Any

from jobpilot.sourcing.models import Posting


def posting(**overrides: Any) -> Posting:
    base: dict[str, Any] = {
        "source": "greenhouse",
        "board": "stripe",
        "company": "Stripe",
        "title": "SOC Analyst",
        "url": "https://boards.greenhouse.io/stripe/jobs/1",
    }
    return Posting(**{**base, **overrides})


def test_optional_fields_default_to_empty_not_none() -> None:
    p = posting()

    assert p.location == ""
    assert p.description == ""
    assert p.posted_at is None


def test_whitespace_is_stripped_from_the_fields_that_get_displayed() -> None:
    p = posting(company="  Stripe  ", title=" SOC Analyst ", location=" Bengaluru, India ")

    assert p.company == "Stripe"
    assert p.title == "SOC Analyst"
    assert p.location == "Bengaluru, India"


def test_the_dedupe_key_ignores_case_and_spacing() -> None:
    a = posting(company="Stripe", title="SOC  Analyst")
    b = posting(company="stripe", title="soc analyst")

    assert a.dedupe_key == b.dedupe_key


def test_two_different_roles_at_one_company_are_not_duplicates() -> None:
    a = posting(title="SOC Analyst")
    b = posting(title="Security Engineer")

    assert a.dedupe_key != b.dedupe_key
