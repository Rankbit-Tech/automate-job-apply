"""Gemini driver, sized for the free tier.

Two things here are worth more than the API call itself:

* `extract_json` — models wrap JSON in prose and code fences no matter how firmly you ask
  them not to. Recovering the object is cheaper than a retry.
* `classify_error` — the agent's fallback behaviour depends on *why* a call failed. Quota
  exhaustion is worth a backed-off retry; a bad API key never is.

Both are pure, so both are tested without a network.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from jobpilot.research.ports import LLMBadOutput, LLMError, LLMUnavailable, RateLimited, Usage

log = logging.getLogger(__name__)

#: Free-tier friendly. Override in config/settings.yaml as Google's line-up moves on.
DEFAULT_MODEL = "gemini-2.5-flash"

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

_QUOTA_MARKERS = ("429", "resource_exhausted", "quota", "rate limit", "too many requests")
_UNAVAILABLE_MARKERS = (
    "api key",
    "api_key",
    "unauthenticated",
    "permission_denied",
    "401",
    "403",
    "connection",
    "getaddrinfo",
    "name resolution",
    "unavailable",
)


def extract_json(raw: str) -> dict[str, Any]:
    """Pull the JSON object out of a model reply, fences and chatter included."""
    text = (raw or "").strip()
    if not text:
        raise LLMBadOutput("model returned an empty reply")

    fenced = _FENCE_RE.search(text)
    if fenced:
        text = fenced.group(1).strip()

    for candidate in (text, _braced(text)):
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
        raise LLMBadOutput(f"expected a JSON object, got {type(parsed).__name__}")

    raise LLMBadOutput(f"no JSON object in model reply: {text[:120]!r}")


def _braced(text: str) -> str:
    """The widest {...} span, for replies with prose either side of the object."""
    start = text.find("{")
    end = text.rfind("}")
    return text[start : end + 1] if 0 <= start < end else ""


def classify_error(exc: Exception) -> LLMError:
    """Map a driver failure onto the three cases the agent knows how to handle."""
    message = str(exc).casefold()
    if any(m in message for m in _QUOTA_MARKERS):
        return RateLimited(str(exc))
    if any(m in message for m in _UNAVAILABLE_MARKERS):
        return LLMUnavailable(str(exc))
    return LLMError(str(exc))


class GeminiLLM:
    """Structured JSON from Gemini, with backoff on quota and no retries on auth failures.

    The schema is described in the prompt rather than pinned through the SDK's
    `response_schema`: the shapes accepted there vary between SDK releases, and a schema
    the SDK rejects fails the call outright, whereas a reply that drifts from the shape is
    recovered by `extract_json` and the tolerant parsers in `verdict.py`.
    """

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str = DEFAULT_MODEL,
        max_retries: int = 2,
        backoff_seconds: float = 2.0,
    ) -> None:
        key = (api_key or "").strip()
        if not key:
            raise LLMUnavailable(
                "no Gemini API key — set GEMINI_API_KEY to enable research, "
                "or leave it unset to run on keyword matching alone"
            )

        try:
            from google import genai
        except ImportError as exc:  # optional dependency
            raise LLMUnavailable(
                "google-genai is not installed — pip install 'jobpilot[research]'"
            ) from exc

        self.name = model
        self.model = model
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.usage = Usage()
        self._client = genai.Client(api_key=key)

    async def structured(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        from google.genai import types

        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.0,
        )

        last: LLMError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = await self._client.aio.models.generate_content(
                    model=self.model, contents=prompt, config=config
                )
            except Exception as exc:
                mapped = classify_error(exc)
                if isinstance(mapped, RateLimited) and attempt < self.max_retries:
                    delay = self.backoff_seconds * (2**attempt)
                    log.warning("gemini: rate limited, retrying in %.0fs", delay)
                    last = mapped
                    await asyncio.sleep(delay)
                    continue
                raise mapped from exc

            self._record(response)
            return extract_json(getattr(response, "text", "") or "")

        raise last or LLMError("gemini: retries exhausted")

    def _record(self, response: object) -> None:
        meta = getattr(response, "usage_metadata", None)
        self.usage.add(
            input_tokens=int(getattr(meta, "prompt_token_count", 0) or 0),
            output_tokens=int(getattr(meta, "candidates_token_count", 0) or 0),
        )
