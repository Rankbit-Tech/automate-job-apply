"""Detect the things we refuse to fight: CAPTCHAs, login walls, OTP prompts.

The brief is explicit — flag and skip. Guessing our way past a login wall would create
accounts on third-party sites, which is out of scope.
"""

from __future__ import annotations

import re

from playwright.async_api import Page

from jobpilot.models import BlockReason

#: Challenges a human has to click. reCAPTCHA v3 and invisible Turnstile are absent on
#: purpose: they score you in the background and never ask for anything, so treating
#: them as blockers throws away perfectly fillable forms.
_INTERACTIVE_CAPTCHA_SELECTORS = (
    "iframe[src*='recaptcha/api2/anchor']",  # the "I'm not a robot" checkbox
    "iframe[src*='hcaptcha.com/captcha']",
    "iframe[title*='captcha' i]",
    "#cf-challenge-running",
    "div.g-recaptcha:not([data-size='invisible'])",
    ".h-captcha",
)

#: Enough of a page to be worth working with, even if the status code was unfriendly.
_MIN_RENDERED_TEXT = 400
_MIN_RENDERED_LINKS = 5

_CAPTCHA_TEXT = re.compile(
    r"verify (you are|you're) (a )?human|i'?m not a robot|complete the captcha|security check",
    re.IGNORECASE,
)

_LOGIN_TEXT = re.compile(
    r"sign in to (apply|continue)|log ?in to (apply|continue)|create an account to apply|"
    r"please (sign|log) ?in|existing user\?? sign in",
    re.IGNORECASE,
)

_OTP_TEXT = re.compile(
    r"\bOTP\b|one[- ]time (password|code)|verification code sent|enter the code we sent",
    re.IGNORECASE,
)

_ACCOUNT_HOST_HINTS = (
    "myworkdayjobs.com",
    "taleo.net",
    "successfactors.com",
    "icims.com",
    "naukri.com",
    "instahyre.com",
    "linkedin.com",
    "indeed.com",
)

_LOGIN_URL_RE = re.compile(r"/(login|signin|sign-in|auth|account/login)(\?|/|$)", re.IGNORECASE)


async def detect_block(page: Page, status: int | None = None) -> BlockReason | None:
    """Cheapest checks first; returns None when the page looks workable."""
    url = page.url or ""
    if any(host in url for host in _ACCOUNT_HOST_HINTS):
        return BlockReason.ACCOUNT_REQUIRED
    if _LOGIN_URL_RE.search(url):
        return BlockReason.LOGIN_REQUIRED

    # A status code alone proves nothing: plenty of careers sites answer an automated
    # client with 403 or 404 and still render the whole page. Believe the DOM instead.
    if status is not None and status >= 400 and not await _rendered_something(page):
        return BlockReason.BROKEN_LINK

    if await _interactive_captcha(page):
        return BlockReason.CAPTCHA

    try:
        text = (await page.inner_text("body", timeout=3000))[:20_000]
    except Exception:
        return None

    if _CAPTCHA_TEXT.search(text) and await _interactive_captcha(page):
        return BlockReason.CAPTCHA
    if _OTP_TEXT.search(text):
        return BlockReason.OTP_REQUIRED
    if _LOGIN_TEXT.search(text) and await _has_password_field(page):
        return BlockReason.LOGIN_REQUIRED
    return None


async def _rendered_something(page: Page) -> bool:
    """Did the server send a real page despite the status code?"""
    try:
        stats: dict[str, int] = await page.evaluate(
            "() => ({"
            " text: (document.body ? document.body.innerText.length : 0),"
            " links: document.querySelectorAll('a[href]').length,"
            " fields: document.querySelectorAll('input, select, textarea').length })"
        )
    except Exception:
        return False
    return (
        stats["text"] >= _MIN_RENDERED_TEXT
        or stats["links"] >= _MIN_RENDERED_LINKS
        or stats["fields"] > 0
    )


async def _interactive_captcha(page: Page) -> bool:
    """True only for a challenge a person would have to solve."""
    for selector in _INTERACTIVE_CAPTCHA_SELECTORS:
        try:
            locator = page.locator(selector).first
            if not await locator.is_visible(timeout=400):
                continue
            box = await locator.bounding_box()
            # Invisible reCAPTCHA mounts a 0x0 (or offscreen) iframe.
            if box and box["width"] > 40 and box["height"] > 20:
                return True
        except Exception:
            continue
    return False


async def _has_password_field(page: Page) -> bool:
    try:
        return await page.locator("input[type='password']").count() > 0
    except Exception:
        return False


HUMAN_MESSAGES: dict[BlockReason, str] = {
    BlockReason.CAPTCHA: "CAPTCHA on the page — apply manually.",
    BlockReason.LOGIN_REQUIRED: "Site requires sign-in before applying.",
    BlockReason.ACCOUNT_REQUIRED: "This ATS requires an account (out of scope) — apply manually.",
    BlockReason.OTP_REQUIRED: "OTP/SMS verification required — apply manually.",
    BlockReason.BROKEN_LINK: "Careers link is broken or returned an error.",
    BlockReason.NO_FORM_FOUND: "No application form found on the page.",
    BlockReason.UNSUPPORTED_WIDGET: "Form uses a widget we cannot fill reliably.",
    BlockReason.NAVIGATION_FAILED: "Page failed to load.",
}
