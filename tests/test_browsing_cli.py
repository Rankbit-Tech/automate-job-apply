"""The `jobpilot browse` command, without opening a browser."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from jobpilot.browsing.registry import BOARD_NAMES, build_board
from jobpilot.cli import app
from jobpilot.config import Settings
from jobpilot.sourcing.discover import ScoredPosting
from jobpilot.sourcing.models import Posting

runner = CliRunner()


def test_the_registry_knows_indeed() -> None:
    assert "indeed" in BOARD_NAMES
    assert build_board("indeed").name == "indeed"


def test_an_unknown_board_lists_the_valid_ones() -> None:
    with pytest.raises(ValueError, match="indeed"):
        build_board("monster")


def test_the_profile_directory_lives_under_data(tmp_path: Path) -> None:
    from jobpilot.browsing.profile import profile_dir

    directory = profile_dir(Settings(root=tmp_path))

    assert directory == tmp_path / "data" / "browser-profile"


def scored(title: str = "SOC Analyst") -> ScoredPosting:
    from jobpilot.models import FitLevel

    return ScoredPosting(
        posting=Posting(
            source="indeed",
            board="in.indeed.com",
            company="Acme",
            title=title,
            url="https://in.indeed.com/viewjob?jk=abc",
            location="Bengaluru",
            description="Monitor the SIEM.",
            external_id="abc",
        ),
        fit=FitLevel.HIGH,
        score=9.0,
        matched_keywords=["soc"],
        reason="matched soc",
    )


@pytest.fixture
def fake_browse(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Replace the browser and the walk, keeping the command's own logic under test."""
    from contextlib import asynccontextmanager

    from jobpilot.browsing.session import BrowseResult

    captured: dict[str, object] = {}

    @asynccontextmanager
    async def fake_browser(settings: object, **kwargs: object):
        class FakeContext:
            pages: list[object] = []

            async def new_page(self) -> object:
                return object()

        captured["opened"] = True
        yield FakeContext()

    async def fake_collect(board: object, page: object, **kwargs: object) -> BrowseResult:
        captured.update(kwargs)
        return BrowseResult(scored=[scored()], seen=1, pages_read=1)

    monkeypatch.setattr("jobpilot.cli.signed_in_browser", fake_browser)
    monkeypatch.setattr("jobpilot.cli.collect_from_board", fake_collect)
    return captured


def test_browsing_reports_what_it_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_browse: dict[str, object]
) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    result = runner.invoke(
        app, ["browse", "--role", "SOC Analyst", "--location", "Bengaluru", "--yes"]
    )

    assert result.exit_code == 0, result.output
    assert "SOC Analyst" in result.output
    assert fake_browse["opened"] is True


def test_the_role_and_location_reach_the_board(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_browse: dict[str, object]
) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    runner.invoke(app, ["browse", "--role", "SOC Analyst", "--location", "Pune", "--yes"])

    assert fake_browse["role"] == "SOC Analyst"
    assert fake_browse["location"] == "Pune"


def test_the_page_cap_is_passed_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_browse: dict[str, object]
) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    runner.invoke(app, ["browse", "--role", "SOC", "--pages", "2", "--yes"])

    assert fake_browse["max_pages"] == 2


def test_nothing_is_saved_without_the_import_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_browse: dict[str, object]
) -> None:
    from jobpilot.store.repository import ApplicationRepository

    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))
    runner.invoke(app, ["browse", "--role", "SOC Analyst", "--yes"])

    settings = Settings(root=tmp_path)
    assert ApplicationRepository(settings.db_path).list_all() == []


def test_the_import_flag_creates_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_browse: dict[str, object]
) -> None:
    from jobpilot.store.repository import ApplicationRepository

    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))
    result = runner.invoke(app, ["browse", "--role", "SOC Analyst", "--import", "--yes"])

    assert result.exit_code == 0, result.output
    rows = ApplicationRepository(Settings(root=tmp_path).db_path).list_all()
    assert [r.company for r in rows] == ["Acme"]


def test_an_unknown_board_exits_nonzero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    result = runner.invoke(app, ["browse", "--board", "monster", "--role", "SOC", "--yes"])

    assert result.exit_code == 1


def test_the_terms_warning_is_shown_before_anything_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_browse: dict[str, object]
) -> None:
    """The user should not discover the trade-off afterwards."""
    monkeypatch.setenv("JOBPILOT_ROOT", str(tmp_path))

    result = runner.invoke(app, ["browse", "--role", "SOC Analyst", "--yes"])

    assert "terms" in result.output.casefold()
