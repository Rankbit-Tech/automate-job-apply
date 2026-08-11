"""A browser profile that remembers you signed in — so JobPilot never has to.

There is no password field anywhere in this project, and this is why. The browser opens
visible, on a profile directory that persists between runs. You sign in once, by hand, in a
real window; the cookies live on your disk under `data/browser-profile/`, exactly as they
would in any browser. JobPilot only ever drives a session you established.

Headless is not offered. A visible window means you can see what is happening, solve a
CAPTCHA if one appears, and close it if you change your mind — none of which is possible
behind a headless driver.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from playwright.async_api import BrowserContext, async_playwright

from jobpilot.config import Settings
from jobpilot.logging_setup import get_logger

log = get_logger(__name__)

PROFILE_DIRNAME = "browser-profile"

#: A normal desktop Chrome UA. Playwright's default announces "HeadlessChrome", which is
#: both untrue for a headed window and a needless signal.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def profile_dir(settings: Settings) -> Path:
    """Where the signed-in session lives. Gitignored, like the rest of `data/`."""
    return settings.resolve(Path("data") / PROFILE_DIRNAME)


@asynccontextmanager
async def signed_in_browser(
    settings: Settings,
    *,
    slow_mo_ms: int = 120,
) -> AsyncIterator[BrowserContext]:
    """Open the persistent, visible profile. Yields a context with one page ready."""
    directory = profile_dir(settings)
    directory.mkdir(parents=True, exist_ok=True)
    log.info("Browser profile: %s", directory)

    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(
            str(directory),
            headless=False,  # never headless: see the module docstring
            slow_mo=slow_mo_ms,
            user_agent=USER_AGENT,
            locale=settings.browser.locale,
            timezone_id=settings.browser.timezone,
            viewport={
                "width": settings.browser.viewport_width,
                "height": settings.browser.viewport_height,
            },
            args=["--disable-blink-features=AutomationControlled", "--disable-http2"],
        )
        context.set_default_navigation_timeout(settings.browser.nav_timeout_ms)
        context.set_default_timeout(settings.browser.action_timeout_ms)
        try:
            yield context
        finally:
            await context.close()
