"""Record trimmed real ATS responses so the test suite never needs a network.

Run this when an ATS changes its payload shape. It is the only thing in this repository
that talks to the open internet outside a pipeline run.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ats"
UA = {"User-Agent": "jobpilot-fixture-capture/1.0"}

TARGETS = [
    (
        "greenhouse_stripe.json",
        "https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true",
    ),
    ("lever_demo.json", "https://api.lever.co/v0/postings/leverdemo?mode=json"),
    ("ashby.json", "https://api.ashbyhq.com/posting-api/job-board/ashby"),
]


def trim(payload: object, limit: int = 5) -> object:
    """Keep the shape, drop the volume — fixtures are read by humans."""
    if isinstance(payload, dict) and isinstance(payload.get("jobs"), list):
        return {**payload, "jobs": payload["jobs"][:limit]}
    if isinstance(payload, list):
        return payload[:limit]
    return payload


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, url in TARGETS:
        request = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
        path = OUT / name
        path.write_text(json.dumps(trim(payload), indent=2), encoding="utf-8")
        print(f"wrote {path.name} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
