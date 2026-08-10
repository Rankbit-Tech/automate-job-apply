"""Each ATS adapter, against the real payloads recorded from the live APIs."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from jobpilot.sourcing.ashby import AshbySource
from jobpilot.sourcing.greenhouse import GreenhouseSource
from jobpilot.sourcing.http import HttpError
from jobpilot.sourcing.lever import LeverSource

FIXTURES = Path(__file__).parent / "fixtures" / "ats"


def client_for(fixture: str) -> httpx.AsyncClient:
    payload = json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def client_returning(payload: object) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_greenhouse_postings_carry_a_url_and_the_full_description() -> None:
    source = GreenhouseSource(client=client_for("greenhouse_stripe.json"))

    postings = await source.fetch("stripe")

    assert postings
    first = postings[0]
    assert first.source == "greenhouse"
    assert first.board == "stripe"
    assert first.url.startswith("http")
    assert first.title
    assert len(first.description) > 200  # the JD arrives inline, not as a link


async def test_greenhouse_html_descriptions_are_converted_to_text() -> None:
    source = GreenhouseSource(client=client_for("greenhouse_stripe.json"))

    postings = await source.fetch("stripe")

    assert "<p>" not in postings[0].description
    assert "&lt;" not in postings[0].description


async def test_greenhouse_locations_survive() -> None:
    source = GreenhouseSource(client=client_for("greenhouse_stripe.json"))

    postings = await source.fetch("stripe")

    assert any(p.location for p in postings)


async def test_lever_postings_are_parsed_from_a_bare_list() -> None:
    source = LeverSource(client=client_for("lever_demo.json"))

    postings = await source.fetch("leverdemo")

    assert postings
    assert postings[0].source == "lever"
    assert postings[0].title
    assert postings[0].url.startswith("https://jobs.lever.co/")


async def test_lever_stitches_the_description_back_together() -> None:
    """Lever splits a JD across descriptionPlain, lists[] and additionalPlain."""
    source = LeverSource(client=client_for("lever_demo.json"))

    postings = await source.fetch("leverdemo")

    assert len(postings[0].description) > 400


async def test_ashby_postings_are_parsed() -> None:
    source = AshbySource(client=client_for("ashby.json"))

    postings = await source.fetch("ashby")

    assert postings
    assert postings[0].source == "ashby"
    assert postings[0].url.startswith("http")
    assert len(postings[0].description) > 200


async def test_a_payload_of_the_wrong_shape_is_an_http_error() -> None:
    with pytest.raises(HttpError):
        await GreenhouseSource(client=client_returning({"unexpected": "shape"})).fetch("stripe")


async def test_lever_rejects_a_payload_that_is_not_a_list() -> None:
    with pytest.raises(HttpError):
        await LeverSource(client=client_returning({"jobs": []})).fetch("leverdemo")


async def test_entries_missing_a_title_or_url_are_dropped_not_crashed_on() -> None:
    payload = {
        "jobs": [
            {"title": "", "absolute_url": "https://x.test/1"},
            {"title": "SOC Analyst", "absolute_url": ""},
            {"title": "Real Job", "absolute_url": "https://x.test/3", "content": "hi"},
        ]
    }

    postings = await GreenhouseSource(client=client_returning(payload)).fetch("stripe")

    assert [p.title for p in postings] == ["Real Job"]


async def test_ashby_skips_unlisted_postings() -> None:
    """An unlisted posting is not open to applicants."""
    payload = {
        "jobs": [
            {"title": "Hidden", "jobUrl": "https://x.test/1", "isListed": False},
            {"title": "Open", "jobUrl": "https://x.test/2", "isListed": True},
        ]
    }

    postings = await AshbySource(client=client_returning(payload)).fetch("ashby")

    assert [p.title for p in postings] == ["Open"]
