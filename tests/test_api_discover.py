"""Searching for jobs from the dashboard, and adding many at once.

Search does not save anything. You look at what came back, tick the ones you want, and
those become rows — the same shape a workbook import produces.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from jobpilot.api.app import create_app
from jobpilot.config import Settings

CANDIDATE_YAML = """
first_name: Jay
last_name: Rathod
email: jay@example.com
phone: "+919000000000"
current_location: "Ahmedabad, Gujarat, India"
"""

PAYLOAD = {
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
            "title": "Cloud Security Engineer",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/2",
            "location": {"name": "London"},
            "content": "&lt;p&gt;Own posture management across our AWS estate.&lt;/p&gt;",
            "company_name": "Acme",
        },
    ]
}


@pytest.fixture(autouse=True)
def offline_ats(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=PAYLOAD)

    real_client = httpx.AsyncClient

    def fake_client(*args: object, **kwargs: object) -> httpx.AsyncClient:
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr("jobpilot.api.app.httpx.AsyncClient", fake_client)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    settings.candidate_path.parent.mkdir(parents=True, exist_ok=True)
    settings.candidate_path.write_text(CANDIDATE_YAML, encoding="utf-8")
    (settings.root / "config" / "boards.yaml").write_text(
        "greenhouse:\n  - acme\n", encoding="utf-8"
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_search_returns_matching_postings(client: TestClient) -> None:
    body = client.post("/api/discover", json={"role": "", "location": ""}).json()

    assert body["summary"]
    assert len(body["postings"]) == 2
    assert body["postings"][0]["company"] == "Acme"


def test_the_location_filter_narrows_the_result(client: TestClient) -> None:
    body = client.post("/api/discover", json={"location": "India"}).json()

    assert [p["title"] for p in body["postings"]] == ["SOC Analyst"]


def test_the_role_filter_narrows_the_result(client: TestClient) -> None:
    body = client.post("/api/discover", json={"role": "SOC Analyst"}).json()

    assert [p["title"] for p in body["postings"]] == ["SOC Analyst"]


def test_searching_saves_nothing(client: TestClient) -> None:
    """Search is a look, not a commitment."""
    client.post("/api/discover", json={})

    assert client.get("/api/applications").json() == []


def test_a_missing_board_list_is_a_readable_error(tmp_path: Path) -> None:
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    settings.candidate_path.parent.mkdir(parents=True, exist_ok=True)
    settings.candidate_path.write_text(CANDIDATE_YAML, encoding="utf-8")

    with TestClient(create_app(settings)) as bare:
        response = bare.post("/api/discover", json={})

    assert response.status_code == 400
    assert "boards" in response.json()["detail"].casefold()


def test_selected_postings_become_rows(client: TestClient) -> None:
    found = client.post("/api/discover", json={"location": "India"}).json()
    urls = [p["url"] for p in found["postings"]]

    added = client.post("/api/applications/bulk-urls", json={"urls": urls}).json()

    assert added["added"] == 1
    assert len(client.get("/api/applications").json()) == 1


def test_adding_a_search_result_keeps_the_company_the_search_already_knew(
    client: TestClient,
) -> None:
    """Deriving 'Acme' from the URL when the API told us 'Acme' is a downgrade.

    Greenhouse reports `company_name`; the URL slug does not always match it. Throwing the
    real name away and guessing from the path is a silent data-quality loss.
    """
    found = client.post("/api/discover", json={"location": "India"}).json()
    posting = found["postings"][0]

    client.post(
        "/api/applications/bulk-urls",
        json={
            "items": [
                {
                    "url": posting["url"],
                    "company": posting["company"],
                    "location": posting["location"],
                }
            ]
        },
    )

    row = client.get("/api/applications").json()[0]
    assert row["company"] == "Acme"
    assert row["location"] == "Bengaluru, India"


def test_items_and_plain_urls_can_be_mixed(client: TestClient) -> None:
    body = {
        "urls": ["https://boards.greenhouse.io/stripe/jobs/1"],
        "items": [{"url": "https://jobs.lever.co/leverdemo/2", "company": "Lever Demo Inc"}],
    }

    added = client.post("/api/applications/bulk-urls", json=body).json()

    assert added["added"] == 2
    companies = {r["company"] for r in client.get("/api/applications").json()}
    assert companies == {"Stripe", "Lever Demo Inc"}


def test_bulk_add_accepts_a_pasted_block_of_urls(client: TestClient) -> None:
    """Fifty LinkedIn links at once, not fifty separate pastes."""
    urls = [
        "https://www.linkedin.com/jobs/view/1",
        "https://boards.greenhouse.io/stripe/jobs/2",
        "https://jobs.lever.co/leverdemo/3",
    ]

    added = client.post("/api/applications/bulk-urls", json={"urls": urls}).json()

    assert added["added"] == 3
    assert added["failed"] == []


def test_bulk_add_reports_the_bad_lines_and_keeps_the_good_ones(client: TestClient) -> None:
    urls = ["https://boards.greenhouse.io/stripe/jobs/2", "not a url", ""]

    added = client.post("/api/applications/bulk-urls", json={"urls": urls}).json()

    assert added["added"] == 1
    assert len(added["failed"]) == 1
    assert "not a url" in added["failed"][0]["url"]


def test_bulk_add_does_not_duplicate_a_url_already_present(client: TestClient) -> None:
    url = "https://boards.greenhouse.io/stripe/jobs/2"
    client.post("/api/applications/bulk-urls", json={"urls": [url]})

    client.post("/api/applications/bulk-urls", json={"urls": [url]})

    assert len(client.get("/api/applications").json()) == 1


def test_blank_lines_in_a_pasted_block_are_ignored_not_reported(client: TestClient) -> None:
    """Pasting from a browser leaves blank lines. They are not mistakes."""
    urls = ["https://boards.greenhouse.io/stripe/jobs/2", "", "   ", "\n"]

    added = client.post("/api/applications/bulk-urls", json={"urls": urls}).json()

    assert added["added"] == 1
    assert added["failed"] == []


def test_an_empty_list_is_accepted_quietly(client: TestClient) -> None:
    added = client.post("/api/applications/bulk-urls", json={"urls": []}).json()

    assert added["added"] == 0
