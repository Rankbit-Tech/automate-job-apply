# JobPilot Sourcing Layer — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let JobPilot find the openings itself — discover live vacancies for a role via public ATS APIs, and accept any job URL you paste from LinkedIn/Naukri/Indeed — so the user never hand-builds a workbook again.

**Architecture:** A new `sourcing/` package behind two ports. `SourcePort` turns a board token into normalised `Posting` objects; `discover()` fans out across boards, scores each posting with the *existing* `RoleClassifier`, filters by location, dedupes, and returns a report that states plainly what it dropped. Output is written as the same `companies.xlsx` `jobpilot import` already reads, so nothing downstream changes. A separate `intake.py` turns a single pasted URL into the same row, which is the legitimate, ban-free answer to "connect LinkedIn/Naukri".

**Tech Stack:** Python 3.11, httpx (async), pydantic v2, openpyxl, typer, pytest + `httpx.MockTransport` (no network in tests).

---

## What the research established

Everything below was verified by calling the live APIs on 2026-08-10, not read from a blog.

| Source | Endpoint | Auth | Verified result |
|---|---|---|---|
| Greenhouse | `boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true` | none | 553 jobs for `stripe`; `content` = **6,937 chars of JD inline** |
| Lever | `api.lever.co/v0/postings/{board}?mode=json` | none | 388 postings for `leverdemo`; bare JSON list |
| Ashby | `api.ashbyhq.com/posting-api/job-board/{board}` | none | 56 jobs; `descriptionPlain` = **16,252 chars inline** |
| SmartRecruiters | `api.smartrecruiters.com/v1/companies/{co}/postings` | none | works; paginated `content[]` |
| Recruitee / Workable | guessed patterns | — | **404 — endpoints unconfirmed, out of scope** |
| Zoho Recruit | — | OAuth | **No public cross-tenant endpoint.** Scoped to your own org only |

### Three findings that shaped this design

**1. The APIs return the full job description inline.** This is the big one. Discovery does not just find company names — it hands us the JD text. That means classify *and* the cited-evidence research agent both run **with no browser at all**, straight into the `TextFetcher` path already wired into `pipeline/runner.py`. The browser is only needed for the fill step.

**2. Location strings are inconsistent and substring matching is a trap.** Stripe's 553 postings use `(Bengaluru, India)`, `India, Bangalore `, and `Bengaluru, India` for the same place. And a naive `"india" in location` matches **Indianapolis**. Location matching must be whole-word token matching (Task 4).

**3. Only 4 of Stripe's 553 postings are in India.** These ATSes skew to US/EU tech companies, and Zoho Recruit — the Indian ATS — has no public API. This does not sink the feature, but it means **the discovery report must state its own coverage honestly** (Task 8), so the user learns within one run whether this source pool matches their market instead of concluding the tool is broken.

## Scope

**In:** Greenhouse, Lever, Ashby sources; role + location filtering; dedupe; ranked workbook export; `jobpilot discover`; `jobpilot add <url>`; `POST /api/applications/from-url`; a dashboard paste box.

**Out, deliberately:**
- **Any automation of a logged-in LinkedIn/Indeed/Naukri session.** LinkedIn's User Agreement §8.2 names headless browsers explicitly; accounts get Easy Apply restricted and then suspended. The user is a job seeker — losing that account mid-hunt costs far more than the tool saves. The paste-a-URL flow gets most of the value with none of the risk, and frequently lands on a supported ATS anyway because most board "Apply" buttons redirect to the company's own Greenhouse/Lever.
- SmartRecruiters, Recruitee, Workable. The `SourcePort` protocol makes each a ~40-line addition later.
- Automatic board-token discovery. Tokens come from a hand-curated `config/boards.yaml` in v1.

**Prerequisite recommendation:** ship **D1 (the research dossier panel)** before this. Cited evidence is already stored in the database and nothing renders it. This plan adds breadth; D1 makes existing depth visible, and a reviewer sees depth first.

---

## File structure

**Create**

| File | Responsibility |
|---|---|
| `src/jobpilot/sourcing/__init__.py` | Public exports |
| `src/jobpilot/sourcing/models.py` | `Posting` — one normalised vacancy from any source |
| `src/jobpilot/sourcing/ports.py` | `SourcePort` protocol |
| `src/jobpilot/sourcing/http.py` | `get_json` — timeout, retry, error classification |
| `src/jobpilot/sourcing/text.py` | `html_to_text` — Greenhouse ships entity-encoded HTML |
| `src/jobpilot/sourcing/locations.py` | `location_matches` — whole-word, Indianapolis-safe |
| `src/jobpilot/sourcing/greenhouse.py` | `GreenhouseSource` |
| `src/jobpilot/sourcing/lever.py` | `LeverSource` |
| `src/jobpilot/sourcing/ashby.py` | `AshbySource` |
| `src/jobpilot/sourcing/registry.py` | source name → instance |
| `src/jobpilot/sourcing/boards.py` | load + validate `config/boards.yaml` |
| `src/jobpilot/sourcing/discover.py` | fan-out, score, filter, dedupe, rank, report |
| `src/jobpilot/sourcing/export.py` | `ScoredPosting[]` → workbook / `CompanyInput[]` |
| `src/jobpilot/sourcing/intake.py` | one URL → one `CompanyInput` |
| `config/boards.example.yaml` | Starter board tokens |

**Modify**

| File | Change |
|---|---|
| `pyproject.toml` | Move `httpx` from `dev` to runtime dependencies |
| `src/jobpilot/cli.py` | Add `discover` and `add` commands |
| `src/jobpilot/api/app.py` | Add `POST /api/applications/from-url` |
| `src/jobpilot/api/static/index.html` | Paste-URL control in the toolbar |
| `src/jobpilot/api/static/app.js` | Handler for it |

---

## Task 0: Make commits possible

The project is **not yet a git repository**. Every commit step below fails without this.

- [ ] **Step 1: Check**

```bash
cd "c:/Users/desai/Desktop/Automate job apply"
git rev-parse --is-inside-work-tree
```
Expected: `fatal: not a git repository`. If it prints `true`, skip to Task 1.

- [ ] **Step 2: Initialise and make the baseline commit**

```bash
git init
git add .
git commit -m "chore: initial commit of JobPilot"
```

- [ ] **Step 3: Branch for this work**

```bash
git checkout -b feat/sourcing-layer
```

---

# Phase A — Discovery

## Task 1: httpx as a runtime dependency

**Files:** Modify `pyproject.toml`

- [ ] **Step 1: Move the dependency**

In `[project] dependencies`, add after `"python-multipart>=0.0.9",`:

```toml
    "httpx>=0.27",
```

Leave the `dev` extra alone — a duplicate entry is harmless and keeps `pip install -e ".[dev]"` self-describing.

- [ ] **Step 2: Verify it imports**

Run: `.venv/Scripts/python.exe -c "import httpx; print(httpx.__version__)"`
Expected: a version number, no traceback.

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml
git commit -m "build: promote httpx to a runtime dependency"
```

---

## Task 2: Capture real API fixtures

Recorded fixtures mean the suite runs offline, fast, and against payloads that really exist.

**Files:** Create `tests/fixtures/ats/greenhouse_stripe.json`, `tests/fixtures/ats/lever_demo.json`, `tests/fixtures/ats/ashby.json`

- [ ] **Step 1: Write the capture script**

Create `scripts/capture_ats_fixtures.py`:

```python
"""Record trimmed real ATS responses so the test suite never needs a network."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ats"
UA = {"User-Agent": "jobpilot-fixture-capture/1.0"}

TARGETS = [
    ("greenhouse_stripe.json",
     "https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true"),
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
        print(f"wrote {path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run it**

Run: `.venv/Scripts/python.exe scripts/capture_ats_fixtures.py`
Expected: three `wrote ...` lines. This is the **only** step in the plan that needs a network.

- [ ] **Step 3: Sanity-check one fixture**

Run: `.venv/Scripts/python.exe -c "import json,pathlib; d=json.loads(pathlib.Path('tests/fixtures/ats/greenhouse_stripe.json').read_text(encoding='utf-8')); print(len(d['jobs']), 'content' in d['jobs'][0])"`
Expected: `5 True`

- [ ] **Step 4: Commit**

```bash
git add scripts/capture_ats_fixtures.py tests/fixtures/ats/
git commit -m "test: record real Greenhouse, Lever and Ashby responses as fixtures"
```

---

## Task 3: HTTP client

**Files:** Create `src/jobpilot/sourcing/__init__.py`, `src/jobpilot/sourcing/http.py`; Test `tests/test_sourcing_http.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_http.py`:

```python
"""Talking to somebody else's API, including when it misbehaves."""

