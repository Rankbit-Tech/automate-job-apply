"""Read the input workbook and export the status table back out.

Real-world workbooks have a title row, merged cells, and headers that say "Career Page"
in one file and "Careers URL" in the next. So we sniff the header row rather than
assuming row 1, and match column names by alias.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from jobpilot.logging_setup import get_logger
from jobpilot.models import Application, CompanyInput

log = get_logger(__name__)

# Longest aliases first so "careers page url" wins over "url".
_ALIASES: dict[str, tuple[str, ...]] = {
    "careers_url": (
        "careers page url",
        "career page url",
        "careers page",
        "career page",
        "careers url",
        "career url",
        "careers link",
        "job link",
        "jobs url",
        "apply link",
        "application link",
        "website",
        "url",
        "link",
    ),
    "company": (
        "company name",
        "organisation",
        "organization",
        "employer",
        "company",
        "name",
    ),
    "location": ("location", "city", "head office", "hq", "based in", "region"),
    "notes": ("notes", "remarks", "comment", "comments"),
}

#: Links that run a search on a job board rather than pointing at a company's own form.
#: A tab full of these is a research list, not an apply-here list.
_BOARD_SEARCH_RE = re.compile(
    r"indeed\.[a-z.]+/jobs\?|linkedin\.com/jobs/search|naukri\.com/[a-z-]*jobs(-in)?[?-]|"
    r"glassdoor\.[a-z.]+/Job/|monster\.[a-z.]+/search|shine\.com/job-search|"
    r"[?&]q=|[?&]keywords?=|/search\?",
    re.IGNORECASE,
)

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
#: Workbooks routinely hold bare domains — "globex.example/careers" with no scheme.
_BARE_DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9-]*(\.[a-z0-9-]+)+(/\S*)?$", re.IGNORECASE)


def _extract_url(text: str) -> str | None:
    """Pull a URL out of a cell, accepting bare domains. CompanyInput adds the scheme."""
    text = text.strip()
    if not text:
        return None
    match = _URL_RE.search(text)
    if match:
        return match.group(0)
    return text if _BARE_DOMAIN_RE.match(text) else None


class ExcelFormatError(RuntimeError):
    """The workbook is readable but we cannot tell which column is which."""


@dataclass(slots=True)
class SheetSummary:
    """What one tab of a workbook contains."""

    name: str
    companies: int
    direct_links: int
    #: True when the sheet has a recognisable header, even with no data rows yet —
    #: that is the difference between an empty company list and a README tab.
    is_table: bool = False

    @property
    def usable(self) -> bool:
        return self.companies > 0

    @property
    def score(self) -> float:
        """Favour tabs that are mostly company careers pages.

        Ratio dominates raw count on purpose: an "All links (raw)" tab that mixes 300
        job-board searches with the same careers pages must not outscore the focused tab
        those pages came from.
        """
        if not self.companies:
            return 0.0
        return self.direct_links + 400 * (self.direct_links / self.companies)

    def describe(self) -> str:
        searches = self.companies - self.direct_links
        detail = f"{self.companies} rows"
        if searches:
            detail += f", {searches} job-board searches"
        return f"{self.name} ({detail})"


def _normalise(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _match_header(cell_text: str) -> str | None:
    text = _normalise(cell_text)
    if not text:
        return None
    for field, aliases in _ALIASES.items():
        for alias in aliases:
            if text == alias:
                return field
    for field, aliases in _ALIASES.items():
        for alias in aliases:
            if alias in text:
                return field
    return None


def _detect_header(
    rows: list[tuple[Any, ...]], scan_depth: int = 12
) -> tuple[int, dict[str, int]] | None:
    """Return (header_row_index, {field: column_index}), or None if this is not a table.

    Falls back to a URL-shaped-cell heuristic when there is no usable header at all.
    Returning None matters: a real workbook has a "READ ME" tab, and scanning it must
    report "nothing here" rather than blow up the import.
    """
    best: tuple[int, dict[str, int]] | None = None
    for idx, row in enumerate(rows[:scan_depth]):
        mapping: dict[str, int] = {}
        for col, cell in enumerate(row):
            field = _match_header(cell)
            if field and field not in mapping:
                mapping[field] = col
        if "careers_url" in mapping and "company" in mapping:
            return idx, mapping
        if mapping and (best is None or len(mapping) > len(best[1])):
            best = (idx, mapping)

    if best and "careers_url" in best[1]:
        return best

    # No header we recognise: infer from content.
    inferred = _infer_columns(rows)
    return (-1, inferred) if inferred else None


def _infer_columns(rows: list[tuple[Any, ...]]) -> dict[str, int]:
    """Pick the column that most often looks like a URL, and the widest text column."""
    url_hits: dict[int, int] = {}
    text_len: dict[int, int] = {}
    for row in rows[:60]:
        for col, cell in enumerate(row):
            text = str(cell or "").strip()
            if not text:
                continue
            if _extract_url(text):
                url_hits[col] = url_hits.get(col, 0) + 1
            else:
                text_len[col] = text_len.get(col, 0) + len(text)

    if not url_hits:
        return {}
    url_col = max(url_hits, key=lambda c: url_hits[c])
    candidates = {c: n for c, n in text_len.items() if c != url_col}
    company_col = max(candidates, key=lambda c: candidates[c]) if candidates else 0
    log.debug("No recognisable header row; inferred company=col%d url=col%d", company_col, url_col)
    return {"company": company_col, "careers_url": url_col}


def _parse_rows(rows: list[tuple[Any, ...]]) -> tuple[bool, list[CompanyInput]]:
    """(is_a_table, companies) for one sheet's cell grid."""
    if not rows:
        return False, []

    detected = _detect_header(rows)
    if detected is None:
        return False, []

    header_idx, mapping = detected
    company_col = mapping.get("company")
    url_col = mapping["careers_url"]
    location_col = mapping.get("location")
    notes_col = mapping.get("notes")

    out: list[CompanyInput] = []
    seen: set[tuple[str, str]] = set()
    skipped: list[int] = []

    for offset, row in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
        raw_url = str(row[url_col] or "").strip() if url_col < len(row) else ""
        if not raw_url:
            continue
        url = _extract_url(raw_url)
        if url is None:
            # Every sheet gets scanned, so a wrong guess on a prose tab would otherwise
            # emit hundreds of warnings. One summary line below is enough.
            skipped.append(offset)
            continue

        company = ""
        if company_col is not None and company_col < len(row):
            company = str(row[company_col] or "").strip()
        if not company:
            company = _company_from_url(url)

        key = (company.casefold(), url.casefold())
        if key in seen:
            continue
        seen.add(key)

        try:
            out.append(
                CompanyInput(
                    row_index=offset,
                    company=company,
                    location=_cell(row, location_col),
                    careers_url=url,
                    notes=_cell(row, notes_col),
                )
            )
        except ValueError as exc:  # pragma: no cover - defensive
            log.debug("Row %d skipped: %s", offset, exc)

    if skipped:
        log.debug("Skipped %d rows with no usable URL (first: row %d)", len(skipped), skipped[0])
    return True, out


