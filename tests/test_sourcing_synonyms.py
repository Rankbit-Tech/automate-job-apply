"""City synonyms — because half of India's job postings use the old name.

One live Greenhouse board wrote the same city as "Bangalore, India" and "Bengaluru, India"
in the same result set. A filter that treats those as different places silently halves the
results and gives no hint why.
"""

from __future__ import annotations

import pytest

from jobpilot.sourcing.locations import location_matches


@pytest.mark.parametrize(
    ("posting_location", "searched_for"),
    [
        ("Bangalore, India", "Bengaluru"),
        ("Bengaluru, Karnataka", "Bangalore"),
        ("Gurgaon, Haryana", "Gurugram"),
        ("Gurugram", "Gurgaon"),
        ("Mumbai, Maharashtra", "Bombay"),
        ("Bombay", "Mumbai"),
        ("Chennai", "Madras"),
        ("Kolkata, West Bengal", "Calcutta"),
        ("Pune", "Poona"),
        ("Thiruvananthapuram", "Trivandrum"),
        ("Visakhapatnam", "Vizag"),
        ("Mysuru", "Mysore"),
    ],
)
def test_a_city_matches_under_either_name(posting_location: str, searched_for: str) -> None:
    assert location_matches(posting_location, searched_for)


def test_synonyms_do_not_make_unrelated_cities_match() -> None:
    assert not location_matches("Bengaluru, Karnataka", "Mumbai")
    assert not location_matches("Pune, Maharashtra", "Chennai")


def test_a_multi_word_filter_still_needs_every_word() -> None:
    assert location_matches("Bangalore, India", "Bengaluru India")
    assert not location_matches("Bangalore, United States", "Bengaluru India")


def test_the_indianapolis_trap_survives_synonyms() -> None:
    """Adding synonyms must not reintroduce substring matching."""
    assert not location_matches("Indianapolis, IN", "India")


def test_case_and_punctuation_are_still_ignored() -> None:
    assert location_matches("(BANGALORE, INDIA)", "bengaluru")