from __future__ import annotations

import httpx
import pytest

from jobpilot.sourcing.http import HttpError, NotFound, get_json


def client_returning(*responses: httpx.Response) -> tuple[httpx.AsyncClient, list[str]]:
    """A client that replays `responses` in order and records the URLs it was given."""
    seen: list[str] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return queue.pop(0) if queue else httpx.Response(200, json={})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


async def test_a_json_body_comes_back_parsed() -> None:
    client, _ = client_returning(httpx.Response(200, json={"jobs": [{"id": 1}]}))

    assert await get_json("https://x.test/jobs", client=client) == {"jobs": [{"id": 1}]}


async def test_a_server_error_is_retried_then_succeeds() -> None:
    client, seen = client_returning(
        httpx.Response(503),
        httpx.Response(200, json={"ok": True}),
    )

    result = await get_json("https://x.test/jobs", client=client, backoff=0.0)

    assert result == {"ok": True}
    assert len(seen) == 2


async def test_a_404_is_not_retried_because_the_board_does_not_exist() -> None:
    client, seen = client_returning(httpx.Response(404), httpx.Response(200, json={}))

    with pytest.raises(NotFound):
        await get_json("https://x.test/nope", client=client, backoff=0.0)

    assert len(seen) == 1


async def test_persistent_server_errors_give_up_and_raise() -> None:
    client, seen = client_returning(
        httpx.Response(500), httpx.Response(500), httpx.Response(500)
    )

    with pytest.raises(HttpError):
        await get_json("https://x.test/jobs", client=client, retries=2, backoff=0.0)

    assert len(seen) == 3


async def test_a_non_json_body_is_an_http_error_not_a_crash() -> None:
    client, _ = client_returning(httpx.Response(200, text="<html>maintenance</html>"))

    with pytest.raises(HttpError, match="not JSON"):
        await get_json("https://x.test/jobs", client=client, backoff=0.0)


async def test_a_user_agent_is_always_sent() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(request.headers)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await get_json("https://x.test/jobs", client=client)

    assert "jobpilot" in captured["user-agent"].casefold()
```

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_http.py -q`
Expected: `ModuleNotFoundError: No module named 'jobpilot.sourcing'`

- [ ] **Step 3: Implement**

Create `src/jobpilot/sourcing/__init__.py`:

```python
"""Finding the openings, instead of being handed a list of them."""
```

Create `src/jobpilot/sourcing/http.py`:

```python
"""The one place JobPilot reads JSON from somebody else's API.

Failure classification is the point. A 404 means the board token is wrong and no amount of
retrying will conjure it; a 503 means their side blinked and one more try is polite and
usually enough. Getting that wrong either hammers a dead endpoint or gives up on a live one.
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
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    backoff: float = 1.0,
) -> Any:
    """GET `url` and return parsed JSON, retrying only what is worth retrying."""
    owned = client is None
    active = client or httpx.AsyncClient(timeout=timeout, follow_redirects=True)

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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_http.py -q`
Expected: `6 passed`

- [ ] **Step 5: Commit**

```bash
git add src/jobpilot/sourcing/ tests/test_sourcing_http.py
git commit -m "feat(sourcing): JSON client with retry-worthy error classification"
```

---

## Task 4: Location matching

**Files:** Create `src/jobpilot/sourcing/locations.py`; Test `tests/test_sourcing_locations.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_locations.py`:

```python
"""Matching messy location strings without matching Indianapolis to India."""

from __future__ import annotations

import pytest

from jobpilot.sourcing.locations import location_matches


@pytest.mark.parametrize(
    "location",
    [
        "(Bengaluru, India)",
        "India, Bangalore ",
        "Bengaluru, India",
        "Remote - India",
        "INDIA",
    ],
)
def test_the_same_place_written_five_ways_all_match(location: str) -> None:
    """All five spellings are real — they came from one Greenhouse board."""
    assert location_matches(location, "India")


@pytest.mark.parametrize("location", ["London", "Indianapolis, IN", "West Indies", ""])
def test_places_that_merely_look_similar_do_not_match(location: str) -> None:
    assert not location_matches(location, "India")


def test_an_empty_filter_matches_everything() -> None:
    assert location_matches("London", "")
    assert location_matches("", "")


def test_every_word_of_the_filter_must_be_present() -> None:
    assert location_matches("Bengaluru, India", "Bengaluru India")
    assert not location_matches("Mumbai, India", "Bengaluru India")


def test_punctuation_and_case_are_ignored() -> None:
    assert location_matches("PUNE (INDIA)", "pune")
```

Note on `"West Indies"`: its tokens are `{west, indies}`, and `indies != india`, so it is correctly rejected.

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_locations.py -q`
Expected: `ModuleNotFoundError: No module named 'jobpilot.sourcing.locations'`

- [ ] **Step 3: Implement**

Create `src/jobpilot/sourcing/locations.py`:

```python
"""Decide whether a posting is where you want to work.

Whole-word matching, not substring. One Greenhouse board wrote the same city as
"(Bengaluru, India)", "India, Bangalore " and "Bengaluru, India" — and a substring test for
"india" also matches **Indianapolis**, which would quietly fill your worklist with jobs on
the wrong continent.

Known limitation: this is exact-token matching, so "Bangalore" and "Bengaluru" are different
words. A synonyms table is the natural follow-up; it is deliberately not guessed at here.
"""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").casefold()))


def location_matches(location: str, wanted: str) -> bool:
    """True when every word of `wanted` appears as a whole word in `location`."""
    want = tokens(wanted)
    if not want:
        return True
    return want <= tokens(location)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_locations.py -q`
Expected: `12 passed`

- [ ] **Step 5: Commit**

```bash
git add src/jobpilot/sourcing/locations.py tests/test_sourcing_locations.py
git commit -m "feat(sourcing): whole-word location matching"
```

---

## Task 5: HTML to text

Greenhouse ships the JD as **entity-encoded HTML** (`&lt;p&gt;`). The research harvester splits evidence on newlines, so block elements must become newlines or the whole JD collapses into one snippet.

**Files:** Create `src/jobpilot/sourcing/text.py`; Test `tests/test_sourcing_text.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_text.py`:

```python
"""Turning a Greenhouse JD into text the classifier and the research agent can read."""

from __future__ import annotations

from jobpilot.sourcing.text import html_to_text


def test_entity_encoded_html_is_decoded_then_stripped() -> None:
    raw = "&lt;p&gt;Monitor the SIEM&lt;/p&gt;"

    assert html_to_text(raw) == "Monitor the SIEM"


def test_block_elements_become_line_breaks() -> None:
    """The research harvester splits evidence on newlines — without these it sees one blob."""
    raw = "<p>Monitor the SIEM.</p><p>Triage alerts.</p>"

    assert html_to_text(raw) == "Monitor the SIEM.\nTriage alerts."


def test_list_items_each_get_their_own_line() -> None:
    raw = "<ul><li>Two years of SOC experience</li><li>Incident response tooling</li></ul>"

    assert html_to_text(raw).splitlines() == [
        "Two years of SOC experience",
        "Incident response tooling",
    ]


def test_line_breaks_are_honoured() -> None:
    assert html_to_text("First<br/>Second") == "First\nSecond"


def test_inline_entities_survive_into_the_text() -> None:
    assert html_to_text("<p>Research &amp;amp; development</p>") == "Research & development"


def test_runs_of_whitespace_collapse_but_lines_are_kept() -> None:
    raw = "<p>Monitor     the      SIEM</p>\n\n<p>Triage</p>"

    assert html_to_text(raw) == "Monitor the SIEM\nTriage"


