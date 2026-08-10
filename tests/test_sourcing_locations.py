"""Matching messy location strings without matching Indianapolis to India."""

from __future__ import annotations

import pytest

from jobpilot.sourcing.locations import location_matches


@pytest.mark.parametrize(
    "location",
    [
        "(Bengaluru, India)",
        "India, Bangalore ",
        "Bengaluru, India",
        "Remote - India",
        "INDIA",
    ],
)
def test_the_same_place_written_five_ways_all_match(location: str) -> None:
    """All five spellings are real — they came from one Greenhouse board."""
    assert location_matches(location, "India")


@pytest.mark.parametrize("location", ["London", "Indianapolis, IN", "West Indies", ""])
def test_places_that_merely_look_similar_do_not_match(location: str) -> None:
    assert not location_matches(location, "India")


def test_an_empty_filter_matches_everything() -> None:
    assert location_matches("London", "")
    assert location_matches("", "")


def test_every_word_of_the_filter_must_be_present() -> None:
    assert location_matches("Bengaluru, India", "Bengaluru India")
    assert not location_matches("Mumbai, India", "Bengaluru India")


def test_punctuation_and_case_are_ignored() -> None:
    assert location_matches("PUNE (INDIA)", "pune")
