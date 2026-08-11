"""What a job board has to provide to be browsable."""

from __future__ import annotations

from typing import Protocol

from playwright.async_api import Page

from jobpilot.sourcing.models import Posting


class BoardPort(Protocol):
    """One search-results site: how to ask it, and how to read what comes back."""

    name: str

    #: Shown once before the browser opens, so the user knows what they are agreeing to.
    terms_note: str

    def search_url(self, role: str, location: str, page: int = 0) -> str: ...

    async def parse(self, page: Page) -> list[Posting]: ...
