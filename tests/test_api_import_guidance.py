"""Importing with no workbook must guide, not scold.

The dashboard once answered this with "Run `jobpilot init` to create a template you can
fill in" — a terminal instruction, shown to somebody who is holding a mouse, in an app whose
whole point is that you never need the terminal.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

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


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    settings.candidate_path.parent.mkdir(parents=True, exist_ok=True)
    settings.candidate_path.write_text(CANDIDATE_YAML, encoding="utf-8")
    with TestClient(create_app(settings)) as test_client:
        test_client.settings = settings  # type: ignore[attr-defined]
        yield test_client


def test_importing_without_a_workbook_is_a_readable_400(client: TestClient) -> None:
    response = client.post("/api/import", json={})

    assert response.status_code == 400


def test_the_message_points_at_the_upload_not_the_terminal(client: TestClient) -> None:
    detail = client.post("/api/import", json={}).json()["detail"]

    assert "Profile & files" in detail
    assert "jobpilot init" not in detail
    assert "terminal" not in detail.casefold()


def test_the_message_names_the_path_it_looked_at(client: TestClient) -> None:
    """Knowing where it looked is what makes the message actionable."""
    detail = client.post("/api/import", json={}).json()["detail"]

    assert "companies.xlsx" in detail


def test_the_summary_says_the_workbook_is_missing(client: TestClient) -> None:
    """This is what the button uses to route to the uploader instead of erroring."""
    summary = client.get("/api/summary").json()

    assert summary["excel_exists"] is False


def test_a_present_workbook_imports_normally(client: TestClient) -> None:
    from openpyxl import load_workbook

    from jobpilot.io_.excel import create_template

    settings = client.settings  # type: ignore[attr-defined]
    create_template(settings.excel_path)
    workbook = load_workbook(settings.excel_path)
    workbook.active.append(["Acme Security", "Pune", "https://acme.example/careers", ""])
    workbook.save(settings.excel_path)

    response = client.post("/api/import", json={})

    assert response.status_code == 200
    assert response.json()["imported"] == 1
