"""Discovery results out, in the exact shape the importer already reads.

The headers match `io_.excel.create_template` on purpose. Discovery is a new front door to
the same house — nothing downstream of `jobpilot import` needs to know it exists.

The URL written is the posting itself, not the company careers page. That is supported: the
README already tells users to put a direct Greenhouse/Lever link in the workbook when a
marketing page hides the list.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from openpyxl import Workbook

from jobpilot.models import ApplyRoute, CompanyInput
from jobpilot.sourcing.discover import ScoredPosting

HEADERS = ["Company", "Location", "Careers Page URL", "Notes"]


def _note(item: ScoredPosting) -> str:
    note = f"{item.fit} · {item.reason} · via {item.posting.source}/{item.posting.board}"
    if item.posting.apply_route is ApplyRoute.PLATFORM:
        # Say so plainly. JobPilot cannot fill a form hosted behind someone else's login,
        # and a row that silently fails is worse than one that tells you it is yours to do.
        note += f" · apply on {item.posting.source} yourself"
    return note


def write_workbook(scored: Sequence[ScoredPosting], path: Path) -> Path:
    """Write a workbook `jobpilot import` can read unchanged."""
    path.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Companies"
    sheet.append(HEADERS)

    for item in scored:
        sheet.append(
            [
                item.posting.company,
                item.posting.location,
                item.posting.application_url,
                _note(item),
            ]
        )

    sheet.freeze_panes = "A2"
    for column, width in zip("ABCD", (32, 24, 60, 48), strict=True):
        sheet.column_dimensions[column].width = width
    workbook.save(path)
    return path


def to_company_inputs(scored: Sequence[ScoredPosting]) -> list[CompanyInput]:
    """Rows for the repository, for `--import` which skips the workbook entirely."""
    return [
        CompanyInput(
            row_index=index,
            company=item.posting.company,
            location=item.posting.location or None,
            careers_url=item.posting.application_url,
            notes=_note(item),
        )
        for index, item in enumerate(scored, start=1)
    ]
