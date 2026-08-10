"""Ask every board, score every posting, and report honestly what was thrown away.

The counters are not decoration. These ATSes skew heavily to US and EU companies — only 4
of Stripe's 553 live postings are in India — so a user filtering for India can easily get
two results and conclude the tool is broken. `summary()` tells them within one run that the
filter worked and the *source pool* is the limitation.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field

from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import FitLevel
from jobpilot.sourcing.locations import location_matches, title_matches
from jobpilot.sourcing.models import Posting
from jobpilot.sourcing.ports import SourcePort

DEFAULT_CONCURRENCY = 6


@dataclass(frozen=True, slots=True)
class ScoredPosting:
    posting: Posting
    fit: FitLevel
    score: float
    matched_keywords: list[str]
    reason: str


@dataclass(slots=True)
class DiscoveryReport:
    scored: list[ScoredPosting] = field(default_factory=list)
    fetched: int = 0
    boards_ok: list[str] = field(default_factory=list)
    boards_failed: dict[str, str] = field(default_factory=dict)
    dropped_by_location: int = 0
    dropped_by_role: int = 0
    duplicates: int = 0

    def summary(self) -> str:
        return (
            f"{self.fetched} postings from {len(self.boards_ok)} board(s), "
            f"{len(self.boards_failed)} failed -> {len(self.scored)} kept "
            f"(dropped {self.dropped_by_location} on location, "
            f"{self.dropped_by_role} on role, {self.duplicates} duplicate)"
        )


async def discover(
    sources: Sequence[SourcePort],
    boards: dict[str, list[str]],
    *,
    classifier: RoleClassifier,
    location: str = "",
    role: str = "",
    concurrency: int = DEFAULT_CONCURRENCY,
) -> DiscoveryReport:
    """Fetch, score, filter, dedupe and rank. Never raises because one board is down.

    `role` and the classifier answer different questions. The classifier asks "is this
    security work I could do?"; `role` asks "is this the job I searched for?". Searching
    "SOC Analyst" should not return every security opening at every company, so both apply.
    """
    report = DiscoveryReport()
    by_name = {source.name: source for source in sources}
    semaphore = asyncio.Semaphore(concurrency)
    collected: list[Posting] = []

    async def pull(source_name: str, board: str) -> None:
        label = f"{source_name}/{board}"
        source = by_name.get(source_name)
        if source is None:
            report.boards_failed[label] = f"no source named {source_name!r} was built"
            return

        async with semaphore:
            try:
                postings = await source.fetch(board)
            except Exception as exc:
                report.boards_failed[label] = str(exc)[:200]
                return

        report.boards_ok.append(label)
        report.fetched += len(postings)
        collected.extend(postings)

    await asyncio.gather(
        *(pull(name, board) for name, tokens in boards.items() for board in tokens)
    )

    seen: set[tuple[str, str]] = set()
    for posting in collected:
        if not location_matches(posting.location, location):
            report.dropped_by_location += 1
            continue

        if not title_matches(posting.title, role):
            report.dropped_by_role += 1
            continue

        result = classifier.classify(posting.title, posting.description)
        if result.fit is FitLevel.NONE:
            report.dropped_by_role += 1
            continue

        if posting.dedupe_key in seen:
            report.duplicates += 1
            continue
        seen.add(posting.dedupe_key)

        report.scored.append(
            ScoredPosting(
                posting=posting,
                fit=result.fit,
                score=result.score,
                matched_keywords=result.matched_keywords,
                reason=result.reason,
            )
        )

    # Company and title break ties so two runs over the same data agree.
    report.scored.sort(
        key=lambda s: (s.fit is not FitLevel.HIGH, -s.score, s.posting.company, s.posting.title)
    )
    report.boards_ok.sort()
    return report
