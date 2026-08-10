"""HTML job descriptions to plain text.

Greenhouse double-encodes: its `content` field is HTML entities that decode *into* HTML, so
this unescapes twice. Block elements become newlines rather than spaces because the research
harvester splits evidence on line breaks — flatten them and a 7,000-character job
description turns into one unciteable blob.
"""

from __future__ import annotations

import html
import re

_BLOCK_END = re.compile(
    r"</\s*(p|div|li|ul|ol|h[1-6]|tr|section|article|blockquote)\s*>|<\s*br\s*/?\s*>",
    re.IGNORECASE,
)
_TAG = re.compile(r"<[^>]+>")
_INLINE_SPACE = re.compile(r"[^\S\n]+")


def html_to_text(raw: str | None) -> str:
    """Readable text with one line per block element."""
    if not raw:
        return ""

    text = html.unescape(raw)  # entity-encoded HTML -> real HTML
    text = _BLOCK_END.sub("\n", text)
    text = _TAG.sub(" ", text)
    text = html.unescape(text)  # entities that were inside the content

    lines = (_INLINE_SPACE.sub(" ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)
