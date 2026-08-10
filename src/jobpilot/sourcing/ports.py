"""The boundary every ATS source implements."""

from __future__ import annotations

from typing import Protocol

from jobpilot.sourcing.models import Posting


class SourcePort(Protocol):
    """Turn one board token into that board's live postings."""

    name: str

    async def fetch(self, board: str) -> list[Posting]: ...