def test_empty_input_is_empty_output() -> None:
    assert html_to_text("") == ""
    assert html_to_text(None) == ""  # type: ignore[arg-type]
```

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_text.py -q`
Expected: `ModuleNotFoundError: No module named 'jobpilot.sourcing.text'`

- [ ] **Step 3: Implement**

Create `src/jobpilot/sourcing/text.py`:

```python
"""HTML job descriptions to plain text.

Greenhouse double-encodes: the `content` field is HTML entities that decode *into* HTML, so
this unescapes twice. Block elements are turned into newlines rather than spaces because the
research harvester splits evidence on line breaks — flatten them and a 7,000-character job
description becomes one unciteable blob.
"""

from __future__ import annotations

import html
import re

_BLOCK_END = re.compile(
    r"</\s*(p|div|li|ul|ol|h[1-6]|tr|section|article|blockquote)\s*>|<\s*br\s*/?\s*>",
    re.IGNORECASE,
)
_TAG = re.compile(r"<[^>]+>")
_INLINE_SPACE = re.compile(r"[^\S\n]+")


def html_to_text(raw: str | None) -> str:
    """Readable text with one line per block element."""
    if not raw:
        return ""

    text = html.unescape(raw)  # entity-encoded HTML -> real HTML
    text = _BLOCK_END.sub("\n", text)
    text = _TAG.sub(" ", text)
    text = html.unescape(text)  # entities that were inside the content

    lines = (_INLINE_SPACE.sub(" ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_text.py -q`
Expected: `7 passed`

- [ ] **Step 5: Commit**

```bash
git add src/jobpilot/sourcing/text.py tests/test_sourcing_text.py
git commit -m "feat(sourcing): HTML job descriptions to citable plain text"
```

---

## Task 6: Posting model and SourcePort

**Files:** Create `src/jobpilot/sourcing/models.py`, `src/jobpilot/sourcing/ports.py`; Test `tests/test_sourcing_models.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_models.py`:

```python
"""The one shape every source normalises into."""

from __future__ import annotations

from jobpilot.sourcing.models import Posting


def posting(**overrides: object) -> Posting:
    base = {
        "source": "greenhouse",
        "board": "stripe",
        "company": "Stripe",
        "title": "SOC Analyst",
        "url": "https://boards.greenhouse.io/stripe/jobs/1",
    }
    return Posting(**{**base, **overrides})  # type: ignore[arg-type]


def test_optional_fields_default_to_empty_not_none() -> None:
    p = posting()

    assert p.location == ""
    assert p.description == ""
    assert p.posted_at is None


def test_whitespace_is_stripped_from_the_fields_that_get_displayed() -> None:
    p = posting(company="  Stripe  ", title=" SOC Analyst ", location=" Bengaluru, India ")

    assert p.company == "Stripe"
    assert p.title == "SOC Analyst"
    assert p.location == "Bengaluru, India"


def test_the_dedupe_key_ignores_case_and_spacing() -> None:
    a = posting(company="Stripe", title="SOC  Analyst")
    b = posting(company="stripe", title="soc analyst")

    assert a.dedupe_key == b.dedupe_key


def test_two_different_roles_at_one_company_are_not_duplicates() -> None:
    a = posting(title="SOC Analyst")
    b = posting(title="Security Engineer")

    assert a.dedupe_key != b.dedupe_key
```

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_models.py -q`
Expected: `ModuleNotFoundError: No module named 'jobpilot.sourcing.models'`

- [ ] **Step 3: Implement**

Create `src/jobpilot/sourcing/models.py`:

```python
"""One vacancy, normalised, whatever ATS it came from."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator


class Posting(BaseModel):
    """A live opening. `description` is the full JD when the source returns it inline."""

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
```

Create `src/jobpilot/sourcing/ports.py`:

```python
"""The boundary every ATS source implements."""

from __future__ import annotations

from typing import Protocol

from jobpilot.sourcing.models import Posting


class SourcePort(Protocol):
    """Turn one board token into that board's live postings."""

    name: str

    async def fetch(self, board: str) -> list[Posting]: ...
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_models.py -q`
Expected: `4 passed`

- [ ] **Step 5: Commit**

```bash
git add src/jobpilot/sourcing/models.py src/jobpilot/sourcing/ports.py tests/test_sourcing_models.py
git commit -m "feat(sourcing): normalised Posting model and SourcePort protocol"
```

---

## Task 7: The three sources

Each source is the same shape; they differ only in payload wrangling. Build Greenhouse first, run it, then the other two.

**Files:** Create `src/jobpilot/sourcing/greenhouse.py`, `lever.py`, `ashby.py`; Test `tests/test_sourcing_sources.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_sources.py`:

```python
"""Each ATS adapter, against the real payloads recorded in Task 2."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from jobpilot.sourcing.ashby import AshbySource
from jobpilot.sourcing.greenhouse import GreenhouseSource
from jobpilot.sourcing.http import HttpError
from jobpilot.sourcing.lever import LeverSource

FIXTURES = Path(__file__).parent / "fixtures" / "ats"


def client_for(fixture: str) -> httpx.AsyncClient:
    payload = json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_greenhouse_postings_carry_a_url_and_the_full_description() -> None:
    source = GreenhouseSource(client=client_for("greenhouse_stripe.json"))

    postings = await source.fetch("stripe")

    assert postings
    first = postings[0]
    assert first.source == "greenhouse"
    assert first.board == "stripe"
    assert first.url.startswith("http")
    assert first.title
    assert len(first.description) > 200  # the JD arrives inline, not as a link


async def test_greenhouse_html_descriptions_are_converted_to_text() -> None:
    source = GreenhouseSource(client=client_for("greenhouse_stripe.json"))

    postings = await source.fetch("stripe")

    assert "<p>" not in postings[0].description
    assert "&lt;" not in postings[0].description


async def test_lever_postings_are_parsed_from_a_bare_list() -> None:
    source = LeverSource(client=client_for("lever_demo.json"))

    postings = await source.fetch("leverdemo")

    assert postings
    assert postings[0].source == "lever"
    assert postings[0].title
    assert postings[0].url.startswith("https://jobs.lever.co/")


async def test_lever_stitches_the_description_back_together() -> None:
    """Lever splits a JD across descriptionPlain, lists[] and additionalPlain."""
    source = LeverSource(client=client_for("lever_demo.json"))

    postings = await source.fetch("leverdemo")

    assert len(postings[0].description) > len(postings[0].title)


async def test_ashby_postings_are_parsed() -> None:
    source = AshbySource(client=client_for("ashby.json"))

    postings = await source.fetch("ashby")

    assert postings
    assert postings[0].source == "ashby"
    assert postings[0].url.startswith("http")


async def test_a_payload_of_the_wrong_shape_is_an_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": "shape"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    with pytest.raises(HttpError):
        await GreenhouseSource(client=client).fetch("stripe")


async def test_entries_missing_a_title_or_url_are_dropped_not_crashed_on() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {"title": "", "absolute_url": "https://x.test/1"},
                    {"title": "SOC Analyst", "absolute_url": ""},
                    {"title": "Real Job", "absolute_url": "https://x.test/3", "content": "hi"},
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    postings = await GreenhouseSource(client=client).fetch("stripe")

    assert [p.title for p in postings] == ["Real Job"]
```

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_sources.py -q`
Expected: `ModuleNotFoundError: No module named 'jobpilot.sourcing.ashby'`

- [ ] **Step 3: Implement Greenhouse**

Create `src/jobpilot/sourcing/greenhouse.py`:

```python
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
```

- [ ] **Step 4: Implement Lever**

Create `src/jobpilot/sourcing/lever.py`:

```python
"""Lever public postings API.

Returns a bare JSON list, and splits one job description across three fields —
`descriptionPlain`, the `lists[]` bullet sections, and `additionalPlain`. Reading only the
first gives you the intro paragraph and none of the requirements, which is exactly the part
the classifier needs.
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
    if not isinstance(value, int | float):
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
        workplace = str(job.get("workplaceType") or "").casefold()

        return Posting(
            source=self.name,
            board=board,
            company=board.replace("-", " ").title(),
            title=title,
            url=url,
            location=str(categories.get("location") or ""),
            description=_full_description(job),
            remote=workplace == "remote",
            external_id=str(job.get("id") or ""),
            posted_at=_epoch_ms(job.get("createdAt")),
        )
