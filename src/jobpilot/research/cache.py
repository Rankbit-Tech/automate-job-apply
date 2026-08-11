"""Research already paid for.

Two model calls per company is cheap once and expensive on the fourth re-run of the same
batch. The cache is keyed on company plus posting URL and served subject to an age limit,
so repeating a run costs nothing while a month-old verdict is never mistaken for a current
one — a posting can be edited, or filled, after we last looked at it.

Degraded dossiers are deliberately not stored. Caching "free tier exhausted" would keep
serving that failure long after the quota reset, turning a one-day problem into a permanent
one.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from pathlib import Path

from jobpilot.models import ResearchDossier, utcnow
from jobpilot.store.db import init_db, session

#: Long enough that a re-run is free, short enough that a filled role is re-checked.
DEFAULT_MAX_AGE = timedelta(days=14)


def cache_key(company: str, role_url: str) -> str:
    """Stable key, insensitive to case and surrounding whitespace."""
    raw = f"{company.strip().casefold()}|{role_url.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ResearchCache:
    """Stored in the same SQLite file as everything else — one file to back up or delete."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        # The cache can be the first thing to touch the database — `jobpilot run` builds it
        # before any repository exists — so it creates the schema rather than assuming it.
        init_db(db_path)

    def get(
        self,
        company: str,
        role_url: str,
        max_age: timedelta = DEFAULT_MAX_AGE,
    ) -> ResearchDossier | None:
        """The stored dossier, or None when absent, unreadable or too old."""
        with session(self.db_path) as conn:
            row = conn.execute(
                "SELECT dossier, created_at FROM research_cache WHERE key = ?",
                (cache_key(company, role_url),),
            ).fetchone()

        if row is None:
            return None

        try:
            created = datetime.fromisoformat(row["created_at"])
        except ValueError:
            return None
        if utcnow() - created > max_age:
            return None

        try:
            return ResearchDossier.model_validate_json(row["dossier"])
        except ValueError:
            # A dossier written by an older shape of the model is a miss, not a crash.
            return None

    def put(
        self,
        company: str,
        role_url: str,
        dossier: ResearchDossier,
        *,
        at: datetime | None = None,
    ) -> None:
        """Store a usable dossier. Degraded ones are dropped — see the module docstring."""
        if dossier.degraded or dossier.verdict is None:
            return

        with session(self.db_path) as conn:
            conn.execute(
                "INSERT INTO research_cache (key, dossier, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT (key) DO UPDATE SET dossier = excluded.dossier, "
                "created_at = excluded.created_at",
                (
                    cache_key(company, role_url),
                    dossier.model_dump_json(),
                    (at or utcnow()).isoformat(),
                ),
            )

    def clear(self) -> None:
        with session(self.db_path) as conn:
            conn.execute("DELETE FROM research_cache")
