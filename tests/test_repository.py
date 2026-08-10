from __future__ import annotations

from jobpilot.models import (
    Application,
    CompanyInput,
    FieldAction,
    FillPlan,
    LocatorSpec,
    Status,
)
from jobpilot.store.repository import ApplicationRepository, EventKind


def _input(company: str = "Acme", url: str = "https://acme.example/careers") -> CompanyInput:
    return CompanyInput(row_index=2, company=company, careers_url=url, location="Pune")


def test_upsert_is_idempotent(repo: ApplicationRepository) -> None:
    first = repo.upsert_from_input(_input())
    second = repo.upsert_from_input(_input())
    assert first.id == second.id
    assert len(repo.list_all()) == 1


def test_upsert_does_not_reset_progress(repo: ApplicationRepository) -> None:
    app = repo.upsert_from_input(_input())
    assert app.id is not None
    repo.set_status(app.id, Status.SUBMITTED)

    repo.upsert_from_input(_input())
    assert repo.get(app.id).status is Status.SUBMITTED  # type: ignore[union-attr]


def test_fill_plan_survives_a_round_trip(repo: ApplicationRepository) -> None:
    app = repo.upsert_from_input(_input())
    app.fill_plan = FillPlan(
        form_url="https://acme.example/apply",
        ats="greenhouse",
        actions=[
            FieldAction(
                field_key="email",
                kind="fill",
                locator=LocatorSpec(strategy="css", value='input[name="email"]'),
                value="jay@example.com",
                applied=True,
            )
        ],
        submit=LocatorSpec(strategy="css", value="#submit_app"),
    )
    app.status = Status.READY_TO_SUBMIT
    repo.save(app)

    loaded = repo.get(app.id)  # type: ignore[arg-type]
    assert loaded is not None
    assert loaded.fill_plan is not None
    assert loaded.fill_plan.actions[0].value == "jay@example.com"
    assert loaded.can_submit is True


def test_compare_and_set_blocks_a_double_submit(repo: ApplicationRepository) -> None:
    app = repo.upsert_from_input(_input())
    assert app.id is not None
    repo.set_status(app.id, Status.READY_TO_SUBMIT)

    assert repo.compare_and_set_status(app.id, Status.READY_TO_SUBMIT, Status.SUBMITTING) is True
    assert repo.compare_and_set_status(app.id, Status.READY_TO_SUBMIT, Status.SUBMITTING) is False


def test_events_are_recorded_newest_first(repo: ApplicationRepository) -> None:
    app = repo.upsert_from_input(_input())
    assert app.id is not None
    repo.add_event(app.id, EventKind.HUMAN_CONFIRMED, "clicked confirm")

    kinds = [e["kind"] for e in repo.events(app.id)]
    assert kinds[0] == EventKind.HUMAN_CONFIRMED.value
    assert EventKind.CREATED.value in kinds


def test_interrupted_rows_are_recovered(repo: ApplicationRepository) -> None:
    """Ctrl+C mid-run used to strand rows in 'Processing…' forever."""
    running = repo.upsert_from_input(_input("Acme", "https://acme.example/careers"))
    submitting = repo.upsert_from_input(_input("Globex", "https://globex.example/careers"))
    done = repo.upsert_from_input(_input("Initech", "https://initech.example/careers"))
    assert running.id and submitting.id and done.id

    repo.set_status(running.id, Status.RUNNING)
    repo.set_status(submitting.id, Status.SUBMITTING)
    repo.set_status(done.id, Status.SUBMITTED)

    assert repo.recover_interrupted() == 2

    # Nothing was sent for a RUNNING row, so it is safe to redo.
    assert repo.get(running.id).status is Status.PENDING  # type: ignore[union-attr]
    # A SUBMITTING row may or may not have landed — never retry it silently.
    interrupted = repo.get(submitting.id)
    assert interrupted is not None
    assert interrupted.status is Status.NEEDS_MANUAL
    assert "interrupted" in (interrupted.error_message or "")
    assert repo.get(done.id).status is Status.SUBMITTED  # type: ignore[union-attr]


def test_can_submit_requires_a_plan_with_a_submit_control() -> None:
    app = Application(company="Acme", careers_url="https://acme.example", status=Status.READY_TO_SUBMIT)
    assert app.can_submit is False

    app.fill_plan = FillPlan(form_url="https://acme.example/apply")
    assert app.can_submit is False

    app.fill_plan.submit = LocatorSpec(strategy="css", value="button[type=submit]")
    assert app.can_submit is True
