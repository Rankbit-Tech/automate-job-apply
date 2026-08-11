"""What a posting asks for that your resume does not mention.

The classifier answers "should I apply?". This answers "what should I fix?" — which is the
more useful question over a whole job hunt, and it needs no model, no network and no key.

Deliberately simple: whole words, de-pluralised, ordinary English removed, ranked by how
often the posting repeats them. It is not trying to understand the posting; it is trying to
put the ten words most worth adding to your CV in front of you.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from jobpilot.research.citations import content_tokens

DEFAULT_LIMIT = 12

#: Words a job posting is full of that say nothing about a skill.
#:
#: Stemmed at import, because filtering happens on stems — "plus" reduces to "plu", so a
#: raw list would never match it and every posting would report "plus" as a missing skill.
_BOILERPLATE_WORDS = """
    ability able about across all also and any applicant application apply are around
    based best both build building business candidate career close closely collaborate
    come company cross culture daily deliver drive driven each ensure environment equal
    every excellent experience fast for from full good great growth have help high
    hiring including into join learn level like look looking love make making manage
    need new opportunity other our own part partner people plus position preferred
    provide required requirement responsibility role skill solution some strong such
    support team their them there they this through time together using very want
    welcome well what when where which will with within work working world would year
    you your
"""

_BOILERPLATE: frozenset[str] = frozenset(
    stem for word in _BOILERPLATE_WORDS.split() for stem in content_tokens(word)
)

_WORD = re.compile(r"[a-z][a-z0-9+.#-]{1,}")


def _terms(text: str) -> list[str]:
    """Meaning-carrying stems, de-pluralised, boilerplate removed."""
    return [
        token
        for token in content_tokens(text)
        if token not in _BOILERPLATE and len(token) > 2 and _WORD.fullmatch(token)
    ]


def _surface_forms(text: str) -> dict[str, str]:
    """Stem -> the word as it is actually written.

    Matching has to de-pluralise so "rules" and "rule" are one term, but a report that
    tells you to add "kubernete" to your CV has lost the plot. Stems compare; the words
    people actually wrote are what gets printed.
    """
    forms: dict[str, Counter[str]] = {}
    for raw in re.findall(r"[a-z0-9+.#-]+", text.casefold()):
        # Keep dots and pluses inside a word — "node.js", "security+", "c++" — but not the
        # sentence punctuation that happens to sit against it.
        word = raw.strip(".,-")
        if not word:
            continue
        for stem in content_tokens(word):
            forms.setdefault(stem, Counter())[word] += 1
    return {stem: seen.most_common(1)[0][0] for stem, seen in forms.items()}


@dataclass(slots=True)
class GapReport:
    missing: list[str] = field(default_factory=list)
    covered: list[str] = field(default_factory=list)
    coverage: float = 0.0

    def summary(self) -> str:
        if not self.missing and not self.covered:
            return "Nothing to compare."
        head = f"Your resume covers {self.coverage:.0%} of what this posting asks for."
        if self.missing:
            head += " Missing: " + ", ".join(self.missing[:6]) + "."
        return head


def keyword_gap(job_description: str, resume_text: str, limit: int = DEFAULT_LIMIT) -> GapReport:
    """Terms the posting uses that the resume never does, most-repeated first."""
    wanted = _terms(job_description)
    if not wanted:
        return GapReport()

    have = set(_terms(resume_text))
    written = _surface_forms(job_description)

    # Rank by how often the posting repeats a term — repetition is the posting telling you.
    counts = Counter(
        w.strip(".,-") for w in re.findall(r"[a-z0-9+.#-]+", job_description.casefold())
    )

    def weight(stem: str) -> int:
        return counts[written.get(stem, stem)] or counts[stem]

    def shown(stem: str) -> str:
        return written.get(stem, stem)

    unique = set(wanted)
    missing = sorted((s for s in unique if s not in have), key=lambda s: (-weight(s), s))
    covered = sorted(s for s in unique if s in have)

    return GapReport(
        missing=[shown(stem) for stem in missing[:limit]],
        covered=[shown(stem) for stem in covered],
        coverage=len(covered) / len(unique) if unique else 0.0,
    )
