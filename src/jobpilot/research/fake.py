"""Scripted drivers.

Not test scaffolding — `jobpilot eval` and the offline demo use these so the pipeline can
be exercised end to end on a machine with no API key and no internet.
"""

from __future__ import annotations

from typing import Any

from jobpilot.research.fetcher import TextFetcher
from jobpilot.research.ports import Usage

#: The scripted fetcher has a real job in the pipeline too, so it lives in `fetcher.py`.
#: This alias keeps test code reading the way it should.
FakeFetcher = TextFetcher


class FakeLLM:
    """Returns queued responses in order. Queue an exception to simulate a failure."""

    def __init__(self, responses: list[dict[str, Any] | Exception] | None = None) -> None:
        self._responses: list[dict[str, Any] | Exception] = list(responses or [])
        self.prompts: list[str] = []
        self.usage = Usage()
        self.name = "fake"

    async def structured(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        self.prompts.append(prompt)
        assert self._responses, f"FakeLLM ran out of scripted responses (call {len(self.prompts)})"

        nxt = self._responses.pop(0)
        self.usage.add(input_tokens=len(prompt) // 4)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


__all__ = ["FakeFetcher", "FakeLLM", "TextFetcher"]
