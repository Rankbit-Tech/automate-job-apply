"""Reading the job panel — the surface that is not Cloudflare-challenged.

`/viewjob?jk=...` returns 403 "Just a moment..." to an automated browser, headed and
persistent profile included (verified 2026-08-10). The search page returns 200, and clicking
a result renders the full description in a right-hand pane. So everything is read from
there, and the blocked URL is never navigated to.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from playwright.async_api import Page, async_playwright

from jobpilot.browsing.indeed import IndeedBoard
from jobpilot.models import ApplyRoute

FIXTURES = Path(__file__).parent / "fixtures" / "boards"


async def _page(name: str) -> AsyncIterator[Page]:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.set_content(
                (FIXTURES / name).read_text(encoding="utf-8"), wait_until="domcontentloaded"
            )
            yield page
        finally:
            await browser.close()


@pytest.fixture
async def offsite_panel() -> AsyncIterator[Page]:
    async for page in _page("indeed_panel.html"):
        yield page


@pytest.fixture
async def hosted_panel() -> AsyncIterator[Page]:
    async for page in _page("indeed_panel_platform.html"):
        yield page


async def test_the_full_description_is_read_from_the_panel(offsite_panel: Page) -> None:
    detail = await IndeedBoard().read_panel(offsite_panel)

    assert "monitor the SIEM" in detail.description
    assert len(detail.description) > 150


async def test_an_offsite_posting_is_recognised_and_its_link_captured(
    offsite_panel: Page,
) -> None:
    """This is the 56% JobPilot can already apply to with no account risk."""
    detail = await IndeedBoard().read_panel(offsite_panel)

    assert detail.route is ApplyRoute.COMPANY_SITE
    assert detail.apply_url.startswith("https://in.indeed.com/applystart?jk=")


async def test_a_hosted_posting_is_recognised_and_has_no_link(hosted_panel: Page) -> None:
    """Indeed's own apply button is script-driven — there is nothing to follow."""
    detail = await IndeedBoard().read_panel(hosted_panel)

    assert detail.route is ApplyRoute.PLATFORM
    assert detail.apply_url == ""


async def test_the_description_still_comes_back_for_a_hosted_posting(
    hosted_panel: Page,
) -> None:
    detail = await IndeedBoard().read_panel(hosted_panel)

    assert "detection rules" in detail.description


async def test_a_panel_that_never_rendered_is_empty_not_an_error() -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            blank = await browser.new_page()
            await blank.set_content("<html><body>nothing here</body></html>")

            detail = await IndeedBoard().read_panel(blank)

            assert detail.description == ""
            assert detail.route is ApplyRoute.UNKNOWN
            assert detail.apply_url == ""
        finally:
            await browser.close()
