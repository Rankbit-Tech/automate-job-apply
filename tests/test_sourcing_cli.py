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

    assert result.exit_code == 0, result.output
    assert out.exists()


def test_the_location_filter_is_applied(tmp_path: Path) -> None:
    out = tmp_path / "companies.xlsx"

    result = runner.invoke(
        app,
        [
            "discover",
            "--boards",
            str(boards(tmp_path)),
            "--out",
            str(out),
            "--location",
            "India",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "1 kept" in result.output


def test_the_coverage_summary_is_printed(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["discover", "--boards", str(boards(tmp_path)), "--out", str(tmp_path / "c.xlsx")],
    )

    assert "2 postings" in result.output


def test_a_missing_board_file_exits_nonzero(tmp_path: Path) -> None:
    result = runner.invoke(app, ["discover", "--boards", str(tmp_path / "absent.yaml")])

    assert result.exit_code == 1


def test_an_unknown_source_exits_nonzero(tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["discover", "--boards", str(boards(tmp_path)), "--sources", "monster"]
    )

    assert result.exit_code == 1


def test_json_output_is_machine_readable(tmp_path: Path) -> None:
    result = runner.invoke(app, ["discover", "--boards", str(boards(tmp_path)), "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["fetched"] == 2
    assert isinstance(payload["postings"], list)
    assert payload["postings"][0]["company"] == "Acme"
