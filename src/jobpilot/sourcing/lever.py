"""Lever public postings API.

Returns a bare JSON list, and splits one job description across three fields —
`descriptionPlain`, the `lists[]` bullet sections, and `additionalPlain`. Reading only the
first gives you the intro paragraph and none of the requirements, which is exactly the part
the classifier needs to see.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from jobpilot.sourcing.http import HttpError, get_json
from jobpilot.sourcing.models import Posting
from jobpilot.sourcing.text import html_to_text

URL = "https://api.lever.co/v0/postings/{board}?mode=json"


def _epoch_ms(value: Any) -> datetime | None:
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(value / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _full_description(job: dict[str, Any]) -> str:
    parts: list[str] = [str(job.get("descriptionPlain") or "")]
    for section in job.get("lists") or []:
        if not isinstance(section, dict):
            continue
        parts.append(str(section.get("text") or ""))
        parts.append(html_to_text(section.get("content")))
    parts.append(str(job.get("additionalPlain") or ""))
    return "\n".join(part.strip() for part in parts if part and part.strip())


class LeverSource:
    name = "lever"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def fetch(self, board: str) -> list[Posting]:
        payload = await get_json(URL.format(board=board), client=self.client)
        if not isinstance(payload, list):
            raise HttpError(f"lever/{board}: expected a list of postings")

        found = (self._posting(board, job) for job in payload if isinstance(job, dict))
        return [posting for posting in found if posting is not None]

    def _posting(self, board: str, job: dict[str, Any]) -> Posting | None:
        title = str(job.get("text") or "").strip()
        url = str(job.get("hostedUrl") or job.get("applyUrl") or "").strip()
        if not title or not url:
            return None

        categories = job.get("categories")
        categories = categories if isinstance(categories, dict) else {}

        return Posting(
            source=self.name,
            board=board,
            # Lever's API carries no display name, only the board slug.
            company=board.replace("-", " ").title(),
            title=title,
            url=url,
            location=str(categories.get("location") or ""),
            description=_full_description(job),
            remote=str(job.get("workplaceType") or "").casefold() == "remote",
            external_id=str(job.get("id") or ""),
            posted_at=_epoch_ms(job.get("createdAt")),
        )
