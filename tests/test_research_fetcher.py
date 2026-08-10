"""The one part of the research layer that needs a real browser.

Proves that what the model is shown is the job description, not the site's navigation,
cookie banner, and analytics.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from playwright.async_api import Error as PlaywrightError

from jobpilot.browser.session import BrowserSession
from jobpilot.config import BrowserConfig
from jobpilot.research.fetcher import PlaywrightFetcher
from jobpilot.research.harvester import harvest

FIXTURES = Path(__file__).parent / "fixtures"
JD = (FIXTURES / "job_description.html").as_uri()


@pytest.fixture
async def browser() -> AsyncIterator[BrowserSession]:
    config = BrowserConfig(headless=True, nav_timeout_ms=20_000, action_timeout_ms=8_000)
    try:
        async with BrowserSession(config) as session:
            yield session
    except PlaywrightError as exc:  # pragma: no cover - depends on local install
        pytest.skip(f"Chromium is not installed: {exc}")


async def test_reads_the_posting_body(browser: BrowserSession) -> None:
    async with browser.page() as page:
        text = await PlaywrightFetcher(page).fetch(JD)

    assert "SOC Analyst" in text
    assert "monitor our SIEM" in text
    assert "detection rules" in text


async def test_navigation_and_boilerplate_are_left_behind(browser: BrowserSession) -> None:
    async with browser.page() as page:
        text = await PlaywrightFetcher(page).fetch(JD)

    assert "Cookie preferences" not in text  # footer
    assert "Life at Acme" not in text  # nav
    assert "dataLayer" not in text  # script
    assert "rebeccapurple" not in text  # style


async def test_the_posting_becomes_citable_evidence(browser: BrowserSession) -> None:
    async with browser.page() as page:
        evidence = await harvest(PlaywrightFetcher(page), [JD])

    assert len(evidence) >= 3
    assert [e.id for e in evidence[:3]] == ["e1", "e2", "e3"]
    assert any("incident response tooling" in e.snippet for e in evidence)
    assert all(e.url == JD for e in evidence)


async def test_a_dead_url_costs_one_page_not_the_run(browser: BrowserSession) -> None:
    missing = (FIXTURES / "does_not_exist.html").as_uri()

    async with browser.page() as page:
        evidence = await harvest(PlaywrightFetcher(page), [missing, JD])

    assert evidence  # the good page still came through
    assert all(e.url == JD for e in evidence)
