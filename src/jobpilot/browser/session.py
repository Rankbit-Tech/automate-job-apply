"""Browser lifecycle and page-level helpers."""

from __future__ import annotations

import asyncio
import contextlib
import re
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    Response,
    async_playwright,
)

from jobpilot.config import BrowserConfig
from jobpilot.logging_setup import get_logger

log = get_logger(__name__)

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str, max_len: int = 48) -> str:
    slug = _SLUG_RE.sub("-", text.casefold()).strip("-")
    return (slug[:max_len] or "item").strip("-")


def _headful_user_agent(browser_version: str) -> str:
    """A normal Chrome UA built from the browser we actually launched.

    Playwright's default announces "HeadlessChrome", which a lot of corporate careers
    sites answer with a 403. Deriving the version from the running browser keeps this
    honest about what we are, without waving a flag that gets us blocked.
    """
    major = (browser_version or "").split(".")[0] or "131"
    platform = {
        "win32": "Windows NT 10.0; Win64; x64",
        "darwin": "Macintosh; Intel Mac OS X 10_15_7",
    }.get(sys.platform, "X11; Linux x86_64")
    return (
        f"Mozilla/5.0 ({platform}) AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major}.0.0.0 Safari/537.36"
    )


class BrowserSession:
    """Owns the Playwright process and hands out isolated contexts.

    One context per company: cookies and storage never leak between employers, and a
    site that hangs cannot poison the next one.
    """

    def __init__(self, config: BrowserConfig) -> None:
        self.config = config
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._user_agent: str | None = None

    async def __aenter__(self) -> BrowserSession:
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(
            headless=self.config.headless,
            slow_mo=self.config.slow_mo_ms or 0,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                # A surprising number of enterprise careers sites (and their WAFs) break
                # Chromium's HTTP/2 with ERR_HTTP2_PROTOCOL_ERROR. HTTP/1.1 just works.
                "--disable-http2",
            ],
        )
        self._user_agent = self.config.user_agent or _headful_user_agent(self._browser.version)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        # Teardown must never raise. A dead Playwright driver ("Connection closed while
        # reading from the driver") surfaced out of the submit endpoint as a bare 500,
        # so the human who clicked Confirm & Submit saw a crash instead of a verdict.
        if self._browser:
            with contextlib.suppress(Exception):
                await self._browser.close()
        if self._pw:
            with contextlib.suppress(Exception):
                await self._pw.stop()
        self._browser = None
        self._pw = None

    @asynccontextmanager
    async def page(self) -> AsyncIterator[Page]:
        if self._browser is None:
            raise RuntimeError("BrowserSession must be used as an async context manager")

        context: BrowserContext = await self._browser.new_context(
            user_agent=self._user_agent,
            extra_http_headers={
                "Accept-Language": f"{self.config.locale},en;q=0.9",
                "Upgrade-Insecure-Requests": "1",
            },
            locale=self.config.locale,
            timezone_id=self.config.timezone,
            viewport={
                "width": self.config.viewport_width,
                "height": self.config.viewport_height,
            },
            accept_downloads=False,
            ignore_https_errors=True,
        )
        context.set_default_navigation_timeout(self.config.nav_timeout_ms)
        context.set_default_timeout(self.config.action_timeout_ms)
        page = await context.new_page()
        try:
            yield page
        finally:
            with contextlib.suppress(Exception):
                await context.close()


async def goto(page: Page, url: str, *, settle_ms: int = 1500) -> Response | None:
    """Navigate and give client-rendered pages a moment to paint.

    Careers pages are overwhelmingly SPAs; `domcontentloaded` alone routinely lands on
    an empty shell, and `networkidle` alone times out on sites with polling widgets.
    """
    response = await page.goto(url, wait_until="domcontentloaded")
    try:
        await page.wait_for_load_state("networkidle", timeout=settle_ms * 4)
    except Exception:
        await page.wait_for_timeout(settle_ms)
    return response


async def autoscroll(page: Page, steps: int = 6, pause_ms: int = 350) -> None:
    """Trigger lazy-loaded job lists.

    Anti-bot scripts on some careers sites throw from inside any injected evaluate
    (`k.botDetected`), which used to abort the whole company. Scrolling is an
    optimisation, so a page that refuses it just gets scanned unscrolled.
    """
    try:
        for _ in range(steps):
            previous = await page.evaluate("document.body.scrollHeight")
            await page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
            await page.wait_for_timeout(pause_ms)
            current = await page.evaluate("document.body.scrollHeight")
            if current == previous:
                break
        await page.evaluate("window.scrollTo(0, 0)")
    except Exception as exc:
        log.debug("Could not scroll %s: %s", page.url, str(exc).splitlines()[0][:120])


async def click_load_more(page: Page, max_clicks: int = 4) -> int:
    """Expand paginated job lists that hide roles behind a 'Load more' button."""
    pattern = re.compile(r"^(load|show|view)\s+(more|all)", re.IGNORECASE)
    clicks = 0
    for _ in range(max_clicks):
        button = page.get_by_role("button", name=pattern).first
        try:
            if not await button.is_visible(timeout=1200):
                break
            await button.click(timeout=3000)
            await page.wait_for_timeout(900)
            clicks += 1
        except Exception:
            break
    return clicks


class ArtifactWriter:
    """Writes screenshots and page snapshots under data/artifacts/<company>/."""

    def __init__(self, root: Path, company: str) -> None:
        self.dir = root / slugify(company)
        self.dir.mkdir(parents=True, exist_ok=True)

    def _stamp(self) -> str:
        return datetime.now(UTC).strftime("%Y%m%d-%H%M%S")

    async def screenshot(self, page: Page, name: str, *, full_page: bool = True) -> str:
        path = self.dir / f"{self._stamp()}-{slugify(name)}.png"
        try:
            await page.screenshot(path=str(path), full_page=full_page)
        except Exception as exc:
            # Very tall pages occasionally exceed the surface limit; a viewport shot
            # is still worth having for review.
            log.debug("Full-page screenshot failed (%s); falling back to viewport", exc)
            await page.screenshot(path=str(path), full_page=False)
        return str(path)

    async def save_html(self, page: Page, name: str) -> str:
        path = self.dir / f"{self._stamp()}-{slugify(name)}.html"
        await asyncio.to_thread(path.write_text, await page.content(), "utf-8")
        return str(path)

    def write_text(self, name: str, content: str, suffix: str = ".txt") -> str:
        path = self.dir / f"{self._stamp()}-{slugify(name)}{suffix}"
        path.write_text(content, encoding="utf-8")
        return str(path)
