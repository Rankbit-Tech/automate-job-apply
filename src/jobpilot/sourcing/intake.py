"""Turn one pasted job URL into one worklist row.

This is how LinkedIn, Indeed and Naukri reach JobPilot: **you** browse them, as a human,
and hand over the link. JobPilot never signs in to a job board and never automates one.
LinkedIn's User Agreement section 8.2 names headless browsers specifically, and the account
at risk would be the user's own — the thing they need most while job hunting.

The honest route gives up less than it looks like. Most board "Apply" buttons redirect to
the employer's own Greenhouse, Lever or Workday, all of which JobPilot already fills, so a
pasted link usually lands in the full pipeline anyway.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from jobpilot.models import CompanyInput


class IntakeError(ValueError):
    """The text pasted is not a job URL."""


#: host pattern -> which path segment holds the employer slug (0-based).
_ATS_PATH_SLUG: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"(^|\.)greenhouse\.io$"), 0),
    (re.compile(r"^jobs\.lever\.co$"), 0),
    (re.compile(r"^jobs\.ashbyhq\.com$"), 0),
    (re.compile(r"^apply\.workable\.com$"), 0),
)

#: host pattern -> the employer slug is the leading subdomain.
_ATS_SUBDOMAIN: tuple[re.Pattern[str], ...] = (re.compile(r"^(?P<slug>[^.]+)\.recruitee\.com$"),)


def _titleise(slug: str) -> str:
    return slug.replace("-", " ").replace("_", " ").strip().title()


def normalise_url(url: str) -> str:
    """Add a scheme if it is missing; reject anything that is not http(s)."""
    text = (url or "").strip()
    if not text:
        raise IntakeError("no URL given")

    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text):
        text = f"https://{text}"

    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or "." not in parsed.netloc:
        raise IntakeError(f"{url!r} is not a web address")
    return text


def company_from_url(url: str) -> str:
    """Best-effort employer name: exact for known ATSes, a domain label otherwise."""
    parsed = urlparse(normalise_url(url))
    host = parsed.netloc.casefold().removeprefix("www.").split(":")[0]
    segments = [segment for segment in parsed.path.split("/") if segment]

    for pattern, index in _ATS_PATH_SLUG:
        if pattern.search(host) and len(segments) > index:
            return _titleise(segments[index])

    for pattern in _ATS_SUBDOMAIN:
        match = pattern.match(host)
        if match:
            return _titleise(match.group("slug"))

    return _titleise(host.split(".")[0])


def row_from_url(
    url: str,
    *,
    company: str | None = None,
    location: str | None = None,
) -> CompanyInput:
    """A repository row for a link you found yourself."""
    normalised = normalise_url(url)
    return CompanyInput(
        row_index=0,
        company=(company or "").strip() or company_from_url(normalised),
        location=location,
        careers_url=normalised,
        notes="pasted by hand",
    )
