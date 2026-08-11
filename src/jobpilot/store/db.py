"""SQLite plumbing: connection factory + schema migrations.

Stdlib sqlite3 rather than an ORM — this is a single-user local tool and the schema is
one table plus an audit log. WAL is on so the dashboard can read while a run writes.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 4

_SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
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
    research                  TEXT,
    created_at                TEXT    NOT NULL,
    updated_at                TEXT    NOT NULL,
    processed_at              TEXT,
    submitted_at              TEXT,
    followed_up_at            TEXT,
    UNIQUE (company, careers_url)
);

CREATE INDEX IF NOT EXISTS idx_applications_status ON applications (status);
CREATE INDEX IF NOT EXISTS idx_applications_row    ON applications (row_index);

-- Append-only audit trail. Anything that submits on a human's behalf owes them a log.
CREATE TABLE IF NOT EXISTS events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER REFERENCES applications (id) ON DELETE CASCADE,
    at             TEXT NOT NULL,
    kind           TEXT NOT NULL,
    message        TEXT NOT NULL DEFAULT '',
    detail         TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_application ON events (application_id, id);

-- Small bits of UI state that would clutter settings.yaml, e.g. which workbook sheet
-- the company list was imported from.
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Research already paid for. Keyed by company + posting URL so a re-run of the same batch
-- spends no free-tier quota on answers already on disk. Rows are served subject to an age
-- limit, so a stale verdict is never mistaken for a current one.
CREATE TABLE IF NOT EXISTS research_cache (
    key        TEXT PRIMARY KEY,
    dossier    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    """Open a tuned connection. Callers own the lifetime; prefer `session()`."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def session(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Explicit BEGIN/COMMIT — we run in autocommit (isolation_level=None)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def init_db(db_path: Path) -> None:
    """Create/upgrade the schema. Safe to call on every start."""
    with session(db_path) as conn:
        conn.executescript(_SCHEMA)
        current = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if current < SCHEMA_VERSION:
            _migrate(conn, current)
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    return any(row[1] == column for row in conn.execute(f"PRAGMA table_info({table})"))


def _migrate(conn: sqlite3.Connection, from_version: int) -> None:
    """Forward-only migrations. Version 0 -> 1 is just the base schema above.

    Each step checks before it acts: `init_db` runs the schema script first, so on a fresh
    database the column already exists and a bare ALTER would fail with "duplicate column".
    """
    # 1 -> 2: the research dossier, stored as JSON next to the fill plan.
    if from_version < 2 and not _has_column(conn, "applications", "research"):
        conn.execute("ALTER TABLE applications ADD COLUMN research TEXT")

    # 2 -> 3: the research cache. CREATE TABLE IF NOT EXISTS above already made it on any
    # database opened by this version, so there is nothing left to do here — the step is
    # recorded so the version number and the schema stay honest about each other.

    # 3 -> 4: when you last chased an application.
    if from_version < 4 and not _has_column(conn, "applications", "followed_up_at"):
        conn.execute("ALTER TABLE applications ADD COLUMN followed_up_at TEXT")