def _sheet_rows(path: Path) -> dict[str, list[tuple[Any, ...]]]:
    if not path.exists():
        raise FileNotFoundError(
            f"Input workbook not found at {path}. "
            f"Run `jobpilot init` to create a template you can fill in."
        )
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        return {
            name: [tuple(r) for r in wb[name].iter_rows(values_only=True)]
            for name in wb.sheetnames
        }
    finally:
        wb.close()


def _summarise(name: str, parsed: tuple[bool, list[CompanyInput]]) -> SheetSummary:
    is_table, companies = parsed
    return SheetSummary(
        name=name,
        companies=len(companies),
        direct_links=sum(1 for c in companies if not _BOARD_SEARCH_RE.search(c.careers_url)),
        is_table=is_table,
    )


def list_sheets(path: Path) -> list[SheetSummary]:
    """Every sheet, with how many companies and direct careers links it holds.

    Real job-hunt workbooks have several tabs — a README, a list of postings, a list of
    company careers pages. This is what lets the dashboard show you which is which.
    """
    return [_summarise(name, _parse_rows(rows)) for name, rows in _sheet_rows(path).items()]


def pick_sheet(summaries: list[SheetSummary]) -> SheetSummary | None:
    """The tab most likely to be the company list.

    A table with no rows still beats no table at all — that is a company list you have
    not filled in yet, not a broken workbook.
    """
    with_rows = [s for s in summaries if s.usable]
    if with_rows:
        return max(with_rows, key=lambda s: s.score)
    empty_tables = [s for s in summaries if s.is_table]
    return empty_tables[0] if empty_tables else None


