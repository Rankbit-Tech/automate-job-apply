"""Fan out, score with the existing classifier, filter, dedupe, rank — and admit what it dropped."""

from __future__ import annotations

from jobpilot.config import MatchingConfig
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import FitLevel
from jobpilot.sourcing.discover import discover
from jobpilot.sourcing.models import Posting

SOC = "Monitor the SIEM around the clock and triage alerts. Two years of experience."
DEVOPS = "Own our Kubernetes estate, the CI pipelines and the Terraform modules we ship."


def posting(
    title: str,
    *,
    company: str = "Acme",
    location: str = "Bengaluru, India",
    description: str = SOC,
    url: str = "https://acme.test/1",
) -> Posting:
    return Posting(
        source="greenhouse",
        board="acme",
        company=company,
        title=title,
        url=url,
        location=location,
        description=description,
    )


class StubSource:
    """A source that serves a fixed list, or explodes, so failures can be asserted on."""

    def __init__(
        self,
        name: str,
        postings: list[Posting] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.name = name
        self._postings = postings or []
        self._error = error

    async def fetch(self, board: str) -> list[Posting]:
        if self._error:
            raise self._error
        return list(self._postings)


def classifier() -> RoleClassifier:
    return RoleClassifier(MatchingConfig())


async def test_relevant_postings_are_kept_and_scored() -> None:
    source = StubSource("greenhouse", [posting("SOC Analyst")])

    report = await discover([source], {"greenhouse": ["acme"]}, classifier=classifier())

    assert len(report.scored) == 1
    assert report.scored[0].fit is FitLevel.HIGH
    assert report.fetched == 1


async def test_irrelevant_roles_are_dropped_and_counted() -> None:
    source = StubSource(
        "greenhouse",
        [posting("SOC Analyst"), posting("DevOps Engineer", description=DEVOPS)],
    )

    report = await discover([source], {"greenhouse": ["acme"]}, classifier=classifier())

    assert len(report.scored) == 1
    assert report.dropped_by_role == 1


async def test_the_wrong_location_is_dropped_and_counted() -> None:
    source = StubSource(
        "greenhouse",
        [posting("SOC Analyst"), posting("SOC Analyst", company="Beta", location="London")],
    )

    report = await discover(
        [source], {"greenhouse": ["acme"]}, classifier=classifier(), location="India"
    )

    assert len(report.scored) == 1
    assert report.dropped_by_location == 1


async def test_the_same_role_at_the_same_company_appears_once() -> None:
    source = StubSource(
        "greenhouse",
        [posting("SOC Analyst"), posting("soc  analyst", url="https://acme.test/2")],
    )

    report = await discover([source], {"greenhouse": ["acme"]}, classifier=classifier())

    assert len(report.scored) == 1
    assert report.duplicates == 1


async def test_a_board_that_fails_is_recorded_not_raised() -> None:
    good = StubSource("greenhouse", [posting("SOC Analyst")])
    bad = StubSource("lever", error=RuntimeError("404 - no such board"))

    report = await discover(
        [good, bad], {"greenhouse": ["acme"], "lever": ["nope"]}, classifier=classifier()
    )

    assert len(report.scored) == 1
    assert "lever/nope" in report.boards_failed
    assert "no such board" in report.boards_failed["lever/nope"]


async def test_a_source_that_was_never_built_is_reported_not_ignored() -> None:
    report = await discover([], {"greenhouse": ["acme"]}, classifier=classifier())

    assert "greenhouse/acme" in report.boards_failed


async def test_high_fits_are_ranked_above_stretches() -> None:
    source = StubSource(
        "greenhouse",
        [
            posting("Cloud Security Engineer", company="Beta", url="https://b.test/1"),
            posting("SOC Analyst", company="Acme", url="https://a.test/1"),
        ],
    )

    report = await discover([source], {"greenhouse": ["acme"]}, classifier=classifier())

    assert report.scored[0].fit is FitLevel.HIGH


async def test_the_summary_states_the_coverage_it_achieved() -> None:
    """Only 4 of Stripe's 553 postings are in India — the user must learn that immediately."""
    source = StubSource(
        "greenhouse",
        [posting("SOC Analyst"), posting("SOC Analyst", company="Beta", location="London")],
    )

    report = await discover(
        [source], {"greenhouse": ["acme"]}, classifier=classifier(), location="India"
    )

    summary = report.summary()
    assert "2 postings" in summary
    assert "1 kept" in summary
    assert "1 on location" in summary


async def test_no_boards_means_an_empty_report_not_a_crash() -> None:
    report = await discover([], {}, classifier=classifier())

    assert report.scored == []
    assert report.fetched == 0
