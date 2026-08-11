"""The coverage command, reading real rows out of the database."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from jobpilot.cli import app
from jobpilot.config import Settings
from jobpilot.eval.coverage import records_from
from jobpilot.models import CompanyInput, FieldAction, FillPlan, LocatorSpec, Status
from jobpilot.store.repository import ApplicationRepository

runner = CliRunner()


def action(key: str, *, applied: bool) -> FieldAction:
    return FieldAction(
        field_key=key,
        kind="fill",
        locator=LocatorSpec(strategy="css", value=f"[name={key}]"),
        value="x" if applied else None,
        label_text=key.replace("_", " ").title(),
        required=True,
        applied=applied,
    )


def seed(settings: Settings, ats: str, *, filled: int, total: int, index: int) -> None:
    repo = ApplicationRepository(settings.db_path)
    row = repo.upsert_from_input(
        CompanyInput(row_index=index, company=f"Co{index}", careers_url=f"https://{index}.test")
    )
    row.status = Status.READY_TO_SUBMIT
    row.fill_plan = FillPlan(
        form_url="https://x.test/apply",
        ats=ats,
        submit=LocatorSpec(strategy="css", value="#submit"),
        actions=[action(f"f{i}", applied=i < filled) for i in range(total)],
        unfilled_required=[] if filled == total else ["Notice period"],
    )
    repo.save(row)


def test_with_no_fills_it_says_so_rather_than_printing_zeros(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    result = runner.invoke(app, ["coverage"])

    assert result.exit_code == 0
    assert "no filled forms" in result.output.casefold()


def test_it_reports_a_row_per_ats(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))
    settings = Settings(root=tmp_path)
    seed(settings, "greenhouse", filled=10, total=10, index=1)
    seed(settings, "workday", filled=5, total=10, index=2)

    result = runner.invoke(app, ["coverage"])

    assert result.exit_code == 0, result.output
    assert "greenhouse" in result.output
    assert "workday" in result.output


def test_a_thin_sample_is_flagged_not_quoted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))
    seed(Settings(root=tmp_path), "ashby", filled=5, total=5, index=1)

    result = runner.invoke(app, ["coverage"])

    assert "anecdote" in result.output.casefold() or "too few" in result.output.casefold()


def test_the_report_can_be_written_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))
    seed(Settings(root=tmp_path), "greenhouse", filled=9, total=10, index=1)
    out = tmp_path / "reports" / "coverage.md"

    result = runner.invoke(app, ["coverage", "--out", str(out)])

    assert result.exit_code == 0, result.output
    assert "greenhouse" in out.read_text(encoding="utf-8")


def test_rows_that_never_reached_a_form_are_excluded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A CAPTCHA is not a filling failure; counting it would measure the internet."""
    settings = Settings(root=tmp_path)
    repo = ApplicationRepository(settings.db_path)
    blocked = repo.upsert_from_input(
        CompanyInput(row_index=1, company="Blocked", careers_url="https://b.test")
    )
    blocked.status = Status.NEEDS_MANUAL
    repo.save(blocked)

    assert records_from(repo.list_all()) == []
