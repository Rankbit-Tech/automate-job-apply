"""Which company boards to ask, grouped by which ATS they live on.

A board token is the slug in a careers URL — `boards.greenhouse.io/stripe` is `stripe`.
There is no public directory of these, so the list is curated by hand. That is the
unglamorous part of this feature and there is no way around it in v1.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from jobpilot.sourcing.registry import SOURCE_NAMES


class BoardsError(RuntimeError):
    """The board list is unusable."""


def load_boards(path: Path) -> dict[str, list[str]]:
    """Read and validate `boards.yaml` into {source: [token, ...]}."""
    if not path.exists():
        raise FileNotFoundError(
            f"No board list at {path}. Copy config/boards.example.yaml to config/boards.yaml."
        )

    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise BoardsError(f"{path} must be a mapping of source -> list of board tokens")

    out: dict[str, list[str]] = {}
    for source, tokens in raw.items():
        if source not in SOURCE_NAMES:
            raise BoardsError(
                f"{path}: unknown source {source!r}; valid: {', '.join(SOURCE_NAMES)}"
            )
        if not isinstance(tokens, list):
            raise BoardsError(f"{path}: {source} must be a list of board tokens")

        seen: set[str] = set()
        cleaned: list[str] = []
        for token in tokens:
            text = str(token).strip()
            if text and text not in seen:
                seen.add(text)
                cleaned.append(text)
        if cleaned:
            out[source] = cleaned

    if not out:
        raise BoardsError(f"{path} lists no boards")
    return out
