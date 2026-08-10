"""Adding one job by URL, from the CLI and from the dashboard."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from jobpilot.api.app import create_app
from jobpilot.cli import app as cli_app
from jobpilot.config import Settings

runner = CliRunner()
URL = "https://boards.greenhouse.io/stripe/jobs/123"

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
        yield test_client


def test_the_cli_adds_a_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    result = runner.invoke(cli_app, ["add", URL])

    assert result.exit_code == 0, result.output
    assert "Stripe" in result.output


def test_the_cli_rejects_something_that_is_not_a_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    result = runner.invoke(cli_app, ["add", "not a url"])

    assert result.exit_code == 1


def test_the_cli_accepts_an_explicit_company(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    result = runner.invoke(
        cli_app,
        ["add", "https://www.linkedin.com/jobs/view/1", "--company", "Acme Security"],
    )

    assert result.exit_code == 0, result.output
    assert "Acme Security" in result.output


def test_the_endpoint_creates_a_row(client: TestClient) -> None:
    response = client.post("/api/applications/from-url", json={"url": URL})

    assert response.status_code == 200
    assert response.json()["company"] == "Stripe"


def test_the_endpoint_honours_an_explicit_company(client: TestClient) -> None:
    response = client.post(
        "/api/applications/from-url", json={"url": URL, "company": "Acme Security"}
    )

    assert response.json()["company"] == "Acme Security"


def test_the_endpoint_rejects_junk_with_a_readable_message(client: TestClient) -> None:
    response = client.post("/api/applications/from-url", json={"url": "nope"})

    assert response.status_code == 400
    assert "not a web address" in response.json()["detail"]


def test_the_new_row_appears_in_the_applications_list(client: TestClient) -> None:
    client.post("/api/applications/from-url", json={"url": URL})

    rows = client.get("/api/applications").json()

    assert any(row["company"] == "Stripe" for row in rows)


def test_pasting_the_same_url_twice_does_not_duplicate_the_row(client: TestClient) -> None:
    client.post("/api/applications/from-url", json={"url": URL})
    client.post("/api/applications/from-url", json={"url": URL})

    rows = client.get("/api/applications").json()

    assert len([r for r in rows if r["company"] == "Stripe"]) == 1
