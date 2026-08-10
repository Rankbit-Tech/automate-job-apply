"""Which boards to ask, and which sources exist."""

from __future__ import annotations

from pathlib import Path

import pytest

from jobpilot.sourcing.boards import BoardsError, load_boards
from jobpilot.sourcing.registry import SOURCE_NAMES, build_sources


def write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "boards.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def test_boards_load_grouped_by_source(tmp_path: Path) -> None:
    path = write(tmp_path, "greenhouse:\n  - stripe\n  - figma\nlever:\n  - leverdemo\n")

    assert load_boards(path) == {"greenhouse": ["stripe", "figma"], "lever": ["leverdemo"]}


def test_duplicate_tokens_are_collapsed_keeping_order(tmp_path: Path) -> None:
    path = write(tmp_path, "greenhouse:\n  - stripe\n  - figma\n  - stripe\n")

    assert load_boards(path) == {"greenhouse": ["stripe", "figma"]}


def test_an_unknown_source_is_rejected_by_name(tmp_path: Path) -> None:
    path = write(tmp_path, "monster:\n  - acme\n")

    with pytest.raises(BoardsError, match="monster"):
        load_boards(path)


def test_an_empty_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(BoardsError, match="no boards"):
        load_boards(write(tmp_path, "greenhouse: []\n"))


def test_a_missing_file_says_where_it_looked(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="boards.yaml"):
        load_boards(tmp_path / "boards.yaml")


def test_the_registry_builds_every_known_source() -> None:
    sources = build_sources(SOURCE_NAMES)

    assert {s.name for s in sources} == set(SOURCE_NAMES)


def test_an_unknown_source_name_lists_the_valid_ones() -> None:
    with pytest.raises(ValueError, match="greenhouse"):
        build_sources(["monster"])


def test_the_shipped_example_file_parses() -> None:
    """A broken example would fail the very first thing a new user does."""
    example = Path(__file__).resolve().parents[1] / "config" / "boards.example.yaml"

    assert load_boards(example)