```

- [ ] **Step 5: Implement Ashby**

Create `src/jobpilot/sourcing/ashby.py`:

```python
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
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_sources.py -q`
Expected: `7 passed`

- [ ] **Step 7: Commit**

```bash
git add src/jobpilot/sourcing/greenhouse.py src/jobpilot/sourcing/lever.py src/jobpilot/sourcing/ashby.py tests/test_sourcing_sources.py
git commit -m "feat(sourcing): Greenhouse, Lever and Ashby job board sources"
```

---

## Task 8: Board list and source registry

**Files:** Create `src/jobpilot/sourcing/registry.py`, `src/jobpilot/sourcing/boards.py`, `config/boards.example.yaml`; Test `tests/test_sourcing_boards.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_boards.py`:

```python
"""Which boards to ask, and which sources exist."""

from __future__ import annotations

from pathlib import Path

import pytest

from jobpilot.sourcing.boards import BoardsError, load_boards
from jobpilot.sourcing.registry import SOURCE_NAMES, build_sources


def write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "boards.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def test_boards_load_grouped_by_source(tmp_path: Path) -> None:
    path = write(tmp_path, "greenhouse:\n  - stripe\n  - figma\nlever:\n  - leverdemo\n")

    assert load_boards(path) == {"greenhouse": ["stripe", "figma"], "lever": ["leverdemo"]}


def test_duplicate_tokens_are_collapsed_keeping_order(tmp_path: Path) -> None:
    path = write(tmp_path, "greenhouse:\n  - stripe\n  - figma\n  - stripe\n")

    assert load_boards(path) == {"greenhouse": ["stripe", "figma"]}


def test_an_unknown_source_is_rejected_by_name(tmp_path: Path) -> None:
    path = write(tmp_path, "monster:\n  - acme\n")

    with pytest.raises(BoardsError, match="monster"):
        load_boards(path)


def test_an_empty_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(BoardsError, match="no boards"):
        load_boards(write(tmp_path, "greenhouse: []\n"))


def test_a_missing_file_says_where_it_looked(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="boards.yaml"):
        load_boards(tmp_path / "boards.yaml")


def test_the_registry_builds_every_known_source() -> None:
    sources = build_sources(SOURCE_NAMES)

    assert {s.name for s in sources} == set(SOURCE_NAMES)


def test_an_unknown_source_name_lists_the_valid_ones() -> None:
    with pytest.raises(ValueError, match="greenhouse"):
        build_sources(["monster"])


def test_the_shipped_example_file_parses() -> None:
    """A broken example would fail the very first thing a new user does."""
    example = Path(__file__).resolve().parents[1] / "config" / "boards.example.yaml"

    assert load_boards(example)
```

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_boards.py -q`
Expected: `ModuleNotFoundError: No module named 'jobpilot.sourcing.boards'`

- [ ] **Step 3: Implement the registry**

Create `src/jobpilot/sourcing/registry.py`:

```python
"""Source name to source instance."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import httpx

from jobpilot.sourcing.ashby import AshbySource
from jobpilot.sourcing.greenhouse import GreenhouseSource
from jobpilot.sourcing.lever import LeverSource
from jobpilot.sourcing.ports import SourcePort

_FACTORIES: dict[str, Callable[[httpx.AsyncClient | None], SourcePort]] = {
    "greenhouse": lambda client: GreenhouseSource(client=client),
    "lever": lambda client: LeverSource(client=client),
    "ashby": lambda client: AshbySource(client=client),
}

SOURCE_NAMES: tuple[str, ...] = tuple(_FACTORIES)


def build_sources(
    names: Sequence[str],
    client: httpx.AsyncClient | None = None,
) -> list[SourcePort]:
    """Instantiate the named sources, or say which names were valid."""
    unknown = [name for name in names if name not in _FACTORIES]
    if unknown:
        raise ValueError(
            f"unknown source(s): {', '.join(unknown)}; valid: {', '.join(SOURCE_NAMES)}"
        )
    return [_FACTORIES[name](client) for name in names]
```

- [ ] **Step 4: Implement the board loader**

Create `src/jobpilot/sourcing/boards.py`:

```python
"""Which company boards to ask, grouped by which ATS they live on.

Board tokens are the slug in a careers URL — `boards.greenhouse.io/stripe` is `stripe`.
There is no directory of these, so the list is curated by hand; that is the unglamorous
part of this feature and there is no way around it in v1.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from jobpilot.sourcing.registry import SOURCE_NAMES


class BoardsError(RuntimeError):
    """The board list is unusable."""


def load_boards(path: Path) -> dict[str, list[str]]:
    """Read and validate `boards.yaml` into {source: [token, ...]}."""
    if not path.exists():
        raise FileNotFoundError(
            f"No board list at {path}. Copy config/boards.example.yaml to config/boards.yaml."
        )

    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise BoardsError(f"{path} must be a mapping of source -> list of board tokens")

    out: dict[str, list[str]] = {}
    for source, tokens in raw.items():
        if source not in SOURCE_NAMES:
            raise BoardsError(
                f"{path}: unknown source {source!r}; valid: {', '.join(SOURCE_NAMES)}"
            )
        if not isinstance(tokens, list):
            raise BoardsError(f"{path}: {source} must be a list of board tokens")

        seen: set[str] = set()
        cleaned: list[str] = []
        for token in tokens:
            text = str(token).strip()
            if text and text not in seen:
                seen.add(text)
                cleaned.append(text)
        if cleaned:
            out[source] = cleaned

    if not out:
        raise BoardsError(f"{path} lists no boards")
    return out
```

- [ ] **Step 5: Write the example board list**

Create `config/boards.example.yaml`:

```yaml
# Board tokens — the slug in a company's careers URL.
#   https://boards.greenhouse.io/stripe        -> greenhouse: stripe
#   https://jobs.lever.co/leverdemo            -> lever: leverdemo
#   https://jobs.ashbyhq.com/ashby             -> ashby: ashby
#
# To add a company: open its careers page, look at the URL, add the slug here.
# A token that does not exist is reported as a failed board, not a crash.
#
# Copy this file to config/boards.yaml and make it yours.

greenhouse:
  - stripe
  - figma
  - gitlab
  - databricks
  - cloudflare

lever:
  - leverdemo

ashby:
  - ashby
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_boards.py -q`
Expected: `8 passed`

- [ ] **Step 7: Commit**

```bash
git add src/jobpilot/sourcing/registry.py src/jobpilot/sourcing/boards.py config/boards.example.yaml tests/test_sourcing_boards.py
git commit -m "feat(sourcing): board list loading and source registry"
```

---

## Task 9: Discovery orchestration

**Files:** Create `src/jobpilot/sourcing/discover.py`; Test `tests/test_sourcing_discover.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_discover.py`:

