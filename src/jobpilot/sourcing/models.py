"""One vacancy, normalised, whatever ATS it came from."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator


class Posting(BaseModel):
    """A live opening.

    `description` holds the full job text when the source returns it inline — Greenhouse,
    Lever and Ashby all do. That is what lets the classifier and the research agent judge a
    posting without a browser ever being opened.
    """

    model_config = ConfigDict(extra="ignore")

    source: str  # "greenhouse"
    board: str  # the board token it came from
    company: str
    title: str
    url: str  # where a human applies

    location: str = ""
    description: str = ""
    remote: bool = False
    external_id: str = ""
    posted_at: datetime | None = None

    @field_validator("company", "title", "location", "url", mode="before")
    @classmethod
    def _strip(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @property
    def dedupe_key(self) -> tuple[str, str]:
        """Same company, same role — regardless of spacing or case."""
        return (self.company.casefold(), " ".join(self.title.casefold().split()))
