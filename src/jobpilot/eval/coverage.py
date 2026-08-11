"""How much of a form JobPilot actually fills, measured per ATS.

Published comparisons put Simplify at roughly 90% on Greenhouse and Lever, ~80% on Ashby
and ~70% on Workday. Those are somebody else's numbers about somebody else's tool. This
produces ours, from real fills, so the README can state a figure that came from a run.

Two measures, kept apart on purpose. **Field coverage** is how much of each form got
typed into. **Submittable rate** is how often the whole form came out ready to send.
Ninety percent of fields with the one required box missed is a failed application, not a
ninety — averaging them together would hide exactly the case that matters.

The third output is the useful one: which required fields blocked submission, and how
often. Every entry there is a screening answer you could add to your profile once and stop
losing forms to.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from jobpilot.models import Application

#: Below this many forms, a percentage is an anecdote wearing a decimal point.
MIN_SAMPLE = 10


@dataclass(frozen=True, slots=True)
class FillRecord:
    """One form JobPilot attempted."""

    ats: str
    company: str
    fields_filled: int
    fields_total: int
    unfilled_required: list[str] = field(default_factory=list)
    reached_submittable: bool = False


@dataclass(slots=True)
class AtsCoverage:
    ats: str
    forms: int = 0
    filled: int = 0
    seen: int = 0
    submittable: int = 0

    @property
    def field_coverage(self) -> float:
        return self.filled / self.seen if self.seen else 0.0

    @property
    def submittable_rate(self) -> float:
        return self.submittable / self.forms if self.forms else 0.0


@dataclass(slots=True)
class CoverageReport:
    by_ats: dict[str, AtsCoverage] = field(default_factory=dict)
    blocking_fields: Counter[str] = field(default_factory=Counter)

    def as_markdown(self) -> str:
        if not self.by_ats:
            return "No fills recorded yet — run `jobpilot run`, then `jobpilot coverage`.\n"

        lines = [
            "| ATS | Forms | Field coverage | Submittable |",
            "|---|---|---|---|",
        ]
        for name in sorted(self.by_ats):
            row = self.by_ats[name]
            note = "  *(too few to quote)*" if row.forms < MIN_SAMPLE else ""
            lines.append(
                f"| {name} | {row.forms}{note} | {row.field_coverage:.0%} | "
                f"{row.submittable_rate:.0%} |"
            )

        if self.blocking_fields:
            lines += ["", "**Fields that blocked submission**", ""]
            lines += [
                f"- {name} — {count} form(s)"
                for name, count in self.blocking_fields.most_common(10)
            ]
            lines += [
                "",
                "Each of these is a screening answer you can add to your profile once.",
            ]

        return "\n".join(lines) + "\n"


def coverage_by_ats(records: Iterable[FillRecord]) -> CoverageReport:
    """Aggregate real fills into per-ATS coverage."""
    report = CoverageReport()

    for entry in records:
        row = report.by_ats.setdefault(entry.ats, AtsCoverage(ats=entry.ats))
        row.forms += 1
        row.filled += entry.fields_filled
        row.seen += entry.fields_total
        row.submittable += 1 if entry.reached_submittable else 0

        for name in entry.unfilled_required:
            cleaned = " ".join(name.casefold().split())
            if cleaned:
                report.blocking_fields[cleaned] += 1

    return report


def records_from(applications: Sequence[Application]) -> list[FillRecord]:
    """Every row that actually reached a form, as a measurable record.

    Rows blocked before the form — CAPTCHA, login, a dead link — are excluded. They say
    nothing about how well the filler fills, and counting them as zeros would make the
    number a measure of the internet rather than of this tool.
    """
    found: list[FillRecord] = []
    for application in applications:
        plan = application.fill_plan
        if plan is None or not plan.actions:
            continue
        found.append(
            FillRecord(
                ats=plan.ats or "generic",
                company=application.company,
                fields_filled=sum(1 for a in plan.actions if a.applied),
                fields_total=len(plan.actions),
                unfilled_required=list(plan.unfilled_required),
                reached_submittable=plan.is_submittable,
            )
        )
    return found