```python
"""Fan out, score with the existing classifier, filter, dedupe, rank — and admit what it dropped."""

from __future__ import annotations

from jobpilot.config import MatchingConfig
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import FitLevel
from jobpilot.sourcing.discover import discover
from jobpilot.sourcing.models import Posting

SOC = "Monitor the SIEM around the clock and triage alerts. Two years of experience."
DEVOPS = "Own our Kubernetes estate, the CI pipelines and the Terraform modules we ship."


def posting(title: str, *, company: str = "Acme", location: str = "Bengaluru, India",
            description: str = SOC, url: str = "https://acme.test/1") -> Posting:
    return Posting(
        source="greenhouse", board="acme", company=company, title=title,
        url=url, location=location, description=description,
    )


class StubSource:
    """A source that serves a fixed list, or explodes, so failures can be asserted on."""

    def __init__(self, name: str, postings: list[Posting] | None = None,
                 error: Exception | None = None) -> None:
        self.name = name
        self._postings = postings or []
        self._error = error

    async def fetch(self, board: str) -> list[Posting]:
        if self._error:
            raise self._error
        return list(self._postings)


def classifier() -> RoleClassifier:
    return RoleClassifier(MatchingConfig())


async def test_relevant_postings_are_kept_and_scored() -> None:
    source = StubSource("greenhouse", [posting("SOC Analyst")])

    report = await discover([source], {"greenhouse": ["acme"]}, classifier=classifier())

    assert len(report.scored) == 1
    assert report.scored[0].fit is FitLevel.HIGH
    assert report.fetched == 1


async def test_irrelevant_roles_are_dropped_and_counted() -> None:
    source = StubSource(
        "greenhouse",
        [posting("SOC Analyst"), posting("DevOps Engineer", description=DEVOPS)],
    )

    report = await discover([source], {"greenhouse": ["acme"]}, classifier=classifier())

    assert len(report.scored) == 1
    assert report.dropped_by_role == 1


async def test_the_wrong_location_is_dropped_and_counted() -> None:
    source = StubSource(
        "greenhouse",
        [posting("SOC Analyst"), posting("SOC Analyst", company="Beta", location="London")],
    )

    report = await discover(
        [source], {"greenhouse": ["acme"]}, classifier=classifier(), location="India"
    )

    assert len(report.scored) == 1
    assert report.dropped_by_location == 1


async def test_the_same_role_at_the_same_company_appears_once() -> None:
    source = StubSource(
        "greenhouse",
        [posting("SOC Analyst"), posting("soc  analyst", url="https://acme.test/2")],
    )

    report = await discover([source], {"greenhouse": ["acme"]}, classifier=classifier())

    assert len(report.scored) == 1
    assert report.duplicates == 1


async def test_a_board_that_fails_is_recorded_not_raised() -> None:
    good = StubSource("greenhouse", [posting("SOC Analyst")])
    bad = StubSource("lever", error=RuntimeError("404 — no such board"))

    report = await discover(
        [good, bad], {"greenhouse": ["acme"], "lever": ["nope"]}, classifier=classifier()
    )

    assert len(report.scored) == 1
    assert "lever/nope" in report.boards_failed
    assert "no such board" in report.boards_failed["lever/nope"]


async def test_high_fits_are_ranked_above_stretches() -> None:
    source = StubSource(
        "greenhouse",
        [
            posting("Cloud Security Engineer", company="Beta", url="https://b.test/1"),
            posting("SOC Analyst", company="Acme", url="https://a.test/1"),
        ],
    )

    report = await discover([source], {"greenhouse": ["acme"]}, classifier=classifier())

    assert report.scored[0].fit is FitLevel.HIGH


async def test_the_summary_states_the_coverage_it_achieved() -> None:
    """Only 4 of Stripe's 553 postings are in India — the user must learn that immediately."""
    source = StubSource(
        "greenhouse",
        [posting("SOC Analyst"), posting("SOC Analyst", company="Beta", location="London")],
    )

    report = await discover(
        [source], {"greenhouse": ["acme"]}, classifier=classifier(), location="India"
    )

    summary = report.summary()
    assert "2 postings" in summary
    assert "1 kept" in summary
    assert "1 on location" in summary


async def test_no_boards_means_an_empty_report_not_a_crash() -> None:
    report = await discover([], {}, classifier=classifier())

    assert report.scored == []
    assert report.fetched == 0
```

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_discover.py -q`
Expected: `ModuleNotFoundError: No module named 'jobpilot.sourcing.discover'`

- [ ] **Step 3: Implement**

Create `src/jobpilot/sourcing/discover.py`:

```python
"""Ask every board, score every posting, and report honestly what was thrown away.

The counters are not decoration. These ATSes skew heavily to US and EU companies — only 4
of Stripe's 553 live postings are in India — so a user filtering for India can easily get
two results and conclude the tool is broken. `summary()` tells them within one run that the
filter worked and the *source pool* is the limitation.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field

from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import FitLevel
from jobpilot.sourcing.locations import location_matches
from jobpilot.sourcing.models import Posting
from jobpilot.sourcing.ports import SourcePort

DEFAULT_CONCURRENCY = 6


@dataclass(frozen=True, slots=True)
class ScoredPosting:
    posting: Posting
    fit: FitLevel
    score: float
    matched_keywords: list[str]
    reason: str


@dataclass(slots=True)
class DiscoveryReport:
    scored: list[ScoredPosting] = field(default_factory=list)
    fetched: int = 0
    boards_ok: list[str] = field(default_factory=list)
    boards_failed: dict[str, str] = field(default_factory=dict)
    dropped_by_location: int = 0
    dropped_by_role: int = 0
    duplicates: int = 0

    def summary(self) -> str:
        return (
            f"{self.fetched} postings from {len(self.boards_ok)} board(s), "
            f"{len(self.boards_failed)} failed -> {len(self.scored)} kept "
            f"(dropped {self.dropped_by_location} on location, "
            f"{self.dropped_by_role} on role, {self.duplicates} duplicate)"
        )


async def discover(
    sources: Sequence[SourcePort],
    boards: dict[str, list[str]],
    *,
    classifier: RoleClassifier,
    location: str = "",
    concurrency: int = DEFAULT_CONCURRENCY,
) -> DiscoveryReport:
    """Fetch, score, filter, dedupe and rank. Never raises because one board is down."""
    report = DiscoveryReport()
    by_name = {source.name: source for source in sources}
    semaphore = asyncio.Semaphore(concurrency)
    collected: list[Posting] = []

    async def pull(source_name: str, board: str) -> None:
        label = f"{source_name}/{board}"
        source = by_name.get(source_name)
        if source is None:
            report.boards_failed[label] = f"no source named {source_name!r} was built"
            return

        async with semaphore:
            try:
                postings = await source.fetch(board)
            except Exception as exc:
                report.boards_failed[label] = str(exc)[:200]
                return

        report.boards_ok.append(label)
        report.fetched += len(postings)
        collected.extend(postings)

    await asyncio.gather(
        *(pull(name, board) for name, tokens in boards.items() for board in tokens)
    )

    seen: set[tuple[str, str]] = set()
    for posting in collected:
        if not location_matches(posting.location, location):
            report.dropped_by_location += 1
            continue

        result = classifier.classify(posting.title, posting.description)
        if result.fit is FitLevel.NONE:
            report.dropped_by_role += 1
            continue

        if posting.dedupe_key in seen:
            report.duplicates += 1
            continue
        seen.add(posting.dedupe_key)

        report.scored.append(
            ScoredPosting(
                posting=posting,
                fit=result.fit,
                score=result.score,
                matched_keywords=result.matched_keywords,
                reason=result.reason,
            )
        )

    # Company and title break ties so two runs over the same data agree.
    report.scored.sort(
        key=lambda s: (s.fit is not FitLevel.HIGH, -s.score, s.posting.company, s.posting.title)
    )
    report.boards_ok.sort()
    return report
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_discover.py -q`
Expected: `8 passed`

- [ ] **Step 5: Commit**

```bash
git add src/jobpilot/sourcing/discover.py tests/test_sourcing_discover.py
git commit -m "feat(sourcing): discovery fan-out with an honest coverage report"
```

---

## Task 10: Export to the workbook the importer already reads

**Files:** Create `src/jobpilot/sourcing/export.py`; Test `tests/test_sourcing_export.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_export.py`:

```python
"""Discovery output must be readable by the importer that already exists."""

from __future__ import annotations

from pathlib import Path

from jobpilot.io_.excel import read_companies
from jobpilot.models import FitLevel
from jobpilot.sourcing.discover import ScoredPosting
from jobpilot.sourcing.export import to_company_inputs, write_workbook
from jobpilot.sourcing.models import Posting


def scored(company: str = "Acme", title: str = "SOC Analyst") -> ScoredPosting:
    return ScoredPosting(
        posting=Posting(
            source="greenhouse", board="acme", company=company, title=title,
            url=f"https://acme.test/{title.replace(' ', '-')}",
            location="Bengaluru, India", description="Monitor the SIEM.",
        ),
        fit=FitLevel.HIGH,
        score=9.0,
        matched_keywords=["soc"],
        reason="matched soc",
    )


def test_the_workbook_round_trips_through_the_existing_importer(tmp_path: Path) -> None:
    """The whole point: discovery writes what `jobpilot import` already understands."""
    path = write_workbook([scored()], tmp_path / "companies.xlsx")

    companies = read_companies(path)

    assert len(companies) == 1
    assert companies[0].company == "Acme"
    assert companies[0].careers_url == "https://acme.test/SOC-Analyst"


def test_the_notes_column_explains_why_the_row_is_there(tmp_path: Path) -> None:
    path = write_workbook([scored()], tmp_path / "companies.xlsx")

    companies = read_companies(path)

    assert "high" in (companies[0].notes or "").casefold()
    assert "greenhouse" in (companies[0].notes or "").casefold()


def test_company_inputs_carry_a_stable_row_index() -> None:
    rows = to_company_inputs([scored("Acme"), scored("Beta", "Security Analyst")])

    assert [r.row_index for r in rows] == [1, 2]
    assert [r.company for r in rows] == ["Acme", "Beta"]


def test_an_empty_result_still_writes_a_usable_workbook(tmp_path: Path) -> None:
    path = write_workbook([], tmp_path / "companies.xlsx")

    assert path.exists()
    assert read_companies(path) == []
```

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_export.py -q`
Expected: `ModuleNotFoundError: No module named 'jobpilot.sourcing.export'`

- [ ] **Step 3: Implement**

Create `src/jobpilot/sourcing/export.py`:

```python
"""Discovery results out, in the exact shape the importer already reads.

