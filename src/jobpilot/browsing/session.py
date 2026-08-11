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
from jobpilot.models import ApplyRoute, FitLevel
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
    #: Postings the employer takes on their own site — JobPilot can fill these.
    company_site: int = 0
    #: Postings the board hosts itself — these need your account there.
    platform: int = 0

    def summary(self) -> str:
        head = (
            f"{self.seen} results over {self.pages_read} page(s) -> "
            f"{len(self.scored)} kept ({self.dropped} not a fit, {self.duplicates} repeated)"
        )
        if self.company_site or self.platform:
            head += (
                f"; {self.company_site} on the employer's own site, "
                f"{self.platform} hosted by the board"
            )
        return head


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
    enrich: bool = True,
) -> BrowseResult:
    """Read up to `max_pages` of results for `role` in `location`.

    `match_title` additionally requires the typed role to appear in the job title. It is off
    by default here: a board search already applies its own relevance ranking, and layering
    a strict title filter on top of it discards too much.

    `enrich` opens each promising result to read its full description and find out where it
    wants you to apply. It is done *after* the cheap classification on purpose — every click
    is a request, and opening postings the classifier has already rejected spends the
    request budget that keeps this run unremarkable.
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
        for position, posting in enumerate(postings):
            key = posting.external_id or posting.url
            if key in seen_keys:
                result.duplicates += 1
                continue
            seen_keys.add(key)

            if match_title and not title_matches(posting.title, role):
                result.dropped += 1
                continue

            # First pass on the card's teaser text — cheap, and rejects most of the page.
            verdict = classifier.classify(posting.title, posting.description)
            if verdict.fit is FitLevel.NONE:
                result.dropped += 1
                continue

            if enrich:
                posting = await _read_detail(board, page, position, posting, settle_ms)
                # The full description is a far better signal than the teaser was.
                verdict = classifier.classify(posting.title, posting.description)
                if verdict.fit is FitLevel.NONE:
                    result.dropped += 1
                    continue

            if posting.apply_route is ApplyRoute.COMPANY_SITE:
                result.company_site += 1
            elif posting.apply_route is ApplyRoute.PLATFORM:
                result.platform += 1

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


async def _read_detail(
    board: BoardPort,
    page: Page,
    position: int,
    posting: Posting,
    settle_ms: int,
) -> Posting:
    """Open one result and fold what its pane says back into the posting.

    Failure here is not fatal. A pane that will not open costs this posting its full
    description and its apply route; it does not cost the run.
    """
    if not await board.open_result(page, position):
        return posting

    # Full pause, not a shortened one. Clicking sixteen cards in quick succession made the
    # next search return zero results — the clicks count as much as the page loads do.
    await page.wait_for_timeout(settle_ms)
    detail = await board.read_panel(page)

    return posting.model_copy(
        update={
            "description": detail.description or posting.description,
            "apply_route": detail.route,
            "apply_url": detail.apply_url,
        }
    )
