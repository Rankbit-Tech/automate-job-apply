"""Walk a board's search results, score them, and hand back what fits.

Deliberately unhurried and deliberately capped. Every page load waits `settle_ms`, and
`max_pages` bounds the whole run. Both defaults are conservative: hammering a search
endpoint is what gets an account flagged, and a hundred half-relevant rows is not a better
outcome than fifteen good ones.

This module never clicks Apply. It produces `Posting`s; the ordinary pipeline fills them
and stops at Confirm & Submit like everything else.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from playwright.async_api import Page

from jobpilot.browsing.ports import BoardPort
from jobpilot.logging_setup import get_logger
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import FitLevel
from jobpilot.sourcing.discover import ScoredPosting
from jobpilot.sourcing.locations import title_matches
from jobpilot.sourcing.models import Posting

log = get_logger(__name__)

DEFAULT_MAX_PAGES = 3
#: Pause after each page load. Human reading speed, not machine speed.
DEFAULT_SETTLE_MS = 2500


@dataclass(slots=True)
class BrowseResult:
    scored: list[ScoredPosting] = field(default_factory=list)
    seen: int = 0
    dropped: int = 0
    duplicates: int = 0
    pages_read: int = 0

    def summary(self) -> str:
        return (
            f"{self.seen} results over {self.pages_read} page(s) -> "
            f"{len(self.scored)} kept ({self.dropped} not a fit, {self.duplicates} repeated)"
        )


async def collect(
    board: BoardPort,
    page: Page,
    *,
    role: str,
    location: str,
    classifier: RoleClassifier,
    max_pages: int = DEFAULT_MAX_PAGES,
    settle_ms: int = DEFAULT_SETTLE_MS,
    match_title: bool = False,
) -> BrowseResult:
    """Read up to `max_pages` of results for `role` in `location`.

    `match_title` additionally requires the typed role to appear in the job title. It is off
    by default here: a board search already applies its own relevance ranking, and layering
    a strict title filter on top of it discards too much.
    """
    result = BrowseResult()
    seen_keys: set[str] = set()

    for index in range(max_pages):
        url = board.search_url(role, location, page=index)
        await page.goto(url, wait_until="domcontentloaded")
        await page.wait_for_timeout(settle_ms)
        result.pages_read += 1

        postings: list[Posting] = await board.parse(page)
        if not postings:
            log.info("browse: page %d returned nothing; stopping", index + 1)
            break

        result.seen += len(postings)
        for posting in postings:
            key = posting.external_id or posting.url
            if key in seen_keys:
                result.duplicates += 1
                continue
            seen_keys.add(key)

            if match_title and not title_matches(posting.title, role):
                result.dropped += 1
                continue

            verdict = classifier.classify(posting.title, posting.description)
            if verdict.fit is FitLevel.NONE:
                result.dropped += 1
                continue

            result.scored.append(
                ScoredPosting(
                    posting=posting,
                    fit=verdict.fit,
                    score=verdict.score,
                    matched_keywords=verdict.matched_keywords,
                    reason=verdict.reason,
                )
            )

    result.scored.sort(
        key=lambda s: (s.fit is not FitLevel.HIGH, -s.score, s.posting.company, s.posting.title)
    )
    return result
