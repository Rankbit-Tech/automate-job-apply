"""The Indeed adapter, tested against markup captured from the live site.

`tests/fixtures/boards/indeed_results.html` is real Indeed output, trimmed. When Indeed
changes its DOM these tests fail, which is the point — the alternative is discovering it
during a run.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.async_api import Page, async_playwright

from jobpilot.browsing.indeed import IndeedBoard

FIXTURE = Path(__file__).parent / "fixtures" / "boards" / "indeed_results.html"


@pytest.fixture
async def page() -> AsyncIterator[Page]:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            new_page = await browser.new_page()
            await new_page.set_content(
                FIXTURE.read_text(encoding="utf-8"), wait_until="domcontentloaded"
            )
            yield new_page
        finally:
            await browser.close()


# ---- search URLs ---------------------------------------------------------------------


def test_the_search_url_carries_the_role_and_location() -> None:
    url = IndeedBoard().search_url("SOC Analyst", "Bengaluru, Karnataka")

    query = parse_qs(urlparse(url).query)
    assert query["q"] == ["SOC Analyst"]
    assert query["l"] == ["Bengaluru, Karnataka"]


def test_the_india_domain_is_used_not_the_blocked_one() -> None:
    """www.indeed.com answers a browser with a Cloudflare challenge; in.indeed.com does not."""
    assert urlparse(IndeedBoard().search_url("SOC Analyst", "Pune")).netloc == "in.indeed.com"


def test_paging_is_expressed_in_indeeds_own_offset() -> None:
    first = parse_qs(urlparse(IndeedBoard().search_url("a", "b", page=0)).query)
    third = parse_qs(urlparse(IndeedBoard().search_url("a", "b", page=2)).query)

    assert "start" not in first
    assert third["start"] == ["20"]


def test_a_blank_location_is_allowed() -> None:
    query = parse_qs(urlparse(IndeedBoard().search_url("SOC Analyst", "")).query)

    assert query["q"] == ["SOC Analyst"]
    assert "l" not in query or query["l"] == [""]


# ---- parsing real markup -------------------------------------------------------------


async def test_every_card_on_the_page_is_read(page: Page) -> None:
    postings = await IndeedBoard().parse(page)

    assert len(postings) == 6


async def test_a_posting_carries_title_company_and_location(page: Page) -> None:
    postings = await IndeedBoard().parse(page)
    first = postings[0]

    assert first.title == "Cyber Security Analyst"
    assert first.company == "SR Enterprises"
    assert "Bengaluru" in first.location
    assert first.source == "indeed"


async def test_the_url_is_the_canonical_job_page_not_a_tracking_redirect(page: Page) -> None:
    """Indeed's href is a /rc/clk tracking link. The stable address is /viewjob?jk=."""
    postings = await IndeedBoard().parse(page)

    assert postings[0].url == "https://in.indeed.com/viewjob?jk=5608e4053d127e9f"
    assert all("/rc/clk" not in p.url for p in postings)


async def test_the_job_key_is_kept_for_deduping(page: Page) -> None:
    postings = await IndeedBoard().parse(page)

    assert postings[0].external_id == "5608e4053d127e9f"


async def test_cards_without_a_job_key_are_skipped_not_guessed_at(page: Page) -> None:
    postings = await IndeedBoard().parse(page)

    assert all(p.external_id for p in postings)
    assert all(p.url.startswith("https://in.indeed.com/viewjob?jk=") for p in postings)


async def test_an_empty_page_yields_nothing_rather_than_raising() -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            blank = await browser.new_page()
            await blank.set_content("<html><body>no results</body></html>")

            assert await IndeedBoard().parse(blank) == []
        finally:
            await browser.close()
