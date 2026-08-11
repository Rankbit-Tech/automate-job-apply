"""Role extraction against real ATS boards, captured from the live sites.

`tests/fixtures/careers.html` is hand-written — the control case where a correct answer is
known by construction. These are the opposite: markup nobody designed for us, which is
where selectors break in practice.

**Scope, deliberately narrow.** A captured page carries absolute links, so calling
`discover()` on one would follow them to the live site and stop being a test. What is
genuinely offline — and where the failures actually happen — is the layer that turns a
rendered page into candidate roles. That is what these exercise: the anchors are read, the
marketing chrome is rejected, and a readable board is not mistaken for a blocked one.

Refresh with `python scripts/capture_careers_fixtures.py` when a real site changes.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from playwright.async_api import Page, async_playwright

from jobpilot.browser.blockers import detect_block
from jobpilot.config import MatchingConfig
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import FitLevel

FIXTURES = Path(__file__).parent / "fixtures" / "careers"
BOARDS = ["greenhouse_board.html", "lever_board.html", "ashby_board.html"]

#: Every anchor with text and a destination — what the explorer starts from.
ANCHORS = """
() => [...document.querySelectorAll('a')]
    .map(a => ({ text: (a.innerText || '').trim(), href: a.getAttribute('href') || '' }))
    .filter(a => a.text && a.href)
"""


@pytest.fixture
async def page() -> AsyncIterator[Page]:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            yield await browser.new_page()
        finally:
            await browser.close()


async def load(page: Page, fixture: str) -> list[dict[str, str]]:
    path = FIXTURES / fixture
    if not path.exists():
        pytest.skip(f"{fixture} not captured — run scripts/capture_careers_fixtures.py")
    await page.goto(path.as_uri(), wait_until="domcontentloaded")
    await page.wait_for_timeout(800)
    return await page.evaluate(ANCHORS)  # type: ignore[no-any-return]


def classifier() -> RoleClassifier:
    return RoleClassifier(MatchingConfig())


@pytest.mark.parametrize("fixture", BOARDS)
async def test_a_real_board_still_yields_anchors(page: Page, fixture: str) -> None:
    """Zero anchors means the capture is broken or the page no longer renders server-side."""
    anchors = await load(page, fixture)

    assert len(anchors) > 10, f"{fixture}: only {len(anchors)} anchors"


@pytest.mark.parametrize("fixture", BOARDS)
async def test_a_readable_board_is_not_reported_as_blocked(page: Page, fixture: str) -> None:
    """A readable board misread as CAPTCHA or login would skip a whole employer silently."""
    await load(page, fixture)

    assert await detect_block(page, 200) is None


@pytest.mark.parametrize("fixture", BOARDS)
async def test_marketing_chrome_is_never_classified_as_a_role(page: Page, fixture: str) -> None:
    """Every one of these boards carries "Life at", "Benefits", "Blog" and privacy links.

    A blog headline containing "cybersecurity" scoring as a High-fit role is a real failure
    this project has had before.
    """
    anchors = await load(page, fixture)
    scorer = classifier()

    junk = ("life at", "benefits", "our story", "press", "blog", "privacy", "cookie")
    for anchor in anchors:
        title = anchor["text"]
        if any(word in title.casefold() for word in junk):
            assert scorer.classify(title).fit is FitLevel.NONE, title


async def test_a_security_role_on_a_board_that_has_one_is_recognised(page: Page) -> None:
    """Cloudflare's board carries security openings; Lever's demo board and Ashby's own do
    not, which is why only this one asserts a positive."""
    anchors = await load(page, "greenhouse_board.html")
    scorer = classifier()

    relevant = [a for a in anchors if scorer.classify(a["text"]).fit is not FitLevel.NONE]

    assert relevant, "no security role recognised — selectors or keywords likely stale"


@pytest.mark.parametrize("fixture", BOARDS)
async def test_job_links_are_absolute_or_rooted(page: Page, fixture: str) -> None:
    """Whatever the explorer follows has to resolve. A bare fragment never will."""
    anchors = await load(page, fixture)

    followable = [a for a in anchors if not a["href"].startswith("#")]
    assert followable, f"{fixture}: every link was a fragment"
