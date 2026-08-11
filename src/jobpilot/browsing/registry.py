"""Board name to board adapter."""

from __future__ import annotations

from collections.abc import Callable

from jobpilot.browsing.indeed import IndeedBoard
from jobpilot.browsing.ports import BoardPort

_BOARDS: dict[str, Callable[[], BoardPort]] = {"indeed": IndeedBoard}

BOARD_NAMES: tuple[str, ...] = tuple(_BOARDS)


def build_board(name: str) -> BoardPort:
    """The named board, or an error saying which names exist.

    Naukri and LinkedIn are absent on purpose rather than by oversight: probing them on
    2026-08-10 returned 403 from Akamai and Cloudflare respectively, before any sign-in.
    An adapter that cannot load a page is not worth shipping.
    """
    board = _BOARDS.get(name)
    if board is None:
        raise ValueError(f"unknown board {name!r}; valid: {', '.join(BOARD_NAMES)}")
    return board()
