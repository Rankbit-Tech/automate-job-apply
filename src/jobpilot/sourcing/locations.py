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


def location_matches(location: str, wanted: str) -> bool:
    """True when every word of `wanted` appears as a whole word in `location`."""
    want = tokens(wanted)
    if not want:
        return True
    return want <= tokens(location)
