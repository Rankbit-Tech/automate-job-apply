"""Clearing company data and removing uploaded files.

Every route here destroys something the user cannot get back, so each one refuses to act
without an explicit confirmation in the body. A stray fetch must not be able to wipe a
job hunt.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobpilot.api.app import create_app
from jobpilot.config import Settings
from jobpilot.models import CompanyInput, Status
from jobpilot.store.repository import ApplicationRepository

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
    settings.resume_path.parent.mkdir(parents=True, exist_ok=True)
    settings.resume_path.write_bytes(b"%PDF-1.4 resume")
    settings.excel_path.write_bytes(b"fake workbook")
    with TestClient(create_app(settings)) as test_client:
        test_client.settings = settings  # type: ignore[attr-defined]
        yield test_client


def seed(settings: Settings) -> None:
    repo = ApplicationRepository(settings.db_path)
    for index, (company, status) in enumerate(
        [("Acme", Status.PENDING), ("Globex", Status.NO_MATCH), ("Initech", Status.SUBMITTED)],
        start=1,
    ):
        row = repo.upsert_from_input(
            CompanyInput(row_index=index, company=company, careers_url=f"https://{index}.test")
        )
        row.status = status
        repo.save(row)


# ---- clearing company data --------------------------------------------------------------


def test_clearing_keeps_submitted_rows_by_default(client: TestClient) -> None:
    """Losing the record that you applied somewhere means applying there twice."""
    seed(client.settings)  # type: ignore[attr-defined]

    body = client.request("DELETE", "/api/applications", json={"confirm": True}).json()

    remaining = client.get("/api/applications").json()
    assert body["deleted"] == 2
    assert [r["company"] for r in remaining] == ["Initech"]


def test_everything_can_be_wiped_when_asked_explicitly(client: TestClient) -> None:
    seed(client.settings)  # type: ignore[attr-defined]

    client.request("DELETE", "/api/applications", json={"confirm": True, "keep_submitted": False})

    assert client.get("/api/applications").json() == []


def test_clearing_without_confirmation_is_refused(client: TestClient) -> None:
    seed(client.settings)  # type: ignore[attr-defined]

    response = client.request("DELETE", "/api/applications", json={"confirm": False})

    assert response.status_code == 400
    assert len(client.get("/api/applications").json()) == 3


def test_an_empty_body_is_refused(client: TestClient) -> None:
    seed(client.settings)  # type: ignore[attr-defined]

    assert client.request("DELETE", "/api/applications", json={}).status_code == 400
    assert len(client.get("/api/applications").json()) == 3


def test_clearing_an_empty_database_is_harmless(client: TestClient) -> None:
    response = client.request("DELETE", "/api/applications", json={"confirm": True})

    assert response.status_code == 200
    assert response.json()["deleted"] == 0


# ---- removing uploaded files -------------------------------------------------------------


def test_the_resume_can_be_removed(client: TestClient) -> None:
    settings = client.settings  # type: ignore[attr-defined]

    response = client.request("DELETE", "/api/resume", json={"confirm": True})

    assert response.status_code == 200
    assert not settings.resume_path.exists()


def test_the_workbook_can_be_removed(client: TestClient) -> None:
    settings = client.settings  # type: ignore[attr-defined]

    response = client.request("DELETE", "/api/workbook", json={"confirm": True})

    assert response.status_code == 200
    assert not settings.excel_path.exists()


def test_removing_a_file_without_confirmation_is_refused(client: TestClient) -> None:
    settings = client.settings  # type: ignore[attr-defined]

    assert client.request("DELETE", "/api/resume", json={"confirm": False}).status_code == 400
    assert settings.resume_path.exists()


def test_removing_a_file_that_is_already_gone_is_not_an_error(client: TestClient) -> None:
    """Two clicks on a trash icon should not produce a red toast."""
    client.request("DELETE", "/api/resume", json={"confirm": True})

    second = client.request("DELETE", "/api/resume", json={"confirm": True})

    assert second.status_code == 200
    assert second.json()["existed"] is False


def test_removing_the_workbook_leaves_the_imported_rows_alone(client: TestClient) -> None:
    """Deleting the spreadsheet is not the same as abandoning the companies in it."""
    seed(client.settings)  # type: ignore[attr-defined]

    client.request("DELETE", "/api/workbook", json={"confirm": True})

    assert len(client.get("/api/applications").json()) == 3


def test_the_summary_reflects_a_removed_resume(client: TestClient) -> None:
    client.request("DELETE", "/api/resume", json={"confirm": True})

    assert client.get("/api/summary").json()["resume_exists"] is False


def test_a_workbook_that_is_not_really_a_spreadsheet_does_not_break_the_panel(
    client: TestClient,
) -> None:
    """Otherwise you cannot open the panel you would use to replace the bad file.

    openpyxl raises BadZipFile, which is not an OSError, so a narrower catch let it 500
    the whole profile endpoint.
    """
    settings = client.settings  # type: ignore[attr-defined]
    settings.excel_path.write_bytes(b"this is not a spreadsheet at all")

    response = client.get("/api/profile")

    assert response.status_code == 200
    assert response.json()["workbook"]["sheets"] == []
