"""One pasted URL to one worklist row."""

from __future__ import annotations

import pytest

from jobpilot.sourcing.intake import IntakeError, company_from_url, row_from_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://boards.greenhouse.io/stripe/jobs/123", "Stripe"),
        ("https://job-boards.greenhouse.io/figma/jobs/9", "Figma"),
        ("https://jobs.lever.co/leverdemo/abc-123", "Leverdemo"),
        ("https://jobs.ashbyhq.com/ramp/xyz", "Ramp"),
        ("https://acme-corp.recruitee.com/o/soc-analyst", "Acme Corp"),
        ("https://apply.workable.com/sword-health/j/ABC/", "Sword Health"),
    ],
)
def test_the_company_is_read_out_of_a_known_ats_url(url: str, expected: str) -> None:
    assert company_from_url(url) == expected


def test_an_unknown_host_falls_back_to_its_domain_label() -> None:
    assert company_from_url("https://careers.acme-corp.com/jobs/1") == "Careers"


def test_a_job_board_url_is_named_after_the_board() -> None:
    """LinkedIn will not tell us the employer from the URL — say so rather than guess."""
    assert company_from_url("https://www.linkedin.com/jobs/view/123456") == "Linkedin"


def test_a_row_is_built_ready_for_the_repository() -> None:
    row = row_from_url("https://boards.greenhouse.io/stripe/jobs/123")

    assert row.company == "Stripe"
    assert row.careers_url == "https://boards.greenhouse.io/stripe/jobs/123"
    assert "pasted" in (row.notes or "").casefold()


def test_an_explicit_company_name_wins() -> None:
    row = row_from_url("https://www.linkedin.com/jobs/view/1", company="Acme Security")

    assert row.company == "Acme Security"


def test_a_bare_domain_gets_a_scheme() -> None:
    row = row_from_url("boards.greenhouse.io/stripe/jobs/123")

    assert row.careers_url.startswith("https://")


@pytest.mark.parametrize("url", ["", "   ", "not a url", "ftp://acme.test/job"])
def test_something_that_is_not_a_web_url_is_rejected(url: str) -> None:
    with pytest.raises(IntakeError):
        row_from_url(url)


def test_a_greenhouse_url_without_a_slug_still_yields_something_usable() -> None:
    assert company_from_url("https://boards.greenhouse.io/") == "Boards"
