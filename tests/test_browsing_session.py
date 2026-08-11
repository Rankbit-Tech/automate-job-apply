"""The browse loop: paced, capped, and incapable of submitting anything."""

from __future__ import annotations

from jobpilot.browsing.session import BrowseResult, collect
from jobpilot.config import MatchingConfig
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import FitLevel
from jobpilot.sourcing.models import Posting

SOC = "Monitor the SIEM and triage alerts for the security operations centre."
SALES = "Own a quota selling our product to banks. Cyber security domain knowledge a plus."


def posting(title: str, jk: str, *, description: str = SOC, location: str = "Bengaluru") -> Posting:
    return Posting(
        source="indeed",
        board="in.indeed.com",
        company="Acme",
        title=title,
        url=f"https://in.indeed.com/viewjob?jk={jk}",
        location=location,
        description=description,
        external_id=jk,
    )


class StubBoard:
    """Serves one page of results per call, so paging can be asserted on."""

    name = "indeed"
    terms_note = "stub"

    def __init__(self, pages: list[list[Posting]]) -> None:
        self.pages = pages
        self.visited: list[str] = []

    def search_url(self, role: str, location: str, page: int = 0) -> str:
        return f"https://in.indeed.com/jobs?q={role}&start={page * 10}"

    async def parse(self, page: object) -> list[Posting]:
        index = len(self.visited) - 1
        return list(self.pages[index]) if 0 <= index < len(self.pages) else []


class StubPage:
    """Stands in for a Playwright page; records what it was asked to open."""

    def __init__(self, board: StubBoard) -> None:
        self.board = board

    async def goto(self, url: str, **kwargs: object) -> None:
        self.board.visited.append(url)

    async def wait_for_timeout(self, ms: float) -> None:
        return None


def classifier() -> RoleClassifier:
    return RoleClassifier(MatchingConfig())


async def run(pages: list[list[Posting]], **kwargs: object) -> BrowseResult:
    board = StubBoard(pages)
    return await collect(
        board,
        StubPage(board),  # type: ignore[arg-type]
        role="SOC Analyst",
        location="Bengaluru",
        classifier=classifier(),
        settle_ms=0,
        **kwargs,
    )


async def test_relevant_results_come_back_scored() -> None:
    result = await run([[posting("SOC Analyst", "a1")]])

    assert len(result.scored) == 1
    assert result.scored[0].fit is FitLevel.HIGH
    assert result.seen == 1


async def test_irrelevant_results_are_dropped_and_counted() -> None:
    result = await run(
        [[posting("SOC Analyst", "a1"), posting("Sales Executive", "a2", description=SALES)]]
    )

    assert len(result.scored) == 1
    assert result.dropped == 1


async def test_it_walks_pages_until_the_cap() -> None:
    pages = [[posting(f"SOC Analyst {i}", f"j{i}")] for i in range(5)]

    result = await run(pages, max_pages=3)

    assert result.pages_read == 3
    assert len(result.scored) == 3


async def test_it_stops_early_when_a_page_returns_nothing() -> None:
    """Running off the end of the results is not worth two more page loads."""
    pages: list[list[Posting]] = [[posting("SOC Analyst", "a1")], [], [posting("SOC", "a3")]]

    result = await run(pages, max_pages=5)

    assert result.pages_read == 2


async def test_the_same_job_seen_twice_is_kept_once() -> None:
    repeat = [[posting("SOC Analyst", "same")], [posting("SOC Analyst", "same")]]

    result = await run(repeat, max_pages=2)

    assert len(result.scored) == 1
    assert result.duplicates == 1


async def test_every_page_load_is_paced() -> None:
    """Back-to-back requests are what detection systems look for."""
    seen: list[float] = []

    class RecordingPage(StubPage):
        async def wait_for_timeout(self, ms: float) -> None:
            seen.append(ms)

    board = StubBoard([[posting("SOC Analyst", "a1")], [posting("SOC Analyst", "a2")]])
    await collect(
        board,
        RecordingPage(board),  # type: ignore[arg-type]
        role="SOC Analyst",
        location="Bengaluru",
        classifier=classifier(),
        max_pages=2,
        settle_ms=1500,
    )

    assert seen
    assert all(ms >= 1500 for ms in seen)


async def test_no_results_at_all_is_an_empty_result_not_an_error() -> None:
    result = await run([[]])

    assert result.scored == []
    assert result.seen == 0
