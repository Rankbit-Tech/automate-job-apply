"""SmartRecruiters, tested against a listing captured from the live API.

Unlike Greenhouse and Lever, the listing carries no description and no apply URL — those
live on a per-posting detail call. So this source is N+1 by design, and the cap on detail
calls is part of the contract rather than an implementation detail.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from jobpilot.sourcing.http import HttpError
from jobpilot.sourcing.smartrecruiters import SmartRecruitersSource

FIXTURES = Path(__file__).parent / "fixtures" / "ats"
LISTING = json.loads((FIXTURES / "smartrecruiters.json").read_text(encoding="utf-8"))

DETAIL = {
    "id": "744000137613800",
    "name": "Senior Information Security Engineer",
    "postingUrl": "https://jobs.smartrecruiters.com/smartrecruiters/744000137613800",
    "applyUrl": "https://jobs.smartrecruiters.com/smartrecruiters/744000137613800/apply",
    "jobAd": {
        "sections": {
            "jobDescription": {
                "title": "Job Description",
                "text": "<p>Monitor the SIEM, run incident response, and tune detections.</p>",
            },
            "qualifications": {
                "title": "Qualifications",
                "text": "<p>Two years in a security operations centre.</p>",
            },
        }
    },
}


def client(*, detail: dict | None = DETAIL, detail_status: int = 200) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if "/postings/" in request.url.path:
            if detail_status != 200:
                return httpx.Response(detail_status)
            return httpx.Response(200, json=detail)
        return httpx.Response(200, json=LISTING)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_postings_are_read_from_the_listing() -> None:
    postings = await SmartRecruitersSource(client=client()).fetch("smartrecruiters")

    assert postings
    assert postings[0].source == "smartrecruiters"
    assert postings[0].title == "Senior Information Security Engineer"


async def test_the_company_display_name_is_used_not_the_slug() -> None:
    postings = await SmartRecruitersSource(client=client()).fetch("smartrecruiters")

    assert postings[0].company == "SmartRecruiters Inc"


async def test_the_full_location_string_survives() -> None:
    postings = await SmartRecruitersSource(client=client()).fetch("smartrecruiters")

    assert "Poland" in postings[0].location
    assert postings[0].remote is True


async def test_the_description_comes_from_the_detail_call() -> None:
    postings = await SmartRecruitersSource(client=client()).fetch("smartrecruiters")

    assert "incident response" in postings[0].description
    assert "security operations centre" in postings[0].description


async def test_the_description_is_text_not_html() -> None:
    postings = await SmartRecruitersSource(client=client()).fetch("smartrecruiters")

    assert "<p>" not in postings[0].description


async def test_the_apply_url_is_preferred_over_the_posting_url() -> None:
    postings = await SmartRecruitersSource(client=client()).fetch("smartrecruiters")

    assert postings[0].url.endswith("/apply")


async def test_a_detail_call_that_fails_costs_that_description_only() -> None:
    """One bad detail must not lose the posting, nor the rest of the board."""
    postings = await SmartRecruitersSource(client=client(detail_status=500)).fetch("sr")

    assert postings
    assert postings[0].description == ""
    assert postings[0].url.startswith("https://jobs.smartrecruiters.com/")


async def test_the_detail_call_count_is_capped() -> None:
    calls = {"detail": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if "/postings/" in request.url.path:
            calls["detail"] += 1
            return httpx.Response(200, json=DETAIL)
        return httpx.Response(200, json=LISTING)

    source = SmartRecruitersSource(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)), max_details=2
    )
    postings = await source.fetch("smartrecruiters")

    assert calls["detail"] == 2
    assert len(postings) == len(LISTING["content"])  # every posting is still returned


async def test_a_payload_of_the_wrong_shape_is_an_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": "shape"})

    with pytest.raises(HttpError):
        await SmartRecruitersSource(
            client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        ).fetch("sr")


async def test_the_source_is_registered() -> None:
    from jobpilot.sourcing.registry import SOURCE_NAMES, build_sources

    assert "smartrecruiters" in SOURCE_NAMES
    assert any(s.name == "smartrecruiters" for s in build_sources(["smartrecruiters"]))
