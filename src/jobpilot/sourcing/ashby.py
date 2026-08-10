"""Ashby public job board API. Returns `descriptionPlain` inline — 16k characters is normal."""

from __future__ import annotations

from typing import Any

import httpx

from jobpilot.sourcing.greenhouse import parse_iso
from jobpilot.sourcing.http import HttpError, get_json
from jobpilot.sourcing.models import Posting

URL = "https://api.ashbyhq.com/posting-api/job-board/{board}"


class AshbySource:
    name = "ashby"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def fetch(self, board: str) -> list[Posting]:
        payload = await get_json(URL.format(board=board), client=self.client)
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            raise HttpError(f"ashby/{board}: expected a 'jobs' list")

        found = (self._posting(board, job) for job in jobs if isinstance(job, dict))
        return [posting for posting in found if posting is not None]

    def _posting(self, board: str, job: dict[str, Any]) -> Posting | None:
        if job.get("isListed") is False:  # unlisted postings are not open to applicants
            return None

        title = str(job.get("title") or "").strip()
        url = str(job.get("jobUrl") or job.get("applyUrl") or "").strip()
        if not title or not url:
            return None

        return Posting(
            source=self.name,
            board=board,
            company=board.replace("-", " ").title(),
            title=title,
            url=url,
            location=str(job.get("location") or ""),
            description=str(job.get("descriptionPlain") or ""),
            remote=bool(job.get("isRemote")),
            external_id=str(job.get("id") or ""),
            posted_at=parse_iso(job.get("publishedAt")),
        )
