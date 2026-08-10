"""The dossier has to survive the run that produced it, or the citations are worthless."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from jobpilot.models import (
    Claim,
    CompanyInput,
    Evidence,
    FitLevel,
    FitVerdict,
    RejectedClaim,
    ResearchDossier,
)
from jobpilot.store.db import init_db
from jobpilot.store.repository import ApplicationRepository

# The applications table as it shipped before research existed.
_V1_TABLE = """
CREATE TABLE applications (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    row_index                 INTEGER NOT NULL DEFAULT 0,
    company                   TEXT    NOT NULL,
    location                  TEXT,
    careers_url               TEXT    NOT NULL,
    status                    TEXT    NOT NULL,
    channel                   TEXT    NOT NULL,
    fit                       TEXT    NOT NULL,
    role_title                TEXT,
    role_url                  TEXT,
    matched_keywords          TEXT    NOT NULL DEFAULT '[]',
    fill_plan                 TEXT,
    email_draft               TEXT,
    block_reason              TEXT,
    screenshot_path           TEXT,
    submitted_screenshot_path TEXT,
    page_html_path            TEXT,
    error_message             TEXT,
    attempts                  INTEGER NOT NULL DEFAULT 0,
    notes                     TEXT    NOT NULL DEFAULT '[]',
    created_at                TEXT    NOT NULL,
    updated_at                TEXT    NOT NULL,
    processed_at              TEXT,
    submitted_at              TEXT,
    UNIQUE (company, careers_url)
);
"""


def dossier() -> ResearchDossier:
    return ResearchDossier(
        company="Acme",
        role_title="SOC Analyst",
        role_url="https://acme.test/jobs/1",
        questions=["What seniority is required?"],
        evidence=[Evidence(id="e1", url="https://acme.test/jobs/1", snippet="Monitor the SIEM.")],
        verdict=FitVerdict(
            fit=FitLevel.HIGH,
            confidence=0.8,
            summary="Direct match.",
            claims=[Claim(text="Monitor the SIEM.", evidence_ids=["e1"])],
        ),
        rejected_claims=[RejectedClaim(text="They sponsor visas.", reason="not supported")],
        model="fake",
        prompt_version="test",
        llm_calls=2,
    )


def seed(repo: ApplicationRepository) -> int:
    app = repo.upsert_from_input(
        CompanyInput(row_index=1, company="Acme", careers_url="https://acme.test")
    )
    assert app.id is not None
    return app.id


def test_a_dossier_survives_a_round_trip(repo: ApplicationRepository) -> None:
    app_id = seed(repo)
    app = repo.get(app_id)
    assert app is not None

    app.research = dossier()
    repo.save(app)

    loaded = repo.get(app_id)
    assert loaded is not None
    assert loaded.research is not None
    assert loaded.research.verdict is not None
    assert loaded.research.verdict.fit is FitLevel.HIGH
    assert loaded.research.evidence[0].snippet == "Monitor the SIEM."
    assert loaded.research.verdict.claims[0].evidence_ids == ["e1"]
    assert loaded.research.rejected_claims[0].reason == "not supported"


def test_a_row_without_research_loads_as_none(repo: ApplicationRepository) -> None:
    loaded = repo.get(seed(repo))

    assert loaded is not None
    assert loaded.research is None


def test_opening_the_database_twice_is_safe(tmp_path: Path) -> None:
    path = tmp_path / "jobpilot.db"

    init_db(path)
    init_db(path)  # must not raise "duplicate column name"

    ApplicationRepository(path)


def test_a_database_from_before_the_research_column_is_migrated(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(_V1_TABLE)
    conn.execute("PRAGMA user_version=1")
    conn.commit()
    conn.close()

    repo = ApplicationRepository(path)  # opening it must upgrade the schema
    app_id = seed(repo)
    app = repo.get(app_id)
    assert app is not None

    app.research = dossier()
    repo.save(app)

    loaded = repo.get(app_id)
    assert loaded is not None
    assert loaded.research is not None
