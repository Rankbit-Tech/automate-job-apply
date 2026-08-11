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

#: Cities that appear under two names, often in the same result set. Each group is
#: interchangeable; a posting written either way matches a search written either way.
#:
#: Only genuine renamings and long-established colloquial forms are here. Adding
#: near-neighbours ("Noida" for "Delhi") would quietly widen searches beyond what was asked.
_CITY_ALIASES: tuple[frozenset[str], ...] = (
    frozenset({"bengaluru", "bangalore"}),
    frozenset({"mumbai", "bombay"}),
    frozenset({"chennai", "madras"}),
    frozenset({"kolkata", "calcutta"}),
    frozenset({"pune", "poona"}),
    frozenset({"gurugram", "gurgaon"}),
    frozenset({"thiruvananthapuram", "trivandrum"}),
    frozenset({"visakhapatnam", "vizag"}),
    frozenset({"mysuru", "mysore"}),
    frozenset({"vadodara", "baroda"}),
    frozenset({"kochi", "cochin"}),
    frozenset({"puducherry", "pondicherry"}),
)

#: name -> every name that means the same place, itself included.
_ALIAS_LOOKUP: dict[str, frozenset[str]] = {
    name: group for group in _CITY_ALIASES for name in group
}


def tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").casefold()))


def _expand(words: set[str]) -> set[str]:
    """Add every alternative name for any city mentioned."""
    expanded = set(words)
    for word in words:
        expanded |= _ALIAS_LOOKUP.get(word, frozenset())
    return expanded


def contains_all_words(haystack: str, wanted: str) -> bool:
    """True when every word of `wanted` appears as a whole word in `haystack`.

    An empty `wanted` matches everything, so an unset filter is a no-op rather than a
    filter that quietly removes every row.

    City renamings are honoured in both directions — searching "Bengaluru" finds a posting
    written "Bangalore" and the reverse — but only whole words are ever compared, so
    "Indianapolis" still does not match "India".
    """
    want = tokens(wanted)
    if not want:
        return True

    have = _expand(tokens(haystack))
    # Each wanted word matches if it, or any of its alternative names, is present.
    return all(bool(_ALIAS_LOOKUP.get(word, frozenset({word})) & have) for word in want)


def location_matches(location: str, wanted: str) -> bool:
    """Whole-word location match. See `contains_all_words`."""
    return contains_all_words(location, wanted)


def title_matches(title: str, role: str) -> bool:
    """Whole-word role match against a job title.

    Strict on purpose: searching "SOC Analyst" matches "Senior SOC Analyst, Bengaluru" but
    not "Security Analyst". A looser rule would make a typed search feel arbitrary.
    """
    return contains_all_words(title, role)
