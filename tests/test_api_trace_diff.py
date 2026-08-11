"""What the detail endpoint must expose for the trace viewer and the fill-diff view."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobpilot.api.app import create_app
from jobpilot.config import Settings
from jobpilot.models import CompanyInput, FieldAction, FillPlan, LocatorSpec, Status
from jobpilot.store.repository import ApplicationRepository, EventKind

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
        test_client.settings = settings  # type: ignore[attr-defined]
        yield test_client


def seed(settings: Settings) -> int:
    repo = ApplicationRepository(settings.db_path)
    app = repo.upsert_from_input(
        CompanyInput(row_index=1, company="Acme", careers_url="https://acme.test")
    )
    assert app.id is not None
    app.status = Status.READY_TO_SUBMIT
    app.role_title = "SOC Analyst"
    app.fill_plan = FillPlan(
        form_url="https://acme.test/apply",
        submit=LocatorSpec(strategy="css", value="#submit"),
        actions=[
            FieldAction(
                field_key="email",
                kind="fill",
                locator=LocatorSpec(strategy="css", value="[name=email]"),
                value="jay@example.com",
                label_text="Email address",
                required=True,
                applied=True,
            ),
            FieldAction(
                field_key="notice_period",
                kind="fill",
                locator=LocatorSpec(strategy="css", value="[name=notice]"),
                value=None,
                label_text="Notice period",
                required=True,
                applied=False,
                error="no answer in your profile",
            ),
        ],
        unfilled_required=["Notice period"],
    )
    repo.save(app)
    repo.add_event(
        app.id,
        EventKind.TRACE,
        "3 steps in 9.4s, slowest fill",
        detail=json.dumps(
            [
                {"name": "discovery", "duration_ms": 1200, "detail": "4 roles", "failed": False},
                {"name": "fill", "duration_ms": 8000, "detail": "1/2 fields", "failed": False},
            ]
        ),
    )
    return app.id


# ---- D4: the trace ---------------------------------------------------------------------


def test_the_trace_reaches_the_detail_endpoint(client: TestClient) -> None:
    row_id = seed(client.settings)  # type: ignore[attr-defined]

    trace = client.get(f"/api/applications/{row_id}").json()["trace"]

    assert [step["name"] for step in trace] == ["discovery", "fill"]


def test_each_step_carries_its_duration_and_note(client: TestClient) -> None:
    row_id = seed(client.settings)  # type: ignore[attr-defined]

    trace = client.get(f"/api/applications/{row_id}").json()["trace"]

    assert trace[1]["duration_ms"] == 8000
    assert trace[1]["detail"] == "1/2 fields"


def test_a_row_with_no_trace_returns_an_empty_list(client: TestClient) -> None:
    repo = ApplicationRepository(client.settings.db_path)  # type: ignore[attr-defined]
    bare = repo.upsert_from_input(
        CompanyInput(row_index=2, company="Globex", careers_url="https://globex.test")
    )

    assert client.get(f"/api/applications/{bare.id}").json()["trace"] == []


def test_a_corrupt_trace_does_not_break_the_endpoint(client: TestClient) -> None:
    """A bad row in the log must not take the whole detail page down."""
    row_id = seed(client.settings)  # type: ignore[attr-defined]
    repo = ApplicationRepository(client.settings.db_path)  # type: ignore[attr-defined]
    repo.add_event(row_id, EventKind.TRACE, "broken", detail="{not json")

    response = client.get(f"/api/applications/{row_id}")

    assert response.status_code == 200


# ---- D2: the fill diff -----------------------------------------------------------------


def test_the_filled_fields_are_exposed_with_their_labels(client: TestClient) -> None:
    row_id = seed(client.settings)  # type: ignore[attr-defined]

    fields = client.get(f"/api/applications/{row_id}").json()["fill_plan"]["actions"]

    email = next(a for a in fields if a["field_key"] == "email")
    assert email["label_text"] == "Email address"
    assert email["value"] == "jay@example.com"
    assert email["applied"] is True


def test_a_field_that_could_not_be_answered_says_why(client: TestClient) -> None:
    row_id = seed(client.settings)  # type: ignore[attr-defined]

    fields = client.get(f"/api/applications/{row_id}").json()["fill_plan"]["actions"]

    notice = next(a for a in fields if a["field_key"] == "notice_period")
    assert notice["applied"] is False
    assert "no answer in your profile" in notice["error"]


def test_the_row_summary_counts_what_was_filled(client: TestClient) -> None:
    seed(client.settings)  # type: ignore[attr-defined]

    row = client.get("/api/applications").json()[0]

    assert row["fields_filled"] == 1
    assert row["fields_total"] == 2
    assert row["unfilled_required"] == ["Notice period"]