The headers match `io_.excel.create_template` on purpose. Discovery is a new front door to
the same house — nothing downstream of `jobpilot import` needs to know it exists.

The URL written is the posting itself, not the company careers page. That is supported: the
README already tells users to put a direct Greenhouse/Lever link in the workbook when a
marketing page hides the list.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from openpyxl import Workbook

from jobpilot.models import CompanyInput
from jobpilot.sourcing.discover import ScoredPosting

HEADERS = ["Company", "Location", "Careers Page URL", "Notes"]


def _note(item: ScoredPosting) -> str:
    return f"{item.fit} · {item.reason} · via {item.posting.source}/{item.posting.board}"


def write_workbook(scored: Sequence[ScoredPosting], path: Path) -> Path:
    """Write a workbook `jobpilot import` can read unchanged."""
    path.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Companies"
    sheet.append(HEADERS)

    for item in scored:
        sheet.append(
            [item.posting.company, item.posting.location, item.posting.url, _note(item)]
        )

    sheet.freeze_panes = "A2"
    sheet.column_dimensions["A"].width = 32
    sheet.column_dimensions["B"].width = 24
    sheet.column_dimensions["C"].width = 60
    sheet.column_dimensions["D"].width = 48
    workbook.save(path)
    return path


def to_company_inputs(scored: Sequence[ScoredPosting]) -> list[CompanyInput]:
    """Rows for the repository, for `--import` which skips the workbook entirely."""
    return [
        CompanyInput(
            row_index=index,
            company=item.posting.company,
            location=item.posting.location or None,
            careers_url=item.posting.url,
            notes=_note(item),
        )
        for index, item in enumerate(scored, start=1)
    ]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_export.py -q`
Expected: `4 passed`

- [ ] **Step 5: Commit**

```bash
git add src/jobpilot/sourcing/export.py tests/test_sourcing_export.py
git commit -m "feat(sourcing): export discoveries as an importable workbook"
```

---

## Task 11: `jobpilot discover`

**Files:** Modify `src/jobpilot/cli.py`; Test `tests/test_sourcing_cli.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_cli.py`:

```python
"""The discover command. Sync tests — the command owns its event loop."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from jobpilot.cli import app

runner = CliRunner()

GREENHOUSE_PAYLOAD = {
    "jobs": [
        {
            "id": 1,
            "title": "SOC Analyst",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
            "location": {"name": "Bengaluru, India"},
            "content": "&lt;p&gt;Monitor the SIEM and triage alerts around the clock.&lt;/p&gt;",
            "company_name": "Acme",
        },
        {
            "id": 2,
            "title": "DevOps Engineer",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/2",
            "location": {"name": "London"},
            "content": "&lt;p&gt;Own our Kubernetes estate and CI pipelines.&lt;/p&gt;",
            "company_name": "Acme",
        },
    ]
}


@pytest.fixture(autouse=True)
def offline_ats(monkeypatch: pytest.MonkeyPatch) -> None:
    """Serve every ATS request from memory so the command never touches the network."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=GREENHOUSE_PAYLOAD)

    real_client = httpx.AsyncClient

    def fake_client(*args: object, **kwargs: object) -> httpx.AsyncClient:
        kwargs.pop("transport", None)
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr("jobpilot.cli.httpx.AsyncClient", fake_client)


def boards(tmp_path: Path) -> Path:
    path = tmp_path / "boards.yaml"
    path.write_text("greenhouse:\n  - acme\n", encoding="utf-8")
    return path


def test_discovery_writes_an_importable_workbook(tmp_path: Path) -> None:
    out = tmp_path / "companies.xlsx"

    result = runner.invoke(
        app, ["discover", "--boards", str(boards(tmp_path)), "--out", str(out)]
    )

    assert result.exit_code == 0
    assert out.exists()


def test_the_location_filter_is_applied(tmp_path: Path) -> None:
    out = tmp_path / "companies.xlsx"

    result = runner.invoke(
        app,
        ["discover", "--boards", str(boards(tmp_path)), "--out", str(out),
         "--location", "India"],
    )

    assert result.exit_code == 0
    assert "1 kept" in result.stdout


def test_the_coverage_summary_is_printed(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["discover", "--boards", str(boards(tmp_path)),
         "--out", str(tmp_path / "c.xlsx")],
    )

    assert "2 postings" in result.stdout


def test_a_missing_board_file_exits_nonzero(tmp_path: Path) -> None:
    result = runner.invoke(app, ["discover", "--boards", str(tmp_path / "absent.yaml")])

    assert result.exit_code == 1


def test_json_output_is_machine_readable(tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["discover", "--boards", str(boards(tmp_path)), "--json"]
    )

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["fetched"] == 2
    assert isinstance(payload["postings"], list)
```

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_cli.py -q`
Expected: `Error: No such command 'discover'.` → exit code 2, tests fail

- [ ] **Step 3: Add the imports**

In `src/jobpilot/cli.py`, add to the import block after `import typer`:

```python
import httpx
```

and after `from jobpilot.research.factory import build_llm`:

```python
from jobpilot.sourcing.boards import BoardsError, load_boards
from jobpilot.sourcing.discover import discover as run_discovery
from jobpilot.sourcing.export import to_company_inputs, write_workbook
from jobpilot.sourcing.registry import SOURCE_NAMES, build_sources
```

- [ ] **Step 4: Add the command**

In `src/jobpilot/cli.py`, insert immediately before `def _select(`:

```python
@app.command()
def discover(
    boards: Path = typer.Option(None, "--boards", "-b", help="Board list YAML"),
    location: str = typer.Option("", "--location", "-l", help="e.g. India, Bengaluru"),
    sources: str = typer.Option("", "--sources", help="Comma-separated; default all"),
    out: Path = typer.Option(None, "--out", "-o", help="Workbook to write"),
    import_rows: bool = typer.Option(False, "--import", help="Load straight into the database"),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output"),
) -> None:
    """Find live openings for your role across public ATS job boards.

    Reads only public, unauthenticated endpoints. It never logs in to a job board and never
    scrapes one — see docs/superpowers/plans for why that line is drawn where it is.
    """
    settings = load_settings()
    board_path = boards or settings.root / "config" / "boards.yaml"

    try:
        board_map = load_boards(board_path)
    except (FileNotFoundError, BoardsError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    names = [n.strip() for n in sources.split(",") if n.strip()] or list(SOURCE_NAMES)

    async def _go() -> object:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            try:
                built = build_sources(names, client)
            except ValueError as exc:
                console.print(f"[red]{exc}[/red]")
                raise typer.Exit(code=1) from exc
            return await run_discovery(
                built,
                board_map,
                classifier=RoleClassifier(settings.matching),
                location=location,
            )

    report = asyncio.run(_go())

    if as_json:
        typer.echo(
            json.dumps(
                {
                    "fetched": report.fetched,
                    "boards_ok": report.boards_ok,
                    "boards_failed": report.boards_failed,
                    "postings": [
                        {
                            "company": s.posting.company,
                            "title": s.posting.title,
                            "url": s.posting.url,
                            "location": s.posting.location,
                            "fit": str(s.fit),
                            "score": s.score,
                        }
                        for s in report.scored
                    ],
                },
                indent=2,
            )
        )
        return

    console.print(report.summary())
    for label, reason in report.boards_failed.items():
        console.print(f"[yellow]  {label}: {reason}[/yellow]")

    table = Table(title=f"{len(report.scored)} openings")
    table.add_column("Company")
    table.add_column("Role")
    table.add_column("Location")
    table.add_column("Fit")
    for item in report.scored[:50]:
        table.add_row(
            item.posting.company, item.posting.title, item.posting.location, str(item.fit)
        )
    console.print(table)

    target = out or settings.excel_path
    write_workbook(report.scored, target)
    console.print(f"[green]Wrote[/green] {target}")

    if import_rows:
        _, repo = _bootstrap()
        for row in to_company_inputs(report.scored):
            repo.upsert_from_input(row)
        console.print(f"[green]Imported {len(report.scored)} rows[/green]")

    if not report.scored and location:
        console.print(
            f"[yellow]Nothing matched {location!r}. These boards skew to US/EU companies — "
            f"only 4 of Stripe's 553 live postings are in India. Add more board tokens to "
            f"{board_path}, or drop --location to see what is there.[/yellow]"
        )
```

