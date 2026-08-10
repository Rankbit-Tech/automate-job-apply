"""Fetch pages and cut them into the numbered snippets the model may cite.

Retrieval is best-effort by design: a careers site that times out, redirects to a login,
or returns an empty shell must cost us that one page and nothing more. A thin dossier is
a fine outcome — the verdict layer will report low confidence and the pipeline falls back
to the keyword classifier.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence

from jobpilot.models import Evidence
from jobpilot.research.ports import FetchPort

log = logging.getLogger(__name__)

DEFAULT_MAX_SNIPPETS = 12
DEFAULT_SNIPPET_CHARS = 600
DEFAULT_MIN_SNIPPET_CHARS = 40

_LINE_BREAK = re.compile(r"[\r\n]+")
_WHITESPACE = re.compile(r"[^\S\r\n]+")


def paragraphs(text: str) -> Iterable[str]:
    """One block per line break, with internal whitespace collapsed.

    Splitting on single newlines rather than blank lines is deliberate: our production
    text comes from a browser's `innerText`, which separates block elements with exactly
    one newline. Blank-line splitting would collapse a whole job description into a single
    snippet and lose every boundary the citation check depends on.
    """
    for block in _LINE_BREAK.split(text):
        cleaned = _WHITESPACE.sub(" ", block).strip()
        if cleaned:
            yield cleaned


def _truncate(text: str, limit: int) -> str:
    """Cut to `limit` characters, preferring a word boundary."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip()


async def harvest(
    fetcher: FetchPort,
    urls: Sequence[str],
    *,
    max_snippets: int = DEFAULT_MAX_SNIPPETS,
    snippet_chars: int = DEFAULT_SNIPPET_CHARS,
    min_snippet_chars: int = DEFAULT_MIN_SNIPPET_CHARS,
) -> list[Evidence]:
    """Retrieve `urls` in order and return evidence numbered e1, e2, ... .

    Pages that fail, or that carry nothing longer than `min_snippet_chars`, are skipped.
    """
    evidence: list[Evidence] = []
    seen: set[str] = set()

    for url in urls:
        if len(evidence) >= max_snippets:
            break

        try:
            text = await fetcher.fetch(url)
        except Exception as exc:  # a bad page must not end the research
            log.debug("research: skipping %s — %s", url, exc)
            continue

        if not text:
            continue

        for block in paragraphs(text):
            if len(block) < min_snippet_chars:
                continue

            snippet = _truncate(block, snippet_chars)
            key = snippet.casefold()
            if key in seen:
                continue
            seen.add(key)

            evidence.append(Evidence(id=f"e{len(evidence) + 1}", url=url, snippet=snippet))
            if len(evidence) >= max_snippets:
                break

    return evidence
