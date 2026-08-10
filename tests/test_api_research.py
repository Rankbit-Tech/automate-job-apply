"""Exposing the research dossier to the dashboard.

The point of this endpoint is the part most tools hide: not just the verdict, but the
sentence each claim came from, and the claims that were thrown away for not having one.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobpilot.api.app import create_app
from jobpilot.config import Settings
from jobpilot.models import (
    Claim,
    CompanyInput,
    Evidence,
    FitLevel,
    FitVerdict,
    RejectedClaim,
    ResearchDossier,
)
from jobpilot.store.repository import ApplicationRepository

CANDIDATE_YAML = """
first_name: Jay
last_name: Rathod
email: jay@example.com
phone: "+919000000000"
current_location: "Ahmedabad, Gujarat, India"
experience_years: 2
experience_months: 4
"""

SNIPPET = "Monitor the SIEM around the clock and triage alerts for the blue team."


def dossier(*, degraded: bool = False, grounded: bool = True) -> ResearchDossier:
    return ResearchDossier(
        company="Acme",
        role_title="SOC Analyst",
        role_url="https://acme.example/jobs/1",
        questions=["What seniority is required?"],
        evidence=[Evidence(id="e1", url="https://acme.example/jobs/1", snippet=SNIPPET)],
        verdict=FitVerdict(
            fit=FitLevel.HIGH,
            confidence=0.82 if grounded else 0.0,
            summary="Monitors a SIEM, two years, matches directly.",
            claims=(
                [Claim(text="Monitor the SIEM and triage alerts.", evidence_ids=["e1"])]
                if grounded
                else []
            ),
        ),
        rejected_claims=[
            RejectedClaim(text="They sponsor visas.", reason="not supported by cited text")
        ],
        degraded=degraded,
        degraded_reason="free tier: 50 requests per day" if degraded else None,
        model="gemini-2.5-flash",
        prompt_version="2026-08-03.1",
        llm_calls=2,
    )


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    settings.candidate_path.parent.mkdir(parents=True, exist_ok=True)
    settings.candidate_path.write_text(CANDIDATE_YAML, encoding="utf-8")
    with TestClient(create_app(settings)) as test_client:
        test_client.settings = settings  # type: ignore[attr-defined]
        yield test_client


def seed(settings: Settings, research: ResearchDossier | None) -> int:
    repo = ApplicationRepository(settings.db_path)
    app = repo.upsert_from_input(
        CompanyInput(row_index=1, company="Acme", careers_url="https://acme.example/careers")
    )
    assert app.id is not None
    app.role_title = "SOC Analyst"
    app.fit = FitLevel.HIGH
    app.research = research
    repo.save(app)
    return app.id


def test_a_row_without_research_says_so_rather_than_erroring(client: TestClient) -> None:
    row_id = seed(client.settings, None)  # type: ignore[attr-defined]

    detail = client.get(f"/api/applications/{row_id}").json()

    assert detail["research"] is None


def test_the_dossier_reaches_the_dashboard_with_its_evidence(client: TestClient) -> None:
    row_id = seed(client.settings, dossier())  # type: ignore[attr-defined]

    research = client.get(f"/api/applications/{row_id}").json()["research"]

    assert research["verdict"]["fit"] == "high"
    assert research["verdict"]["confidence"] == 0.82
    assert research["evidence"][0]["id"] == "e1"
    assert research["evidence"][0]["snippet"] == SNIPPET


def test_every_claim_carries_the_evidence_id_it_cites(client: TestClient) -> None:
    row_id = seed(client.settings, dossier())  # type: ignore[attr-defined]

    research = client.get(f"/api/applications/{row_id}").json()["research"]

    assert research["verdict"]["claims"][0]["evidence_ids"] == ["e1"]


def test_discarded_claims_are_shown_not_hidden(client: TestClient) -> None:
    """What the agent got wrong is worth seeing — it is why the rest can be trusted."""
    row_id = seed(client.settings, dossier())  # type: ignore[attr-defined]

    research = client.get(f"/api/applications/{row_id}").json()["research"]

    assert research["rejected_claims"][0]["text"] == "They sponsor visas."
    assert research["rejected_claims"][0]["reason"] == "not supported by cited text"


def test_provenance_is_reported(client: TestClient) -> None:
    row_id = seed(client.settings, dossier())  # type: ignore[attr-defined]

    research = client.get(f"/api/applications/{row_id}").json()["research"]

    assert research["model"] == "gemini-2.5-flash"
    assert research["prompt_version"] == "2026-08-03.1"
    assert research["llm_calls"] == 2


def test_a_degraded_run_explains_itself(client: TestClient) -> None:
    row_id = seed(client.settings, dossier(degraded=True))  # type: ignore[attr-defined]

    research = client.get(f"/api/applications/{row_id}").json()["research"]

    assert research["degraded"] is True
    assert "free tier" in research["degraded_reason"]


def test_the_grid_row_summarises_research_without_the_full_dossier(
    client: TestClient,
) -> None:
    """The list endpoint stays small; the badge only needs four facts."""
    seed(client.settings, dossier())  # type: ignore[attr-defined]

    row = client.get("/api/applications").json()[0]

    assert row["has_research"] is True
    assert row["research_fit"] == "high"
    assert row["research_confidence"] == 0.82
    assert row["research_degraded"] is False


def test_a_row_without_research_reports_empty_summary_fields(client: TestClient) -> None:
    seed(client.settings, None)  # type: ignore[attr-defined]

    row = client.get("/api/applications").json()[0]

    assert row["has_research"] is False
    assert row["research_fit"] is None
    assert row["research_confidence"] is None


def test_an_ungrounded_verdict_reports_zero_confidence_to_the_ui(client: TestClient) -> None:
    seed(client.settings, dossier(grounded=False))  # type: ignore[attr-defined]

    row = client.get("/api/applications").json()[0]

    assert row["research_confidence"] == 0.0
    assert row["has_research"] is True
