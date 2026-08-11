"""Indeed (India) search results.

Two things were established by probing the live site on 2026-08-10 rather than guessed:

* `www.indeed.com` answers a browser with a Cloudflare interstitial (403, "Just a
  moment..."). `in.indeed.com` answers normally. Since the roles wanted here are in India,
  the India domain is both the correct one and the reachable one.
* The selectors below are what the page actually uses. `h2.jobTitle` — the one every
  tutorial names — matches nothing; the title lives on `a.jcs-JobTitle`.

Result links are `/rc/clk?...` tracking redirects carrying a per-session token. Those rot.
The job key (`data-jk`) is stable, so every posting is rewritten to `/viewjob?jk=...`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from playwright.async_api import Page

from jobpilot.models import ApplyRoute
from jobpilot.sourcing.models import Posting

DOMAIN = "https://in.indeed.com"
RESULTS_PER_PAGE = 10

#: Result cards, and the title link inside one.
CARD_SELECTOR = "div.job_seen_beacon"
CARD_TITLE_SELECTOR = "div.job_seen_beacon a.jcs-JobTitle"


@dataclass(frozen=True, slots=True)
class PanelDetail:
    """What the right-hand pane reveals about one posting."""

    description: str = ""
    route: ApplyRoute = ApplyRoute.UNKNOWN
    apply_url: str = ""


#: Read the pane Indeed renders when a result is clicked.
#:
#: `/viewjob?jk=...` is Cloudflare-challenged for automated browsers — headed and persistent
#: profile included — so the pane is the only reliable place to read a full description.
#:
#: The two apply buttons differ in a way that is convenient: the offsite one is rendered with
#: an `href` attribute pointing at Indeed's `/applystart` redirect, while Indeed's own hosted
#: button is script-driven and carries no address at all.
_READ_PANEL = """
() => {
  const description = document.querySelector('#jobDescriptionText, [id*="jobDescriptionText"]');
  const button = [...document.querySelectorAll('a, button')].find((el) =>
    /apply on company site|apply on employer site|apply with indeed|apply now/i.test(
      el.innerText || el.getAttribute('aria-label') || ''
    )
  );

  const label = button
    ? (button.innerText || button.getAttribute('aria-label') || '').trim()
    : '';

  return {
    description: (description?.innerText || '').trim(),
    label,
    href: button?.getAttribute('href') || '',
  };
}
"""

#: Read in the browser, so it survives client-side rendering that raw HTML would miss.
_EXTRACT = """
() => [...document.querySelectorAll('div.job_seen_beacon')].map((card) => {
  const anchor = card.querySelector('a[data-jk]');
  const title = card.querySelector('a.jcs-JobTitle');
  return {
    jk: anchor?.getAttribute('data-jk') || '',
    title: (title?.innerText || anchor?.getAttribute('aria-label') || '').trim(),
    company: card.querySelector('[data-testid="company-name"]')?.innerText?.trim() || '',
    location: card.querySelector('[data-testid="text-location"]')?.innerText?.trim() || '',
    snippet: (card.querySelector('[data-testid="belowJobSnippet"]')?.innerText || '').trim(),
  };
})
"""


class IndeedBoard:
    name = "indeed"
    terms_note = (
        "Indeed's terms do not permit automated access. This opens a visible browser you "
        "sign into yourself, reads the results you asked for, and submits nothing."
    )

    def search_url(self, role: str, location: str, page: int = 0) -> str:
        query: dict[str, Any] = {"q": role}
        if location:
            query["l"] = location
        if page:
            query["start"] = page * RESULTS_PER_PAGE
        return f"{DOMAIN}/jobs?{urlencode(query)}"

    async def read_panel(self, page: Page) -> PanelDetail:
        """Read the open job pane: full description, where to apply, and how."""
        found: dict[str, str] = await page.evaluate(_READ_PANEL)

        label = (found.get("label") or "").casefold()
        href = (found.get("href") or "").strip()

        if "company site" in label or "employer site" in label:
            route = ApplyRoute.COMPANY_SITE
        elif "indeed" in label or "apply now" in label:
            route = ApplyRoute.PLATFORM
        else:
            route = ApplyRoute.UNKNOWN

        return PanelDetail(
            description=found.get("description") or "",
            route=route,
            # Only an offsite posting has somewhere to send you.
            apply_url=href if route is ApplyRoute.COMPANY_SITE else "",
        )

    async def open_result(self, page: Page, index: int) -> bool:
        """Click result `index` so its pane renders. False if it could not be opened."""
        cards = page.locator(CARD_TITLE_SELECTOR)
        if index >= await cards.count():
            return False
        try:
            await cards.nth(index).click(timeout=8000)
        except Exception:
            return False
        return True

    async def parse(self, page: Page) -> list[Posting]:
        """Read every result card on the page currently loaded."""
        cards: list[dict[str, str]] = await page.evaluate(_EXTRACT)

        postings: list[Posting] = []
        for card in cards:
            job_key = (card.get("jk") or "").strip()
            title = (card.get("title") or "").strip()
            if not job_key or not title:
                # No stable address, or no title to classify. Guessing either would put a
                # row in the worklist that cannot be applied to.
                continue

            postings.append(
                Posting(
                    source=self.name,
                    board="in.indeed.com",
                    company=card.get("company") or "",
                    title=title,
                    url=f"{DOMAIN}/viewjob?jk={job_key}",
                    location=card.get("location") or "",
                    description=card.get("snippet") or "",
                    external_id=job_key,
                )
            )
        return postings
