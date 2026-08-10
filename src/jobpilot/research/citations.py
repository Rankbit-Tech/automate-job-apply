"""Throw away every claim the retrieved evidence does not actually support.

Pure functions over text — no model, no network — so this is the part that decides what
the human is allowed to see, and the part that is cheapest to test.

Three rules, applied in order:

1. A claim with no citation is dropped. The model does not get to assert things.
2. A citation pointing at an evidence id we never retrieved is dropped; if that leaves
   the claim with nothing, the claim goes too.
3. A claim whose own words barely appear in the text it cites is dropped. This is the
   one that matters — a plausible sentence with a real citation stapled to it is the
   failure mode that actually reaches users.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from jobpilot.models import Claim, Evidence

#: Below this fraction of a claim's content words appearing in its cited text, we assume
#: the model wrote past its sources.
DEFAULT_MIN_SUPPORT = 0.5

_TOKEN_RE = re.compile(r"[a-z0-9]+")

#: Words that carry no evidence value, so they cannot make a claim look supported.
_STOPWORD_TEXT = """
    a an and are as at be been being but by can could did do does for from had has have
    he her his i if in into is it its me more most must my no nor not of on only or our
    out over own she should so some such than that the their them then there these they
    this those to too under up us very was we were what when which who will with would
    you your
"""

_STOPWORDS = frozenset(_STOPWORD_TEXT.split())


def _singular(word: str) -> str:
    """'years' -> 'year', but leave 'less' and short words alone."""
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def content_tokens(text: str) -> set[str]:
    """Meaning-carrying words, lowercased, de-pluralised, punctuation stripped."""
    return {
        _singular(tok)
        for tok in _TOKEN_RE.findall(text.casefold())
        if len(tok) > 1 and tok not in _STOPWORDS
    }


def support_ratio(claim_text: str, cited_text: str) -> float:
    """How much of the claim's vocabulary is actually present in what it cites."""
    claim = content_tokens(claim_text)
    if not claim:
        return 0.0
    return len(claim & content_tokens(cited_text)) / len(claim)


@dataclass(slots=True, frozen=True)
class Rejection:
    claim: str
    reason: str


@dataclass(slots=True)
class ValidationResult:
    kept: list[Claim] = field(default_factory=list)
    rejected: list[Rejection] = field(default_factory=list)

    @property
    def rejection_count(self) -> int:
        return len(self.rejected)


def validate_claims(
    claims: list[Claim],
    evidence: list[Evidence],
    min_support: float = DEFAULT_MIN_SUPPORT,
) -> ValidationResult:
    """Keep only claims that cite real evidence and stay inside what it says."""
    by_id = {e.id: e for e in evidence}
    result = ValidationResult()

    for claim in claims:
        if not claim.evidence_ids:
            result.rejected.append(Rejection(claim.text, "uncited"))
            continue

        cited = [i for i in claim.evidence_ids if i in by_id]
        if not cited:
            invented = ", ".join(claim.evidence_ids)
            result.rejected.append(Rejection(claim.text, f"cites unknown evidence: {invented}"))
            continue

        cited_text = " ".join(by_id[i].snippet for i in cited)
        if support_ratio(claim.text, cited_text) < min_support:
            result.rejected.append(Rejection(claim.text, "not supported by cited text"))
            continue

        result.kept.append(claim.model_copy(update={"evidence_ids": cited}))

    return result
