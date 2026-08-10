"""The production `FetchPort`: a Playwright page, reduced to its readable text.

Careers pages are almost all client-rendered, so an HTTP client would fetch an empty
shell. We already drive a browser to fill the form — this reuses it for retrieval, which
is why the research layer needs no search API and costs nothing to run.
"""

from __future__ import annotations

from playwright.async_api import Page

from jobpilot.browser.session import goto

#: Chrome that carries no information about the job. Hidden before the text is read so
#: `innerText` skips it, then restored so the page is left as we found it.
_NOISE_SELECTOR = (
    "script, style, noscript, svg, nav, footer, header, aside, iframe, "
    '[role="navigation"], [role="banner"], [role="contentinfo"]'
)

_READABLE_TEXT_JS = """
(selector) => {
  const hidden = [];
  document.querySelectorAll(selector).forEach((el) => {
    hidden.push([el, el.style.display]);
    el.style.display = 'none';
  });
  const text = document.body ? document.body.innerText : '';
  hidden.forEach(([el, previous]) => { el.style.display = previous; });
  return text;
}
"""


class TextFetcher:
    """A `FetchPort` over text we already have.

    The pipeline reads each posting once while picking the role; feeding that text back in
    here means research costs no extra navigation. Unknown URLs return empty, exactly as a
    dead link would.
    """

    def __init__(self, pages: dict[str, str] | None = None) -> None:
        self.pages = dict(pages or {})
        self.requested: list[str] = []

    async def fetch(self, url: str) -> str:
        self.requested.append(url)
        return self.pages.get(url, "")


class PlaywrightFetcher:
    """Navigates one page at a time and returns what a reader would see."""

    def __init__(self, page: Page, *, settle_ms: int = 1200) -> None:
        self.page = page
        self.settle_ms = settle_ms

    async def fetch(self, url: str) -> str:
        """Navigate and return readable text. Raises only after a reset and one retry.

        A failed navigation parks the tab on chrome-error://chromewebdata/, and Chromium
        then interrupts the *next* goto with "interrupted by another navigation" — so
        without the reset-and-retry below, one dead careers link would silently cost us
        every remaining page of the dossier, not just its own.
        """
        last: Exception | None = None
        for _ in range(2):
            try:
                await goto(self.page, url, settle_ms=self.settle_ms)
                break
            except Exception as exc:
                last = exc
                await self._reset()
        else:
            raise last if last else RuntimeError(f"could not navigate to {url}")

        text: str = await self.page.evaluate(_READABLE_TEXT_JS, _NOISE_SELECTOR)
        return text or ""

    async def _reset(self) -> None:
        """Park on a blank page so the error navigation cannot interrupt the next one."""
        for _ in range(2):
            try:
                await self.page.goto("about:blank", wait_until="load")
                return
            except Exception:  # the error page is still committing; try once more
                continue
