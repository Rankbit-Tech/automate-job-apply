"""The one place JobPilot reads JSON from somebody else's API.

Failure classification is the point. A 404 means the board token is wrong and no amount of
retrying will conjure it; a 503 means their side blinked and one more try is polite and
usually enough. Getting that backwards either hammers a dead endpoint or gives up on a
live one.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

DEFAULT_TIMEOUT = 15.0
DEFAULT_RETRIES = 2
USER_AGENT = "jobpilot/1.0 (job search assistant; contact via the repository)"


class HttpError(RuntimeError):
    """The request failed in a way the caller should treat as 'this board gave nothing'."""


class NotFound(HttpError):
    """The board does not exist. Retrying will not help."""


async def get_json(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    timeout_per_request: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    backoff: float = 1.0,
) -> Any:
    """GET `url` and return parsed JSON, retrying only what is worth retrying.

    `timeout_per_request` bounds each attempt, not the call: with retries and backoff the
    total wall time can reach roughly `timeout_per_request * (retries + 1)` plus the sleeps.
    The name says so rather than leaving a caller to find out. It applies only when this
    function owns the client — a client passed in brings its own timeout.
    """
    owned = client is None
    active = client or httpx.AsyncClient(timeout=timeout_per_request, follow_redirects=True)

    try:
        last: Exception | None = None
        for attempt in range(retries + 1):
            try:
                response = await active.get(url, headers={"User-Agent": USER_AGENT})
            except httpx.HTTPError as exc:
                last = HttpError(f"{url}: {exc}")
                if attempt < retries:
                    await asyncio.sleep(backoff * (2**attempt))
                    continue
                raise last from exc

            if response.status_code == 404:
                raise NotFound(f"{url}: 404 — no such board")
            if response.status_code >= 500:
                last = HttpError(f"{url}: {response.status_code}")
                if attempt < retries:
                    await asyncio.sleep(backoff * (2**attempt))
                    continue
                raise last
            if response.status_code >= 400:
                raise HttpError(f"{url}: {response.status_code}")

            try:
                return response.json()
            except ValueError as exc:
                raise HttpError(f"{url}: response was not JSON") from exc

        raise last or HttpError(url)
    finally:
        if owned:
            await active.aclose()
