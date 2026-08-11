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

from typing import Any
from urllib.parse import urlencode

from playwright.async_api import Page

from jobpilot.sourcing.models import Posting

DOMAIN = "https://in.indeed.com"
RESULTS_PER_PAGE = 10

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
