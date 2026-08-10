"""Turning fetched pages into the numbered evidence the model is allowed to cite."""

from __future__ import annotations

from jobpilot.research.fake import FakeFetcher
from jobpilot.research.harvester import harvest

JD_PAGE = """
SOC Analyst

We are hiring a SOC Analyst to monitor our SIEM and triage alerts around the clock.

You will need two years of hands-on experience with incident response tooling.
"""

ABOUT_PAGE = """
Acme runs a managed detection and response service for mid-market banks in India.
"""


async def test_paragraphs_become_numbered_evidence_carrying_their_url() -> None:
    fetcher = FakeFetcher({"https://acme.test/jd": JD_PAGE})

    evidence = await harvest(fetcher, ["https://acme.test/jd"])

    assert [e.id for e in evidence] == ["e1", "e2"]
    assert all(e.url == "https://acme.test/jd" for e in evidence)
    assert "SIEM" in evidence[0].snippet


async def test_short_fragments_like_nav_links_are_dropped() -> None:
    fetcher = FakeFetcher({"https://acme.test/jd": "Home\nCareers\nContact\n" + JD_PAGE})

    evidence = await harvest(fetcher, ["https://acme.test/jd"])

    assert all(len(e.snippet) >= 40 for e in evidence)
    assert not any(e.snippet == "Home" for e in evidence)


async def test_a_dead_page_contributes_nothing_and_does_not_stop_the_others() -> None:
    fetcher = FakeFetcher({"https://acme.test/about": ABOUT_PAGE})

    evidence = await harvest(fetcher, ["https://acme.test/missing", "https://acme.test/about"])

    assert len(evidence) == 1
    assert evidence[0].url == "https://acme.test/about"


async def test_a_fetch_that_raises_is_skipped_not_propagated() -> None:
    class ExplodingFetcher:
        async def fetch(self, url: str) -> str:
            if "bad" in url:
                raise TimeoutError("navigation timed out")
            return ABOUT_PAGE

    evidence = await harvest(ExplodingFetcher(), ["https://acme.test/bad", "https://acme.test/ok"])

    assert len(evidence) == 1


async def test_the_same_paragraph_on_two_pages_is_kept_once() -> None:
    fetcher = FakeFetcher({"https://acme.test/a": ABOUT_PAGE, "https://acme.test/b": ABOUT_PAGE})

    evidence = await harvest(fetcher, ["https://acme.test/a", "https://acme.test/b"])

    assert len(evidence) == 1


async def test_snippet_count_is_capped() -> None:
    page = "\n\n".join(f"Paragraph number {i} about security operations work." for i in range(20))
    fetcher = FakeFetcher({"https://acme.test/jd": page})

    evidence = await harvest(fetcher, ["https://acme.test/jd"], max_snippets=5)

    assert len(evidence) == 5


async def test_a_long_paragraph_is_truncated() -> None:
    page = "Security operations. " * 200
    fetcher = FakeFetcher({"https://acme.test/jd": page})

    evidence = await harvest(fetcher, ["https://acme.test/jd"], snippet_chars=120)

    assert len(evidence[0].snippet) <= 120


async def test_no_urls_means_no_evidence() -> None:
    assert await harvest(FakeFetcher(), []) == []


async def test_blocks_separated_by_single_newlines_are_separate_evidence() -> None:
    """A browser's innerText separates block elements with one newline, not a blank line."""
    page = (
        "We are hiring a SOC Analyst to monitor our SIEM platform daily.\n"
        "You will need two years of hands-on incident response experience.\n"
    )
    fetcher = FakeFetcher({"https://acme.test/jd": page})

    evidence = await harvest(fetcher, ["https://acme.test/jd"])

    assert len(evidence) == 2
