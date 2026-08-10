"""The two boundaries the research layer talks through.

Everything above these protocols is pure orchestration, which is why the whole research
suite runs with no network and no API key.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


class LLMError(RuntimeError):
    """Any failure that should make the agent fall back rather than crash the run."""


class LLMUnavailable(LLMError):
    """No API key, driver not installed, or the endpoint could not be reached."""


class RateLimited(LLMError):
    """Free-tier quota reached. Retrying later may work; retrying now will not."""


class LLMBadOutput(LLMError):
    """The model replied with something that is not the JSON we asked for."""


@dataclass(slots=True)
class Usage:
    """What a run cost. On the free tier the interesting number is `calls`."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, input_tokens: int = 0, output_tokens: int = 0) -> None:
        self.calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens


class LLMPort(Protocol):
    """Ask a model for JSON matching a schema. Implementations must not retry forever."""

    name: str
    usage: Usage

    async def structured(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]: ...


class FetchPort(Protocol):
    """Turn a URL into readable page text. Playwright in production, a dict in tests."""

    async def fetch(self, url: str) -> str: ...
