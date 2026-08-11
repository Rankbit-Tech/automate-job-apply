"""Addresses where the application can only be completed by hand.

Measured against in.indeed.com on 2026-08-10: the search page answers 200, but both
`/viewjob` and `/applystart` answer 403 behind a Cloudflare Turnstile challenge — for a
headed browser on a persistent profile as much as a headless one. Naukri answers 403 from
Akamai before a page even renders, and LinkedIn's terms bar automated access to the service
outright.

So the filler cannot finish these, and pretending otherwise is expensive: three navigations,
two retries and a couple of minutes per row, ending in "navigation failed" — which reads
like a bug rather than what it is. Recognising them up front turns a slow lie into an
instant, accurate instruction.

Note what is deliberately NOT here: employer ATS pages. Greenhouse, Lever, Ashby, Workable,
Recruitee and company careers sites are exactly what the pipeline exists to fill, and they
are reached by following a posting's apply link — the one route no platform's terms reach.
"""

from __future__ import annotations

import re

#: host pattern -> (platform name, what the user should do about it)
_GATED: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"(^|\.)indeed\.com$"),
        "Indeed",
        "Indeed guards its apply pages with a Cloudflare challenge, so JobPilot cannot fill "
        "this one. Open it yourself and apply — it takes a minute and your account stays "
        "uninteresting to their automation checks.",
    ),
    (
        re.compile(r"(^|\.)linkedin\.com$"),
        "LinkedIn",
        "LinkedIn's terms prohibit automated access to the service, so JobPilot will not "
        "touch this one. Open it and apply yourself.",
    ),
    (
        re.compile(r"(^|\.)naukri\.com$"),
        "Naukri",
        "Naukri blocks automated browsers outright and publishes no application API. "
        "Open it and apply yourself.",
    ),
)

#: On Indeed only the apply routes are gated; the search pages are readable.
_INDEED_APPLY_PATH = re.compile(r"^/(viewjob|applystart|job)\b")


def _host_and_path(url: str) -> tuple[str, str]:
    from urllib.parse import urlparse

    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        return "", ""
    return parsed.netloc.casefold().removeprefix("www.").split(":")[0], parsed.path or "/"


def human_only_reason(url: str) -> str | None:
    """Why this address needs a human, or None when the pipeline can handle it."""
    host, path = _host_and_path(url)
    if not host:
        return None

    for pattern, platform, reason in _GATED:
        if not pattern.search(host):
            continue
        # An Indeed search URL is not an apply URL — do not flag the whole domain.
        if platform == "Indeed" and not _INDEED_APPLY_PATH.match(path):
            return None
        return reason
    return None


def is_human_only(url: str) -> bool:
    return human_only_reason(url) is not None