- [ ] **Step 5: Add the json import**

At the top of `src/jobpilot/cli.py`, add after `import asyncio`:

```python
import json
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_cli.py -q`
Expected: `5 passed`

- [ ] **Step 7: Run it for real, once**

```bash
cp config/boards.example.yaml config/boards.yaml
.venv/Scripts/python.exe -m jobpilot.cli discover --location India --out data/input/discovered.xlsx
```
Expected: a coverage line, a table, and a written workbook. If nothing matches India, that is the finding, not a bug — the yellow hint explains it.

- [ ] **Step 8: Commit**

```bash
git add src/jobpilot/cli.py tests/test_sourcing_cli.py
git commit -m "feat(cli): jobpilot discover"
```

---

# Phase B — Push a job URL to JobPilot

This is the legitimate answer to "connect LinkedIn / Indeed / Naukri". You browse them yourself, as a human, which no terms of service prohibit. When you find something, you hand JobPilot the link. Most board Apply buttons redirect to the company's own Greenhouse/Lever/Workday anyway — so a pasted LinkedIn URL frequently ends up in the *full* fill pipeline, legitimately.

## Task 12: URL intake

**Files:** Create `src/jobpilot/sourcing/intake.py`; Test `tests/test_sourcing_intake.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_intake.py`:

```python
"""One pasted URL to one worklist row."""

from __future__ import annotations

import pytest

from jobpilot.sourcing.intake import IntakeError, company_from_url, row_from_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://boards.greenhouse.io/stripe/jobs/123", "Stripe"),
        ("https://job-boards.greenhouse.io/figma/jobs/9", "Figma"),
        ("https://jobs.lever.co/leverdemo/abc-123", "Leverdemo"),
        ("https://jobs.ashbyhq.com/ramp/xyz", "Ramp"),
        ("https://acme-corp.recruitee.com/o/soc-analyst", "Acme Corp"),
        ("https://apply.workable.com/sword-health/j/ABC/", "Sword Health"),
    ],
)
def test_the_company_is_read_out_of_a_known_ats_url(url: str, expected: str) -> None:
    assert company_from_url(url) == expected


def test_an_unknown_host_falls_back_to_its_domain_label() -> None:
    assert company_from_url("https://careers.acme-corp.com/jobs/1") == "Careers"


def test_a_job_board_url_is_named_after_the_board() -> None:
    """LinkedIn will not tell us the employer from the URL — say so rather than guess."""
    assert company_from_url("https://www.linkedin.com/jobs/view/123456") == "Linkedin"


def test_a_row_is_built_ready_for_the_repository() -> None:
    row = row_from_url("https://boards.greenhouse.io/stripe/jobs/123")

    assert row.company == "Stripe"
    assert row.careers_url == "https://boards.greenhouse.io/stripe/jobs/123"
    assert "pasted" in (row.notes or "").casefold()


def test_an_explicit_company_name_wins() -> None:
    row = row_from_url("https://www.linkedin.com/jobs/view/1", company="Acme Security")

    assert row.company == "Acme Security"


def test_a_bare_domain_gets_a_scheme() -> None:
    row = row_from_url("boards.greenhouse.io/stripe/jobs/123")

    assert row.careers_url.startswith("https://")


@pytest.mark.parametrize("url", ["", "   ", "not a url", "ftp://acme.test/job"])
def test_something_that_is_not_a_web_url_is_rejected(url: str) -> None:
    with pytest.raises(IntakeError):
        row_from_url(url)
```

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_intake.py -q`
Expected: `ModuleNotFoundError: No module named 'jobpilot.sourcing.intake'`

- [ ] **Step 3: Implement**

Create `src/jobpilot/sourcing/intake.py`:

```python
"""Turn one pasted job URL into one worklist row.

This is how LinkedIn, Indeed and Naukri reach JobPilot: **you** browse them, as a human,
and hand over the link. JobPilot never signs in to a job board and never automates one.
LinkedIn's User Agreement section 8.2 names headless browsers specifically, and the account
at risk would be the user's own — the thing they need most while job hunting.

The upside of the honest route is larger than it looks: most board "Apply" buttons redirect
to the employer's own Greenhouse, Lever or Workday, all of which JobPilot already fills.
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
    """Best-effort employer name. Exact for known ATSes, a domain label otherwise."""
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


def row_from_url(url: str, *, company: str | None = None, location: str | None = None) -> CompanyInput:
    """A repository row for a link you found yourself."""
    normalised = normalise_url(url)
    return CompanyInput(
        row_index=0,
        company=(company or "").strip() or company_from_url(normalised),
        location=location,
        careers_url=normalised,
        notes="pasted by hand",
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_intake.py -q`
Expected: `15 passed`

- [ ] **Step 5: Commit**

```bash
git add src/jobpilot/sourcing/intake.py tests/test_sourcing_intake.py
git commit -m "feat(sourcing): turn a pasted job URL into a worklist row"
```

---

## Task 13: `jobpilot add` and the API endpoint

**Files:** Modify `src/jobpilot/cli.py`, `src/jobpilot/api/app.py`, `src/jobpilot/api/schemas.py`; Test `tests/test_sourcing_add.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_sourcing_add.py`:

```python
"""Adding one job by URL, from the CLI and from the dashboard."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from jobpilot.api.app import create_app
from jobpilot.cli import app as cli_app
from jobpilot.config import Settings

runner = CliRunner()
URL = "https://boards.greenhouse.io/stripe/jobs/123"


def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


