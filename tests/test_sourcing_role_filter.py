"""Filtering discovery by the role you typed, not just by the configured keywords.

The keyword classifier answers "is this security work?". The role filter answers "is this
the job I searched for?". Both are needed: searching "SOC Analyst" should not return every
security opening at every company.
"""

from __future__ import annotations

from jobpilot.config import MatchingConfig
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.sourcing.discover import discover
from jobpilot.sourcing.models import Posting

SOC = "Monitor the SIEM around the clock and triage alerts. Two years of experience."


def posting(title: str, *, url: str = "https://acme.test/1", company: str = "Acme") -> Posting:
    return Posting(
        source="greenhouse",
        board="acme",
        company=company,
        title=title,
        url=url,
        location="Bengaluru, India",
        description=SOC,
    )


class StubSource:
    def __init__(self, postings: list[Posting]) -> None:
        self.name = "greenhouse"
        self._postings = postings

    async def fetch(self, board: str) -> list[Posting]:
        return list(self._postings)


def classifier() -> RoleClassifier:
    return RoleClassifier(MatchingConfig())


async def run(postings: list[Posting], role: str = ""):
    return await discover(
        [StubSource(postings)],
        {"greenhouse": ["acme"]},
        classifier=classifier(),
        role=role,
    )


async def test_no_role_keeps_everything_the_classifier_liked() -> None:
    report = await run([posting("SOC Analyst"), posting("Cloud Security Engineer")])

    assert len(report.scored) == 2


async def test_a_typed_role_narrows_to_matching_titles() -> None:
    report = await run(
        [
            posting("SOC Analyst"),
            posting("Cloud Security Engineer", url="https://acme.test/2"),
        ],
        role="SOC Analyst",
    )

    assert [s.posting.title for s in report.scored] == ["SOC Analyst"]


async def test_role_matching_ignores_case_and_extra_words_in_the_title() -> None:
    report = await run([posting("Senior soc analyst, Bengaluru")], role="SOC Analyst")

    assert len(report.scored) == 1


async def test_every_word_of_the_role_must_appear() -> None:
    report = await run([posting("Security Analyst")], role="SOC Analyst")

    assert report.scored == []


async def test_postings_dropped_by_the_role_filter_are_counted() -> None:
    report = await run(
        [
            posting("SOC Analyst"),
            posting("Cloud Security Engineer", url="https://acme.test/2"),
        ],
        role="SOC Analyst",
    )

    assert report.dropped_by_role == 1


async def test_the_summary_still_adds_up_with_a_role_filter() -> None:
    report = await run(
        [
            posting("SOC Analyst"),
            posting("Cloud Security Engineer", url="https://acme.test/2"),
        ],
        role="SOC Analyst",
    )

    assert report.fetched == 2
    assert len(report.scored) + report.dropped_by_role + report.dropped_by_location == 2
