"""Decide whether an opening is a High fit, a Stretch, or No match.

Pure functions over text — no browser, no network — so this is the part that is cheap
to test and cheap to tune. All keyword lists come from config/settings.yaml.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from jobpilot.config import MatchingConfig
from jobpilot.models import FitLevel

# "5+ years", "3-5 years", "minimum 4 yrs", "4 to 6 years"
_YEARS_RE = re.compile(
    r"(?P<low>\d{1,2})\s*(?:\+|-|–|to)?\s*(?P<high>\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)

_SENIOR_TERMS = (
    "senior",
    "sr.",
    "sr ",
    "lead",
    "manager",
    "architect",
    "staff",
    "consultant iii",
    "iii",
    "iv",
)
_JUNIOR_TERMS = (
    "junior",
    "jr.",
    "jr ",
    "l1",
    "l2",
    "tier 1",
    "tier 2",
    "associate",
    "analyst i",
    "entry level",
    "fresher",
    "trainee",
    "graduate",
)


@lru_cache(maxsize=2048)
def _keyword_pattern(keyword: str) -> re.Pattern[str]:
    """Word-boundary match so 'soc' never fires on 'social' or 'associate'."""
    return re.compile(rf"(?<!\w){re.escape(keyword.casefold())}(?!\w)")


def _hits(text: str, keywords: list[str]) -> list[str]:
    lowered = text.casefold()
    return [k for k in keywords if _keyword_pattern(k).search(lowered)]


def required_years(text: str) -> int | None:
    """Smallest 'N years' figure mentioned. None when the text says nothing."""
    values: list[int] = []
    for match in _YEARS_RE.finditer(text):
        low = int(match.group("low"))
        if 0 <= low <= 30:
            values.append(low)
    return min(values) if values else None


@dataclass(slots=True)
class Classification:
    fit: FitLevel
    score: float
    matched_keywords: list[str] = field(default_factory=list)
    reason: str = ""

    @property
    def is_relevant(self) -> bool:
        return self.fit is not FitLevel.NONE


class RoleClassifier:
    """Scores a role title (and optional description) against the configured keywords."""

    #: A title hit is worth this much more than a description hit.
    TITLE_WEIGHT = 3.0
    DESCRIPTION_WEIGHT = 1.0

    def __init__(self, config: MatchingConfig) -> None:
        self.config = config

    # ---- public -----------------------------------------------------------------------

    def classify(self, title: str, description: str = "") -> Classification:
        title = (title or "").strip()
        if not title:
            return Classification(FitLevel.NONE, 0.0, reason="empty title")

        blob = f"{title}\n{description}"

        excluded = _hits(title, self.config.exclude_keywords)
        if excluded:
            return Classification(
                FitLevel.NONE,
                0.0,
                matched_keywords=excluded,
                reason=f"excluded by {', '.join(excluded)}",
            )

        title_high = _hits(title, self.config.high_fit_keywords)
        title_stretch = _hits(title, self.config.stretch_keywords)
        desc_high = [
            k for k in _hits(description, self.config.high_fit_keywords) if k not in title_high
        ]
        desc_stretch = [
            k for k in _hits(description, self.config.stretch_keywords) if k not in title_stretch
        ]

        score = (
            self.TITLE_WEIGHT * (len(title_high) * 2 + len(title_stretch))
            + self.DESCRIPTION_WEIGHT * (len(desc_high) * 2 + len(desc_stretch))
        )
        matched = [*title_high, *title_stretch, *desc_high, *desc_stretch]

        if not matched:
            return Classification(FitLevel.NONE, 0.0, reason="no security keywords found")

        fit = FitLevel.HIGH if title_high else FitLevel.STRETCH
        reasons: list[str] = [f"matched {', '.join(matched[:6])}"]

        lowered_title = title.casefold()
        if fit is FitLevel.HIGH and any(t in lowered_title for t in _SENIOR_TERMS):
            fit = FitLevel.STRETCH
            reasons.append("senior title")
        if any(t in lowered_title for t in _JUNIOR_TERMS):
            score += 2.0
            reasons.append("entry/mid level")

        years = required_years(blob)
        if years is not None:
            if years > self.config.max_years_required:
                if fit is FitLevel.HIGH:
                    fit = FitLevel.STRETCH
                reasons.append(f"asks {years}+ years")
            else:
                score += 1.0

        return Classification(fit, round(score, 2), matched, "; ".join(reasons))

    def rank(self, candidates: list[tuple[str, str, str]]) -> list[tuple[str, str, Classification]]:
        """Rank (title, url, description) triples best-first, dropping No-match entries."""
        scored = [
            (title, url, self.classify(title, description))
            for title, url, description in candidates
        ]
        relevant = [s for s in scored if s[2].is_relevant]
        relevant.sort(key=lambda s: (s[2].fit is not FitLevel.HIGH, -s[2].score))
        return relevant
