"""Discovery output must be readable by the importer that already exists."""

from __future__ import annotations

from pathlib import Path

from jobpilot.io_.excel import read_companies
from jobpilot.models import FitLevel
from jobpilot.sourcing.discover import ScoredPosting
from jobpilot.sourcing.export import to_company_inputs, write_workbook
from jobpilot.sourcing.models import Posting


def scored(company: str = "Acme", title: str = "SOC Analyst") -> ScoredPosting:
    return ScoredPosting(
        posting=Posting(
            source="greenhouse",
            board="acme",
            company=company,
            title=title,
            url=f"https://acme.test/{title.replace(' ', '-')}",
            location="Bengaluru, India",
            description="Monitor the SIEM.",
        ),
        fit=FitLevel.HIGH,
        score=9.0,
        matched_keywords=["soc"],
        reason="matched soc",
    )


def test_the_workbook_round_trips_through_the_existing_importer(tmp_path: Path) -> None:
    """The whole point: discovery writes what `jobpilot import` already understands."""
    path = write_workbook([scored()], tmp_path / "companies.xlsx")

    companies = read_companies(path)

    assert len(companies) == 1
    assert companies[0].company == "Acme"
    assert companies[0].careers_url == "https://acme.test/SOC-Analyst"


def test_the_notes_column_explains_why_the_row_is_there(tmp_path: Path) -> None:
    path = write_workbook([scored()], tmp_path / "companies.xlsx")

    companies = read_companies(path)

    assert "high" in (companies[0].notes or "").casefold()
    assert "greenhouse" in (companies[0].notes or "").casefold()


def test_company_inputs_carry_a_stable_row_index() -> None:
    rows = to_company_inputs([scored("Acme"), scored("Beta", "Security Analyst")])

    assert [r.row_index for r in rows] == [1, 2]
    assert [r.company for r in rows] == ["Acme", "Beta"]


def test_an_empty_result_still_writes_a_usable_workbook(tmp_path: Path) -> None:
    path = write_workbook([], tmp_path / "companies.xlsx")

    assert path.exists()
    assert read_companies(path) == []
