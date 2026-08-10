from __future__ import annotations

import pytest

from jobpilot.config import MatchingConfig
from jobpilot.matching.classifier import RoleClassifier, required_years
from jobpilot.models import FitLevel


@pytest.fixture
def classifier() -> RoleClassifier:
    return RoleClassifier(MatchingConfig())


@pytest.mark.parametrize(
    "title,expected",
    [
        ("SOC Analyst L1", FitLevel.HIGH),
        ("Security Analyst", FitLevel.HIGH),
        ("Incident Response Specialist", FitLevel.HIGH),
        ("VAPT Engineer", FitLevel.HIGH),
        ("Cloud Security Engineer", FitLevel.STRETCH),
        ("GRC Analyst", FitLevel.STRETCH),
        ("Senior Security Analyst", FitLevel.STRETCH),
        ("Frontend Developer", FitLevel.NONE),
        ("Security Guard", FitLevel.NONE),
        ("Security Analyst Intern", FitLevel.NONE),
        ("Director of Information Security", FitLevel.NONE),
    ],
)
def test_titles_are_classified(classifier: RoleClassifier, title: str, expected: FitLevel) -> None:
    assert classifier.classify(title).fit is expected


def test_soc_does_not_match_social_or_associate(classifier: RoleClassifier) -> None:
    assert classifier.classify("Social Media Manager").fit is FitLevel.NONE
    assert classifier.classify("Associate Product Owner").fit is FitLevel.NONE


def test_over_qualified_requirement_downgrades_to_stretch(classifier: RoleClassifier) -> None:
    result = classifier.classify("SOC Analyst", "We need 8+ years of experience in security operations")
    assert result.fit is FitLevel.STRETCH
    assert "asks 8+ years" in result.reason


def test_description_only_match_is_a_stretch(classifier: RoleClassifier) -> None:
    result = classifier.classify("Analyst", "Work with our SIEM and threat hunting team")
    assert result.fit is FitLevel.STRETCH
    assert "siem" in result.matched_keywords


@pytest.mark.parametrize(
    "text,expected",
    [
        ("3-5 years of experience", 3),
        ("minimum 4 yrs", 4),
        ("5+ years", 5),
        ("no numbers here", None),
    ],
)
def test_required_years(text: str, expected: int | None) -> None:
    assert required_years(text) == expected


def test_ranking_puts_high_fit_first(classifier: RoleClassifier) -> None:
    ranked = classifier.rank(
        [
            ("Cloud Security Engineer", "https://x/1", ""),
            ("SOC Analyst L1", "https://x/2", "SIEM, incident response"),
            ("Graphic Designer", "https://x/3", ""),
        ]
    )
    assert [title for title, _, _ in ranked] == ["SOC Analyst L1", "Cloud Security Engineer"]
