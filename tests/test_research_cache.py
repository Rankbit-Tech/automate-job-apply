"""Remembering what was already researched, so a re-run costs no quota.

Re-running the pipeline is normal — a site was down, a profile field changed, you want the
rest of the batch. Paying two model calls per company again for a posting that has not moved
wastes a scarce free-tier allowance on an answer already on disk.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from jobpilot.models import Claim, Evidence, FitLevel, FitVerdict, ResearchDossier, utcnow
from jobpilot.research.cache import ResearchCache


def dossier(fit: FitLevel = FitLevel.HIGH) -> ResearchDossier:
    return ResearchDossier(
        company="Acme",
        role_title="SOC Analyst",
        role_url="https://acme.test/jobs/1",
        evidence=[Evidence(id="e1", url="https://acme.test/jobs/1", snippet="Monitor the SIEM.")],
        verdict=FitVerdict(
            fit=fit,
            confidence=0.8,
            summary="Match.",
            claims=[Claim(text="Monitor the SIEM.", evidence_ids=["e1"])],
        ),
        model="fake",
        llm_calls=2,
    )


def cache(tmp_path: Path) -> ResearchCache:
    return ResearchCache(tmp_path / "jobpilot.db")


def test_a_miss_returns_nothing(tmp_path: Path) -> None:
    assert cache(tmp_path).get("Acme", "https://acme.test/jobs/1") is None


def test_what_was_stored_comes_back(tmp_path: Path) -> None:
    store = cache(tmp_path)
    store.put("Acme", "https://acme.test/jobs/1", dossier())

    found = store.get("Acme", "https://acme.test/jobs/1")

    assert found is not None
    assert found.verdict is not None
    assert found.verdict.fit is FitLevel.HIGH
    assert found.evidence[0].snippet == "Monitor the SIEM."


def test_a_different_role_at_the_same_company_is_a_different_entry(tmp_path: Path) -> None:
    store = cache(tmp_path)
    store.put("Acme", "https://acme.test/jobs/1", dossier())

    assert store.get("Acme", "https://acme.test/jobs/2") is None


def test_the_key_ignores_case_and_surrounding_space(tmp_path: Path) -> None:
    store = cache(tmp_path)
    store.put("  Acme  ", "https://acme.test/jobs/1", dossier())

    assert store.get("acme", "https://acme.test/jobs/1") is not None


def test_an_entry_past_its_age_limit_is_not_served(tmp_path: Path) -> None:
    """A posting can be edited or filled; a month-old verdict is not evidence about today."""
    store = cache(tmp_path)
    store.put("Acme", "https://acme.test/jobs/1", dossier(), at=utcnow() - timedelta(days=40))

    assert store.get("Acme", "https://acme.test/jobs/1", max_age=timedelta(days=14)) is None


def test_a_fresh_entry_is_served(tmp_path: Path) -> None:
    store = cache(tmp_path)
    store.put("Acme", "https://acme.test/jobs/1", dossier(), at=utcnow() - timedelta(days=2))

    assert store.get("Acme", "https://acme.test/jobs/1", max_age=timedelta(days=14)) is not None


def test_storing_again_replaces_the_previous_answer(tmp_path: Path) -> None:
    store = cache(tmp_path)
    store.put("Acme", "https://acme.test/jobs/1", dossier(FitLevel.HIGH))
    store.put("Acme", "https://acme.test/jobs/1", dossier(FitLevel.STRETCH))

    found = store.get("Acme", "https://acme.test/jobs/1")

    assert found is not None and found.verdict is not None
    assert found.verdict.fit is FitLevel.STRETCH


def test_a_degraded_dossier_is_never_cached(tmp_path: Path) -> None:
    """Caching a rate-limit failure would keep serving it after the quota resets."""
    store = cache(tmp_path)
    failed = ResearchDossier(
        company="Acme",
        role_title="SOC Analyst",
        degraded=True,
        degraded_reason="free tier exhausted",
    )

    store.put("Acme", "https://acme.test/jobs/1", failed)

    assert store.get("Acme", "https://acme.test/jobs/1") is None


def test_clearing_empties_the_store(tmp_path: Path) -> None:
    store = cache(tmp_path)
    store.put("Acme", "https://acme.test/jobs/1", dossier())

    store.clear()

    assert store.get("Acme", "https://acme.test/jobs/1") is None


def test_it_shares_the_database_the_rest_of_the_app_uses(tmp_path: Path) -> None:
    """One file to back up, one file to delete."""
    from jobpilot.store.repository import ApplicationRepository

    path = tmp_path / "jobpilot.db"
    ApplicationRepository(path)
    ResearchCache(path).put("Acme", "https://acme.test/jobs/1", dossier())

    assert ResearchCache(path).get("Acme", "https://acme.test/jobs/1") is not None
