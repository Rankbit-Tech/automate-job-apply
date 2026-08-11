"""Repository over the SQLite tables.

All reads/writes of `Application` go through here so the JSON (de)serialisation of
FillPlan / EmailDraft lives in exactly one place.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from jobpilot.models import (
    Application,
    BlockReason,
    Channel,
    CompanyInput,
    EmailDraft,
    FillPlan,
    FitLevel,
    ResearchDossier,
    Status,
    utcnow,
)
from jobpilot.store.db import init_db, session, transaction

#: meta key: which workbook sheet the company list was imported from.
META_EXCEL_SHEET = "excel_sheet"


class EventKind(StrEnum):
    CREATED = "created"
    STATUS_CHANGE = "status_change"
    FILLED = "filled"
    HUMAN_CONFIRMED = "human_confirmed"  # the only gate into submission
    SUBMITTED = "submitted"
    SUBMIT_FAILED = "submit_failed"
    ERROR = "error"
    NOTE = "note"
    #: Step-by-step timings for one row's pass through the pipeline.
    TRACE = "trace"


_COLUMNS = (
    "row_index",
    "company",
    "location",
    "careers_url",
    "status",
    "channel",
    "fit",
    "role_title",
    "role_url",
    "matched_keywords",
    "fill_plan",
    "email_draft",
    "block_reason",
    "screenshot_path",
    "submitted_screenshot_path",
    "page_html_path",
    "error_message",
    "attempts",
    "notes",
    "research",
    "created_at",
    "updated_at",
    "processed_at",
    "submitted_at",
    "followed_up_at",
)


def _dt(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


def _optional(row: sqlite3.Row, column: str) -> Any:
    """Read a column that a database opened before its migration may not have yet.

    `.keys()` is deliberate and must stay. `sqlite3.Row` is a sequence, not a mapping, so
    `column in row` tests the row's *values* — it returns False for a column that exists,
    which would silently read every dossier back as None.
    """
    return row[column] if column in row.keys() else None  # noqa: SIM118


def _row_to_application(row: sqlite3.Row) -> Application:
    return Application(
        id=row["id"],
        row_index=row["row_index"],
        company=row["company"],
        location=row["location"],
        careers_url=row["careers_url"],
        status=Status(row["status"]),
        channel=Channel(row["channel"]),
        fit=FitLevel(row["fit"]),
        role_title=row["role_title"],
        role_url=row["role_url"],
        matched_keywords=json.loads(row["matched_keywords"] or "[]"),
        fill_plan=FillPlan.model_validate_json(row["fill_plan"]) if row["fill_plan"] else None,
        email_draft=(
            EmailDraft.model_validate_json(row["email_draft"]) if row["email_draft"] else None
        ),
        block_reason=BlockReason(row["block_reason"]) if row["block_reason"] else None,
        screenshot_path=row["screenshot_path"],
        submitted_screenshot_path=row["submitted_screenshot_path"],
        page_html_path=row["page_html_path"],
        error_message=row["error_message"],
        attempts=row["attempts"],
        notes=json.loads(row["notes"] or "[]"),
        research=(
            ResearchDossier.model_validate_json(raw_research)
            if (raw_research := _optional(row, "research"))
            else None
        ),
        created_at=_parse_dt(row["created_at"]) or utcnow(),
        updated_at=_parse_dt(row["updated_at"]) or utcnow(),
        processed_at=_parse_dt(row["processed_at"]),
        submitted_at=_parse_dt(row["submitted_at"]),
        followed_up_at=_parse_dt(_optional(row, "followed_up_at")),
    )


def _application_to_values(app: Application) -> dict[str, Any]:
    return {
        "row_index": app.row_index,
        "company": app.company,
        "location": app.location,
        "careers_url": app.careers_url,
        "status": app.status.value,
        "channel": app.channel.value,
        "fit": app.fit.value,
        "role_title": app.role_title,
        "role_url": app.role_url,
        "matched_keywords": json.dumps(app.matched_keywords),
        "fill_plan": app.fill_plan.model_dump_json() if app.fill_plan else None,
        "email_draft": app.email_draft.model_dump_json() if app.email_draft else None,
        "block_reason": app.block_reason.value if app.block_reason else None,
        "screenshot_path": app.screenshot_path,
        "submitted_screenshot_path": app.submitted_screenshot_path,
        "page_html_path": app.page_html_path,
        "error_message": app.error_message,
        "attempts": app.attempts,
        "notes": json.dumps(app.notes),
        "research": app.research.model_dump_json() if app.research else None,
        "created_at": _dt(app.created_at),
        "updated_at": _dt(utcnow()),
        "processed_at": _dt(app.processed_at),
        "submitted_at": _dt(app.submitted_at),
        "followed_up_at": _dt(app.followed_up_at),
    }


class ApplicationRepository:
    """Thread-safe by virtue of opening a short-lived connection per call."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        init_db(db_path)

    # ---- reads -----------------------------------------------------------------------

    def get(self, application_id: int) -> Application | None:
        with session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE id = ?", (application_id,)
            ).fetchone()
        return _row_to_application(row) if row else None

    def list_all(self, status: Status | None = None) -> list[Application]:
        sql = "SELECT * FROM applications"
        params: tuple[Any, ...] = ()
        if status is not None:
            sql += " WHERE status = ?"
            params = (status.value,)
        sql += " ORDER BY row_index ASC, id ASC"
        with session(self.db_path) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [_row_to_application(r) for r in rows]

    def status_counts(self) -> dict[str, int]:
        with session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS n FROM applications GROUP BY status"
            ).fetchall()
        return {r["status"]: r["n"] for r in rows}

    def events(self, application_id: int, limit: int = 100) -> list[dict[str, Any]]:
        with session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT at, kind, message, detail FROM events "
                "WHERE application_id = ? ORDER BY id DESC LIMIT ?",
                (application_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---- writes ----------------------------------------------------------------------

    def upsert_from_input(self, item: CompanyInput) -> Application:
        """Idempotent import: re-running `jobpilot import` never duplicates a row and
        never resets a row that has already been processed."""
        with session(self.db_path) as conn, transaction(conn) as tx:
            existing = tx.execute(
                "SELECT * FROM applications WHERE company = ? AND careers_url = ?",
                (item.company, item.careers_url),
            ).fetchone()
            if existing:
                tx.execute(
                    "UPDATE applications SET row_index = ?, location = ?, updated_at = ? "
                    "WHERE id = ?",
                    (item.row_index, item.location, _dt(utcnow()), existing["id"]),
                )
                row = tx.execute(
                    "SELECT * FROM applications WHERE id = ?", (existing["id"],)
                ).fetchone()
                return _row_to_application(row)

            app = Application(
                row_index=item.row_index,
                company=item.company,
                location=item.location,
                careers_url=item.careers_url,
                status=Status.PENDING,
            )
            values = _application_to_values(app)
            placeholders = ", ".join("?" for _ in _COLUMNS)
            cur = tx.execute(
                f"INSERT INTO applications ({', '.join(_COLUMNS)}) VALUES ({placeholders})",
                tuple(values[c] for c in _COLUMNS),
            )
            app.id = int(cur.lastrowid or 0)
            _insert_event(tx, app.id, EventKind.CREATED, f"Imported {item.company}")
            return app

    def save(self, app: Application) -> Application:
        if app.id is None:
            raise ValueError("save() requires a persisted application (id is None)")
        values = _application_to_values(app)
        assignments = ", ".join(f"{c} = ?" for c in _COLUMNS)
        with session(self.db_path) as conn, transaction(conn) as tx:
            tx.execute(
                f"UPDATE applications SET {assignments} WHERE id = ?",
                (*[values[c] for c in _COLUMNS], app.id),
            )
        app.updated_at = utcnow()
        return app

    def set_status(
        self,
        application_id: int,
        status: Status,
        *,
        message: str = "",
        error: str | None = None,
    ) -> None:
        with session(self.db_path) as conn, transaction(conn) as tx:
            tx.execute(
                "UPDATE applications SET status = ?, error_message = ?, updated_at = ? "
                "WHERE id = ?",
                (status.value, error, _dt(utcnow()), application_id),
            )
            _insert_event(
                tx,
                application_id,
                EventKind.STATUS_CHANGE,
                message or f"-> {status.value}",
            )

    def compare_and_set_status(self, application_id: int, expected: Status, new: Status) -> bool:
        """Atomic guard used by the submit endpoint so a double-click cannot submit twice."""
        with session(self.db_path) as conn, transaction(conn) as tx:
            cur = tx.execute(
                "UPDATE applications SET status = ?, updated_at = ? WHERE id = ? AND status = ?",
                (new.value, _dt(utcnow()), application_id, expected.value),
            )
            changed = cur.rowcount == 1
            if changed:
                _insert_event(
                    tx,
                    application_id,
                    EventKind.STATUS_CHANGE,
                    f"{expected.value} -> {new.value}",
                )
        return changed

    def add_event(
        self,
        application_id: int,
        kind: EventKind,
        message: str,
        detail: str | None = None,
    ) -> None:
        with session(self.db_path) as conn, transaction(conn) as tx:
            _insert_event(tx, application_id, kind, message, detail)

    # ---- small key/value state ---------------------------------------------------------
    #: Which workbook sheet the company list came from, so the CLI, the dashboard and the
    #: next run all agree on it.

    def get_meta(self, key: str) -> str | None:
        with session(self.db_path) as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with session(self.db_path) as conn, transaction(conn) as tx:
            tx.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def recover_interrupted(self) -> int:
        """Un-stick rows left mid-flight by a Ctrl+C or a crash.

        RUNNING is safe to redo — nothing was sent. SUBMITTING is not: the click may or
        may not have landed, so those rows go to a human instead of being retried.
        """
        with session(self.db_path) as conn, transaction(conn) as tx:
            running = tx.execute(
                "UPDATE applications SET status = ?, updated_at = ? WHERE status = ?",
                (Status.PENDING.value, _dt(utcnow()), Status.RUNNING.value),
            ).rowcount
            interrupted = tx.execute(
                "UPDATE applications SET status = ?, error_message = ?, updated_at = ? "
                "WHERE status = ?",
                (
                    Status.NEEDS_MANUAL.value,
                    "Submission was interrupted — check with the employer before retrying.",
                    _dt(utcnow()),
                    Status.SUBMITTING.value,
                ),
            ).rowcount
        return running + interrupted

    def delete_unsubmitted(self) -> int:
        """Drop every row except the ones already sent to an employer.

        Used when you switch which workbook sheet holds your company list: the previous
        list was the wrong one, but a submitted application is a record we never destroy.
        """
        with session(self.db_path) as conn, transaction(conn) as tx:
            cursor = tx.execute(
                "DELETE FROM applications WHERE status != ?", (Status.SUBMITTED.value,)
            )
        return cursor.rowcount

    def delete_all(self) -> int:
        with session(self.db_path) as conn, transaction(conn) as tx:
            cur = tx.execute("DELETE FROM applications")
            tx.execute("DELETE FROM events")
            # Including remembered state — a reset that leaves a stale sheet name behind
            # makes the dashboard disagree with what was actually imported.
            tx.execute("DELETE FROM meta")
        return cur.rowcount


def _insert_event(
    conn: sqlite3.Connection,
    application_id: int | None,
    kind: EventKind,
    message: str,
    detail: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO events (application_id, at, kind, message, detail) VALUES (?, ?, ?, ?, ?)",
        (application_id, _dt(utcnow()), kind.value, message, detail),
    )