def read_companies(path: Path, sheet: str | None = None) -> list[CompanyInput]:
    """Parse the workbook into validated CompanyInput rows.

    With no sheet named, the tab that looks most like a list of company careers pages
    wins. Rows without a usable URL are skipped with a warning rather than raising — one
    bad row must not stop the batch.
    """
    sheets = _sheet_rows(path)

    if sheet is not None:
        if sheet not in sheets:
            raise ExcelFormatError(
                f"No sheet named {sheet!r}. This workbook has: {', '.join(sheets)}."
            )
        _, companies = _parse_rows(sheets[sheet])
        log.info("Read %d companies from %s[%s]", len(companies), path.name, sheet)
        return companies

    parsed = {name: _parse_rows(rows) for name, rows in sheets.items()}
    summaries = [_summarise(name, item) for name, item in parsed.items()]
    chosen = pick_sheet(summaries)
    if chosen is None:
        raise ExcelFormatError(
            "No sheet in this workbook has a company column and a careers-URL column. "
            f"Sheets checked: {', '.join(sheets)}. Expected headers like 'Company' and "
            "'Careers Page URL'."
        )

    if len(sheets) > 1:
        log.info(
            "Using sheet %r (%d companies); other sheets: %s",
            chosen.name,
            chosen.companies,
            ", ".join(f"{s.name}={s.companies}" for s in summaries if s.name != chosen.name),
        )
    log.info("Read %d companies from %s[%s]", chosen.companies, path.name, chosen.name)
    return parsed[chosen.name][1]


def _cell(row: tuple[Any, ...], col: int | None) -> str | None:
    if col is None or col >= len(row):
        return None
    text = str(row[col] or "").strip()
    return text or None


def _company_from_url(url: str) -> str:
    host = re.sub(r"^https?://", "", url).split("/")[0]
    host = host.removeprefix("www.")
    return host.split(".")[0].replace("-", " ").title() or host


def create_template(path: Path) -> Path:
    """Write a starter workbook: headers only.

    Deliberately no sample rows — a placeholder company would be imported and processed
    on the first run, and "why is Example Co in my dashboard" is a bad first impression.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Companies"

    headers = ["Company", "Location", "Careers Page URL", "Notes"]
    ws.append(headers)

    _style_header(ws, len(headers))
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 20
    ws.column_dimensions["C"].width = 55
    ws.column_dimensions["D"].width = 30
    wb.save(path)
    return path


def export_status(applications: list[Application], path: Path) -> Path:
    """Write the dashboard table to .xlsx (or .csv if the extension says so)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = [
        "Company",
        "Location",
        "Role Found",
        "Fit",
        "Status",
        "Channel",
        "Role URL",
        "Careers URL",
        "Screenshot",
        "Error",
        "Submitted At",
    ]
    rows = [
        [
            a.company,
            a.location or "",
            a.role_title or "",
            a.fit.value,
            a.status_label(),
            a.channel.value,
            a.role_url or "",
            a.careers_url,
            a.screenshot_path or "",
            a.error_message or "",
            a.submitted_at.isoformat() if a.submitted_at else "",
        ]
        for a in applications
    ]

    if path.suffix.lower() == ".csv":
        with path.open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh)
            writer.writerow(headers)
            writer.writerows(rows)
        return path

    wb = Workbook()
    ws = wb.active
    ws.title = "Applications"
    ws.append(headers)
    for row in rows:
        ws.append(row)
    _style_header(ws, len(headers))
    ws.freeze_panes = "A2"
    for col in range(1, len(headers) + 1):
        letter = get_column_letter(col)
        width = max((len(str(c.value or "")) for c in ws[letter]), default=10)
        ws.column_dimensions[letter].width = min(max(width + 2, 12), 60)
    wb.save(path)
    return path


def _style_header(ws: Any, ncols: int) -> None:
    fill = PatternFill("solid", fgColor="1F2937")
    for col in range(1, ncols + 1):
        cell = ws.cell(row=1, column=col)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill
        cell.alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 22
