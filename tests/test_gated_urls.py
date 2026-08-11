"""Recognising the addresses no automated browser can complete.

Measured 2026-08-10 against in.indeed.com: the search page returns 200, but /viewjob and
/applystart both return a Cloudflare 403 with a Turnstile challenge — headed and persistent
profile included. Sending the filler at those URLs costs three navigations, two retries and
a couple of minutes, and still ends in a failure that says "navigation failed" rather than
the truth, which is "this one is yours to click".
"""

from __future__ import annotations

import pytest

from jobpilot.browsing.gated import human_only_reason, is_human_only


@pytest.mark.parametrize(
    "url",
    [
        "https://in.indeed.com/viewjob?jk=9ead1e2caefac7ec",
        "https://in.indeed.com/applystart?jk=9ead1e2caefac7ec&from=vj",
        "https://www.indeed.com/viewjob?jk=abc",
        "https://www.linkedin.com/jobs/view/123456",
        "https://www.naukri.com/job-listings-soc-analyst-acme-bengaluru",
    ],
)
def test_platform_apply_pages_are_recognised(url: str) -> None:
    assert is_human_only(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://boards.greenhouse.io/stripe/jobs/123",
        "https://jobs.lever.co/leverdemo/abc",
        "https://jobs.ashbyhq.com/ramp/xyz",
        "https://careers.acme.com/openings/soc-analyst",
        "https://acme.recruitee.com/o/soc-analyst",
    ],
)
def test_employer_ats_pages_are_left_alone(url: str) -> None:
    """These are exactly what the pipeline exists to fill."""
    assert not is_human_only(url)


def test_an_indeed_search_page_is_not_treated_as_an_apply_page() -> None:
    """Reading results is not blocked; only the apply routes are."""
    assert not is_human_only("https://in.indeed.com/jobs?q=SOC+Analyst&l=Bengaluru")


def test_the_reason_names_the_platform_and_says_what_to_do() -> None:
    reason = human_only_reason("https://in.indeed.com/applystart?jk=abc")

    assert reason is not None
    assert "indeed" in reason.casefold()
    assert "open" in reason.casefold()


def test_linkedin_and_naukri_get_their_own_wording() -> None:
    assert "linkedin" in (human_only_reason("https://linkedin.com/jobs/view/1") or "").casefold()
    assert "naukri" in (human_only_reason("https://naukri.com/job-listings-x") or "").casefold()


def test_an_ats_page_has_no_reason() -> None:
    assert human_only_reason("https://boards.greenhouse.io/stripe/jobs/1") is None


@pytest.mark.parametrize("url", ["", "   ", "not a url"])
def test_junk_is_not_claimed_as_gated(url: str) -> None:
    assert not is_human_only(url)
