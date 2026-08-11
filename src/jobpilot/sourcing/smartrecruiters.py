"""SmartRecruiters public postings API.

The odd one out. Greenhouse, Lever and Ashby all hand back the job description inline, so
one call per board is enough. SmartRecruiters splits it: the listing carries title, company
and location, while the description and the apply URL live behind a per-posting detail call.

So this source is N+1 by design, and `max_details` is part of the contract rather than an
implementation detail — a board with three hundred openings would otherwise be three hundred
requests. Postings past the cap are still returned, with their title and location; they
simply carry no description for the classifier to read.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from jobpilot.logging_setup import get_logger
from jobpilot.sourcing.greenhouse import parse_iso
from jobpilot.sourcing.http import HttpError, get_json
from jobpilot.sourcing.models import Posting
from jobpilot.sourcing.text import html_to_text

log = get_logger(__name__)

LISTING_URL = "https://api.smartrecruiters.com/v1/companies/{board}/postings?limit=100"
DETAIL_URL = "https://api.smartrecruiters.com/v1/companies/{board}/postings/{posting}"
POSTING_URL = "https://jobs.smartrecruiters.com/{board}/{posting}"

#: How many descriptions to fetch per board. Enough for a real security-role search,
#: bounded so one large employer cannot dominate a run.
DEFAULT_MAX_DETAILS = 25
DETAIL_CONCURRENCY = 5


class SmartRecruitersSource:
    name = "smartrecruiters"

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        max_details: int = DEFAULT_MAX_DETAILS,
    ) -> None:
        self.client = client
        self.max_details = max_details

    async def fetch(self, board: str) -> list[Posting]:
        payload = await get_json(LISTING_URL.format(board=board), client=self.client)
        content = payload.get("content") if isinstance(payload, dict) else None
        if not isinstance(content, list):
            raise HttpError(f"smartrecruiters/{board}: expected a 'content' list")

        found = [self._posting(board, job) for job in content if isinstance(job, dict)]
        postings = [p for p in found if p is not None]

        await self._add_descriptions(board, postings)
        return postings

    def _posting(self, board: str, job: dict[str, Any]) -> Posting | None:
        title = str(job.get("name") or "").strip()
        posting_id = str(job.get("id") or "").strip()
        if not title or not posting_id:
            return None

        company = job.get("company")
        location = job.get("location")
        location = location if isinstance(location, dict) else {}

        return Posting(
            source=self.name,
            board=board,
            company=str((company or {}).get("name") or board)
            if isinstance(company, dict)
            else board,
            title=title,
            url=POSTING_URL.format(board=board, posting=posting_id),
            location=str(location.get("fullLocation") or location.get("city") or ""),
            remote=bool(location.get("remote")),
            external_id=posting_id,
            posted_at=parse_iso(job.get("releasedDate")),
        )

    async def _add_descriptions(self, board: str, postings: list[Posting]) -> None:
        """Fill in description and apply URL for the first `max_details` postings."""
        semaphore = asyncio.Semaphore(DETAIL_CONCURRENCY)

        async def load(index: int, posting: Posting) -> None:
            async with semaphore:
                try:
                    detail = await get_json(
                        DETAIL_URL.format(board=board, posting=posting.external_id),
                        client=self.client,
                    )
                except Exception as exc:
                    # One missing description is not worth losing the posting over.
                    log.debug("smartrecruiters: no detail for %s — %s", posting.external_id, exc)
                    return

                if not isinstance(detail, dict):
                    return

                postings[index] = posting.model_copy(
                    update={
                        "description": _sections_to_text(detail.get("jobAd")),
                        "url": str(
                            detail.get("applyUrl") or detail.get("postingUrl") or posting.url
                        ),
                    }
                )

        await asyncio.gather(
            *(load(i, p) for i, p in enumerate(postings[: self.max_details])),
            return_exceptions=True,
        )


def _sections_to_text(job_ad: Any) -> str:
    """Flatten jobAd.sections — description, qualifications and the rest — into text."""
    if not isinstance(job_ad, dict):
        return ""
    sections = job_ad.get("sections")
    if not isinstance(sections, dict):
        return ""

    parts: list[str] = []
    for section in sections.values():
        if isinstance(section, dict):
            parts.append(html_to_text(section.get("text")))
    return "\n".join(part for part in parts if part.strip())
