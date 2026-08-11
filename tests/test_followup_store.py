"""Follow-ups have to survive the run that created them — that is the whole point."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from pathlib import Path

from typer.testing import CliRunner

from jobpilot.cli import app as cli_app
from jobpilot.models import CompanyInput, Status, utcnow
from jobpilot.store.repository import ApplicationRepository

runner = CliRunner()


def sent(repo: ApplicationRepository, company: str, days_ago: float) -> int:
    application = repo.upsert_from_input(
        CompanyInput(row_index=1, company=company, careers_url=f"https://{company}.test")
    )
    assert application.id is not None
    application.status = Status.SUBMITTED
    application.role_title = "SOC Analyst"
    application.submitted_at = utcnow() - timedelta(days=days_ago)
    repo.save(application)
    return application.id


def test_the_follow_up_timestamp_round_trips(repo: ApplicationRepository) -> None:
    row_id = sent(repo, "acme", 10)
    application = repo.get(row_id)
    assert application is not None

    application.followed_up_at = utcnow()
    repo.save(application)

    reloaded = repo.get(row_id)
    assert reloaded is not None
    assert reloaded.followed_up_at is not None


def test_a_row_that_was_never_chased_reads_as_none(repo: ApplicationRepository) -> None:
    reloaded = repo.get(sent(repo, "acme", 3))

    assert reloaded is not None
    assert reloaded.followed_up_at is None


def test_a_database_from_before_the_column_is_migrated(tmp_path: Path) -> None:
    """Existing users must not lose their history to a schema bump."""
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            row_index INTEGER NOT NULL DEFAULT 0,
            company TEXT NOT NULL, location TEXT, careers_url TEXT NOT NULL,
            status TEXT NOT NULL, channel TEXT NOT NULL, fit TEXT NOT NULL,
            role_title TEXT, role_url TEXT,
            matched_keywords TEXT NOT NULL DEFAULT '[]',
            fill_plan TEXT, email_draft TEXT, block_reason TEXT,
            screenshot_path TEXT, submitted_screenshot_path TEXT, page_html_path TEXT,
            error_message TEXT, attempts INTEGER NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT '[]', research TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            processed_at TEXT, submitted_at TEXT,
            UNIQUE (company, careers_url)
        );
        """
    )
    conn.execute("PRAGMA user_version=2")
    conn.commit()
    conn.close()

    repo = ApplicationRepository(path)
    row_id = sent(repo, "acme", 9)
    application = repo.get(row_id)
    assert application is not None

    application.followed_up_at = utcnow()
    repo.save(application)

    assert repo.get(row_id).followed_up_at is not None  # type: ignore[union-attr]


def test_the_command_lists_what_is_due(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))
    from jobpilot.config import Settings

    repo = ApplicationRepository(Settings(root=tmp_path).db_path)
    sent(repo, "Acme", 12)
    sent(repo, "Globex", 1)

    result = runner.invoke(cli_app, ["followups"])

    assert result.exit_code == 0, result.output
    assert "Acme" in result.output
    assert "Globex" not in result.output


def test_the_command_says_so_when_nothing_is_due(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))
    from jobpilot.config import Settings

    ApplicationRepository(Settings(root=tmp_path).db_path)

    result = runner.invoke(cli_app, ["followups"])

    assert result.exit_code == 0
    assert "nothing" in result.output.casefold()


def test_marking_one_done_stops_it_being_listed(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))
    from jobpilot.config import Settings

    repo = ApplicationRepository(Settings(root=tmp_path).db_path)
    row_id = sent(repo, "Acme", 12)

    done = runner.invoke(cli_app, ["followups", "--done", str(row_id)])
    assert done.exit_code == 0, done.output

    assert "Acme" not in runner.invoke(cli_app, ["followups"]).output


def test_the_wait_can_be_shortened(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))
    from jobpilot.config import Settings

    repo = ApplicationRepository(Settings(root=tmp_path).db_path)
    sent(repo, "Globex", 3)

    assert "Globex" in runner.invoke(cli_app, ["followups", "--days", "2"]).output