def test_the_cli_adds_a_row(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    result = runner.invoke(cli_app, ["add", URL])

    assert result.exit_code == 0
    assert "Stripe" in result.stdout


def test_the_cli_rejects_something_that_is_not_a_url(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    result = runner.invoke(cli_app, ["add", "not a url"])

    assert result.exit_code == 1


def test_the_endpoint_creates_a_row(settings: Settings) -> None:
    response = client(settings).post("/api/applications/from-url", json={"url": URL})

    assert response.status_code == 200
    assert response.json()["company"] == "Stripe"


def test_the_endpoint_honours_an_explicit_company(settings: Settings) -> None:
    response = client(settings).post(
        "/api/applications/from-url", json={"url": URL, "company": "Acme Security"}
    )

    assert response.json()["company"] == "Acme Security"


def test_the_endpoint_rejects_junk_with_a_readable_message(settings: Settings) -> None:
    response = client(settings).post("/api/applications/from-url", json={"url": "nope"})

    assert response.status_code == 400
    assert "not a web address" in response.json()["detail"]


def test_the_new_row_appears_in_the_applications_list(settings: Settings) -> None:
    api = client(settings)
    api.post("/api/applications/from-url", json={"url": URL})

    rows = api.get("/api/applications").json()

    assert any(row["company"] == "Stripe" for row in rows)
```

> Before implementing, confirm the app factory's real name and the shape of `GET /api/applications` by reading `src/jobpilot/api/app.py` and `tests/test_api.py`. If the factory is not `create_app(settings)`, adjust the `client()` helper in this test to match the existing pattern — do not change `app.py` to suit the test.

- [ ] **Step 2: Run it and watch it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_add.py -q`
Expected: failures — `No such command 'add'` and `404` for the endpoint.

- [ ] **Step 3: Add the CLI command**

In `src/jobpilot/cli.py`, add after the `discover` command:

```python
@app.command()
def add(
    url: str = typer.Argument(..., help="A job posting URL you found yourself"),
    company: str = typer.Option("", "--company", "-c", help="Override the employer name"),
) -> None:
    """Add one job you found on LinkedIn, Naukri, Indeed or anywhere else.

    You browse the board; JobPilot takes the link. It never signs in to a job board.
    """
    _, repo = _bootstrap()
    try:
        row = row_from_url(url, company=company or None)
    except IntakeError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    application = repo.upsert_from_input(row)
    console.print(f"[green]Added[/green] {application.company} — {application.careers_url}")
    console.print("Run [bold]jobpilot run[/bold] to research and fill it.")
```

Add to the import block:

```python
from jobpilot.sourcing.intake import IntakeError, row_from_url
```

- [ ] **Step 4: Add the request schema**

In `src/jobpilot/api/schemas.py`, append:

```python
class FromUrlRequest(BaseModel):
    """A job link the user found themselves."""

    url: str
    company: str | None = None
    location: str | None = None
```

- [ ] **Step 5: Add the endpoint**

In `src/jobpilot/api/app.py`, add next to the other `/api/applications` routes:

```python
    @app.post("/api/applications/from-url")
    async def add_from_url(request: FromUrlRequest) -> dict[str, Any]:
        """Add one posting by URL. JobPilot never signs in to a job board itself."""
        try:
            row = row_from_url(
                request.url, company=request.company, location=request.location
            )
        except IntakeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        application = state.repo.upsert_from_input(row)
        return {
            "id": application.id,
            "company": application.company,
            "careers_url": application.careers_url,
        }
```

Add to the imports in `app.py`:

```python
from jobpilot.sourcing.intake import IntakeError, row_from_url
```

and add `FromUrlRequest` to the existing `from jobpilot.api.schemas import (...)` block.

- [ ] **Step 6: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sourcing_add.py -q`
Expected: `6 passed`

- [ ] **Step 7: Commit**

```bash
git add src/jobpilot/cli.py src/jobpilot/api/app.py src/jobpilot/api/schemas.py tests/test_sourcing_add.py
git commit -m "feat: add a job by URL from the CLI and the dashboard API"
```

---

# Phase C — The paste box

## Task 14: Dashboard control

**Files:** Modify `src/jobpilot/api/static/index.html`, `src/jobpilot/api/static/app.js`

There is no JS test harness in this project, so this task is verified by hand. Keep it small enough that hand-verification is honest.

- [ ] **Step 1: Add the control**

In `src/jobpilot/api/static/index.html`, inside the second `.toolbar-group`, immediately before the `<input id="search" ...>` line:

```html
      <input id="add-url" class="input" type="url" placeholder="Paste a job URL…" />
      <button id="btn-add-url" class="btn btn-quiet" title="Add one job by URL">+ Add job</button>
```

- [ ] **Step 2: Add the handler**

In `src/jobpilot/api/static/app.js`, add near the other button wiring (search for `btn-import` to find it):

```javascript
async function addByUrl() {
  const field = $("add-url");
  const url = field.value.trim();
  if (!url) return;

  try {
    const created = await api("/api/applications/from-url", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
    field.value = "";
    toast(`Added ${created.company}`);
    await refresh();
  } catch (error) {
    toast(error.message, "error");
  }
}

$("btn-add-url").addEventListener("click", addByUrl);
$("add-url").addEventListener("keydown", (event) => {
  if (event.key === "Enter") addByUrl();
});
```

> Confirm the toast helper's real name and signature before writing this — search `app.js` for `toasts` and match the existing call style. If it takes only a message, drop the second argument.

- [ ] **Step 3: Verify by hand**

```bash
.venv/Scripts/python.exe -m jobpilot.cli serve
```
Open `http://127.0.0.1:8765`, paste `https://boards.greenhouse.io/stripe/jobs/123`, press Enter.
Expected: a toast reading "Added Stripe", and a new row in the grid.

- [ ] **Step 4: Commit**

```bash
git add src/jobpilot/api/static/index.html src/jobpilot/api/static/app.js
git commit -m "feat(dashboard): paste a job URL to add it"
```

---

## Task 15: Full gate and documentation

- [ ] **Step 1: Run the whole gate**

```bash
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe -m mypy
.venv/Scripts/python.exe -m pytest -q
```
Expected: `All checks passed!`, `Success: no issues found`, and all tests passing. **Gate on the exit codes, not on the output looking fine.**

- [ ] **Step 2: Format only the new files**

```bash
.venv/Scripts/python.exe -m ruff format src/jobpilot/sourcing tests/test_sourcing_*.py
```
Do **not** run `ruff format` across the repository — 17 pre-existing files would be rewritten, burying this change in unrelated diff.

- [ ] **Step 3: Update the README**

In the commands table in section 3, after the `jobpilot eval` row:

```markdown
| `jobpilot discover --location India` | Find live openings for your role on public ATS boards |
| `jobpilot add <url>` | Add one job you found on LinkedIn, Naukri or anywhere else |
```

In section 8, after the "Checking the classifier" subsection:

```markdown
### Finding the openings

```powershell
cp config/boards.example.yaml config/boards.yaml   # add company board slugs
jobpilot discover --location India --out data/input/companies.xlsx
jobpilot import
```

Discovery reads **public, unauthenticated** job board APIs — Greenhouse, Lever and Ashby —
and returns the full job description inline, so roles are classified without opening a
browser. It prints what it dropped and why, because a filter that silently returns two rows
is indistinguishable from a broken one.

**JobPilot never signs in to a job board and never scrapes one.** LinkedIn's User Agreement
names headless browsers specifically, and the account at risk would be yours — the one thing
you cannot afford to lose while job hunting. Instead, browse those boards yourself and paste
the link:

```powershell
jobpilot add https://www.linkedin.com/jobs/view/123456
```

Most board Apply buttons redirect to the employer's own Greenhouse or Lever, which JobPilot
already fills — so a pasted link usually gets the full pipeline anyway.
```

- [ ] **Step 4: Commit**

```bash
git add README.md src/jobpilot/sourcing tests/
git commit -m "docs: document discovery and URL intake"
```

---

## Self-review

**Spec coverage.** Idea 1 (find companies hiring for a role) → Tasks 3-11. Idea 2 (LinkedIn/Indeed/Naukri) → Tasks 12-14, reshaped from auto-login to paste-a-URL for the reasons in Scope. "Download or import that company list" → Task 10 writes the workbook, Task 11's `--import` loads it directly.

**Known limitations, stated rather than hidden.**
1. `location_matches` is exact-token, so "Bangalore" and "Bengaluru" do not match each other. A synonyms table is the follow-up.
2. Board tokens are curated by hand. Automatic discovery is a separate project.
3. Company names for Lever and Ashby are derived from the board slug, so `leverdemo` renders as "Leverdemo". Those APIs do not return a display name.
4. `Task 13` and `Task 14` contain two "confirm the existing name before writing" notes. They are there because the exact app-factory signature and toast helper were not read while planning; both are one grep away and neither changes the design.

**Type consistency.** `Posting`, `ScoredPosting`, `DiscoveryReport`, `SourcePort.fetch`, `get_json`, `location_matches`, `html_to_text`, `load_boards`, `build_sources`, `write_workbook`, `to_company_inputs`, `row_from_url`, `company_from_url` are each defined once and used with matching signatures throughout. `parse_iso` is defined in `greenhouse.py` and imported by `ashby.py`.

**Sequencing note.** Ship D1 (the research dossier panel) before this plan. This adds breadth; D1 makes existing depth visible.
