from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from jobpilot.io_.excel import (
    ExcelFormatError,
    create_template,
    export_status,
    list_sheets,
    pick_sheet,
    read_companies,
)
from jobpilot.models import Application, FitLevel, Status


def _write(path: Path, rows: list[list[object]]) -> Path:
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    wb.save(path)
    return path


def test_template_has_headers_and_no_importable_rows(tmp_path: Path) -> None:
    """A placeholder company would be processed on the first run — the template ships empty."""
    path = create_template(tmp_path / "companies.xlsx")
    assert [c.value for c in load_workbook(path).active[1]] == [
        "Company",
        "Location",
        "Careers Page URL",
        "Notes",
    ]
    assert read_companies(path) == []


def test_a_filled_in_template_reads_back(tmp_path: Path) -> None:
    path = create_template(tmp_path / "companies.xlsx")
    wb = load_workbook(path)
    wb.active.append(["Acme Security", "Pune", "https://acme.example/careers", ""])
    wb.save(path)

    companies = read_companies(path)
    assert [c.company for c in companies] == ["Acme Security"]
    assert companies[0].careers_url == "https://acme.example/careers"


def test_alias_headers_and_title_row(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "input.xlsx",
        [
            ["Target companies — Q3"],
            [],
            ["Sr", "Organisation", "City", "Career Page URL", "Remarks"],
            [1, "Acme Security", "Pune", "https://acme.example/jobs", "warm intro"],
            [2, "Globex", "Remote", "globex.example/careers", None],
        ],
    )
    companies = read_companies(path)
    assert [c.company for c in companies] == ["Acme Security", "Globex"]
    assert companies[0].location == "Pune"
    assert companies[1].careers_url.startswith("https://")


def test_rows_without_urls_are_skipped_not_fatal(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "input.xlsx",
        [
            ["Company", "Careers Page URL"],
            ["Has URL", "https://a.example/careers"],
            ["No URL", ""],
            ["Bad URL", "not a link"],
        ],
    )
    assert [c.company for c in read_companies(path)] == ["Has URL"]


def test_duplicate_rows_are_collapsed(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "input.xlsx",
        [
            ["Company", "Careers Page URL"],
            ["Acme", "https://acme.example/careers"],
            ["Acme", "https://acme.example/careers"],
        ],
    )
    assert len(read_companies(path)) == 1


def test_headerless_sheet_infers_columns(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "input.xlsx",
        [
            ["Acme Security Private Limited", "https://acme.example/careers"],
            ["Globex Cyber Services", "https://globex.example/jobs"],
        ],
    )
    companies = read_companies(path)
    assert len(companies) == 2
    assert companies[0].careers_url == "https://acme.example/careers"


def test_unusable_sheet_raises(tmp_path: Path) -> None:
    path = _write(tmp_path / "input.xlsx", [["Name", "Phone"], ["Acme", "123"]])
    with pytest.raises(ExcelFormatError):
        read_companies(path)


class TestMultiSheetWorkbooks:
    """A real job-hunt workbook has a README, a postings tab and a careers-page tab."""

    def _build(self, path: Path) -> Path:
        wb = Workbook()
        readme = wb.active
        readme.title = "READ ME"
        readme.append(["Cyber Security Job Search Workbook"])
        readme.append(["TAB 1 - Specific openings. TAB 2 - Target companies."])

        openings = wb.create_sheet("Specific Openings")
        openings.append(["Job postings, links are live board searches"])
        openings.append([])
        openings.append(["#", "Job Title", "Company", "Link"])
        for i in range(6):
            openings.append(
                [i, "SOC Analyst", f"Board Co {i}", f"https://in.indeed.com/jobs?q=soc+{i}"]
            )

        targets = wb.create_sheet("Target Companies")
        targets.append(["Apply directly on their site"])
        targets.append([])
        targets.append(["#", "Company", "Location (India)", "Careers Link"])
        for i in range(4):
            targets.append([i, f"Real Co {i}", "Pune", f"https://real{i}.example/careers"])

        wb.save(path)
        return path

    def test_the_prose_tab_does_not_crash_the_import(self, tmp_path: Path) -> None:
        """The bug: sheet 0 was a README, header detection raised, the API 500'd."""
        path = self._build(tmp_path / "workbook.xlsx")
        companies = read_companies(path)
        assert [c.company for c in companies] == [f"Real Co {i}" for i in range(4)]

    def test_careers_pages_beat_a_bigger_tab_of_board_searches(self, tmp_path: Path) -> None:
        path = self._build(tmp_path / "workbook.xlsx")
        summaries = {s.name: s for s in list_sheets(path)}

        assert summaries["READ ME"].usable is False
        assert summaries["Specific Openings"].direct_links == 0
        assert summaries["Target Companies"].direct_links == 4
        # Fewer rows, but every one is a real careers page.
        assert pick_sheet(list_sheets(path)).name == "Target Companies"  # type: ignore[union-attr]

    def test_an_explicit_sheet_wins(self, tmp_path: Path) -> None:
        path = self._build(tmp_path / "workbook.xlsx")
        companies = read_companies(path, "Specific Openings")
        assert len(companies) == 6
        assert all("indeed" in c.careers_url for c in companies)

    def test_an_unknown_sheet_name_says_what_is_available(self, tmp_path: Path) -> None:
        path = self._build(tmp_path / "workbook.xlsx")
        with pytest.raises(ExcelFormatError, match="Target Companies"):
            read_companies(path, "Nope")

    def test_sheet_summaries_describe_themselves(self, tmp_path: Path) -> None:
        path = self._build(tmp_path / "workbook.xlsx")
        summaries = {s.name: s for s in list_sheets(path)}
        assert summaries["Specific Openings"].describe() == (
            "Specific Openings (6 rows, 6 job-board searches)"
        )
        assert summaries["Target Companies"].describe() == "Target Companies (4 rows)"


def test_missing_file_message_points_at_init(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="jobpilot init"):
        read_companies(tmp_path / "nope.xlsx")


def test_export_writes_every_row(tmp_path: Path) -> None:
    rows = [
        Application(
            company="Acme",
            careers_url="https://acme.example/careers",
            role_title="SOC Analyst",
            fit=FitLevel.HIGH,
            status=Status.READY_TO_SUBMIT,
        ),
        Application(company="Globex", careers_url="https://globex.example", status=Status.NO_MATCH),
    ]
    target = export_status(rows, tmp_path / "out.xlsx")
    sheet = load_workbook(target).active
    assert sheet.max_row == 3
    assert sheet.cell(row=2, column=1).value == "Acme"


def test_export_csv(tmp_path: Path) -> None:
    target = export_status(
        [Application(company="Acme", careers_url="https://acme.example")], tmp_path / "out.csv"
    )
    assert "Acme" in target.read_text(encoding="utf-8-sig")
