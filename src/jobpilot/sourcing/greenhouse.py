"""Greenhouse public job board API.

`?content=true` returns the whole job description inline — 6,937 characters for a real
Stripe posting — so one HTTP call yields everything the classifier and the research agent
need, and the browser is never opened.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from jobpilot.sourcing.http import HttpError, get_json
from jobpilot.sourcing.models import Posting
from jobpilot.sourcing.text import html_to_text

URL = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"


def parse_iso(value: Any) -> datetime | None:
    """Tolerant ISO-8601 parse. A malformed timestamp loses a date, not a posting."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


class GreenhouseSource:
    name = "greenhouse"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def fetch(self, board: str) -> list[Posting]:
        payload = await get_json(URL.format(board=board), client=self.client)
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            raise HttpError(f"greenhouse/{board}: expected a 'jobs' list")

        found = (self._posting(board, job) for job in jobs if isinstance(job, dict))
        return [posting for posting in found if posting is not None]

    def _posting(self, board: str, job: dict[str, Any]) -> Posting | None:
        title = str(job.get("title") or "").strip()
        url = str(job.get("absolute_url") or "").strip()
        if not title or not url:
            return None

        location = job.get("location")
        return Posting(
            source=self.name,
            board=board,
            company=str(job.get("company_name") or board),
            title=title,
            url=url,
            location=str((location or {}).get("name") or "") if isinstance(location, dict) else "",
            description=html_to_text(job.get("content")),
            external_id=str(job.get("id") or ""),
            posted_at=parse_iso(job.get("updated_at")),
        )
