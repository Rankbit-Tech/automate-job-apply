"""Decide whether a posting is where you want to work.

Whole-word matching, not substring. One Greenhouse board wrote the same city as
"(Bengaluru, India)", "India, Bangalore " and "Bengaluru, India" — and a substring test for
"india" also matches **Indianapolis**, which would quietly fill a worklist with jobs on the
wrong continent.

Known limitation: exact tokens, so "Bangalore" and "Bengaluru" are different words. A
synonyms table is the natural follow-up; it is deliberately not guessed at here.
"""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").casefold()))


def contains_all_words(haystack: str, wanted: str) -> bool:
    """True when every word of `wanted` appears as a whole word in `haystack`.

    An empty `wanted` matches everything, so an unset filter is a no-op rather than a
    filter that quietly removes every row.
    """
    want = tokens(wanted)
    if not want:
        return True
    return want <= tokens(haystack)


def location_matches(location: str, wanted: str) -> bool:
    """Whole-word location match. See `contains_all_words`."""
    return contains_all_words(location, wanted)


def title_matches(title: str, role: str) -> bool:
    """Whole-word role match against a job title.

    Strict on purpose: searching "SOC Analyst" matches "Senior SOC Analyst, Bengaluru" but
    not "Security Analyst". A looser rule would make a typed search feel arbitrary.
    """
    return contains_all_words(title, role)
