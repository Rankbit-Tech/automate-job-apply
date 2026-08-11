"""Measuring how much of a form JobPilot actually fills, per ATS.

Published comparisons put Simplify at roughly 90% on Greenhouse and Lever, ~80% on Ashby
and ~70% on Workday. Those are somebody else's numbers about somebody else's tool. This
measures ours, so the README can state a figure that came from a run rather than a hope.

The arithmetic is here and tested; the data has to come from real fills — see
`jobpilot coverage`.
"""

from __future__ import annotations

from jobpilot.eval.coverage import CoverageReport, FillRecord, coverage_by_ats


def record(
    ats: str,
    *,
    filled: int,
    total: int,
    unfilled: list[str] | None = None,
    submitted: bool = True,
) -> FillRecord:
    return FillRecord(
        ats=ats,
        company="Acme",
        fields_filled=filled,
        fields_total=total,
        unfilled_required=unfilled or [],
        reached_submittable=submitted,
    )


def test_one_perfect_form_is_full_coverage() -> None:
    report = coverage_by_ats([record("greenhouse", filled=12, total=12)])

    assert report.by_ats["greenhouse"].field_coverage == 1.0


def test_coverage_is_fields_filled_over_fields_seen() -> None:
    report = coverage_by_ats(
        [record("greenhouse", filled=9, total=12), record("greenhouse", filled=11, total=12)]
    )

    assert report.by_ats["greenhouse"].field_coverage == 20 / 24


def test_each_ats_is_measured_separately() -> None:
    report = coverage_by_ats(
        [record("greenhouse", filled=10, total=10), record("workday", filled=4, total=10)]
    )

    assert report.by_ats["greenhouse"].field_coverage == 1.0
    assert report.by_ats["workday"].field_coverage == 0.4


def test_the_submittable_rate_is_tracked_separately_from_fields() -> None:
    """Filling 90% of fields and missing the one required box is a failure, not a 90%."""
    report = coverage_by_ats(
        [
            record("workday", filled=9, total=10, submitted=False, unfilled=["Notice"]),
            record("workday", filled=10, total=10, submitted=True),
        ]
    )

    workday = report.by_ats["workday"]
    assert workday.field_coverage == 19 / 20
    assert workday.submittable_rate == 0.5


def test_the_fields_that_block_submission_are_counted() -> None:
    """These are the actionable output: each is a screening answer you could add."""
    report = coverage_by_ats(
        [
            record("greenhouse", filled=8, total=10, unfilled=["Notice period", "Sponsorship"]),
            record("lever", filled=9, total=10, unfilled=["Notice period"]),
        ]
    )

    assert report.blocking_fields["notice period"] == 2
    assert report.blocking_fields["sponsorship"] == 1


def test_blocking_fields_are_matched_case_insensitively() -> None:
    report = coverage_by_ats(
        [
            record("greenhouse", filled=1, total=2, unfilled=["Notice Period"]),
            record("lever", filled=1, total=2, unfilled=["notice period"]),
        ]
    )

    assert report.blocking_fields["notice period"] == 2


def test_an_ats_with_no_fields_seen_scores_zero_not_a_crash() -> None:
    report = coverage_by_ats([record("workday", filled=0, total=0, submitted=False)])

    assert report.by_ats["workday"].field_coverage == 0.0


def test_the_sample_size_is_reported_because_three_forms_prove_nothing() -> None:
    report = coverage_by_ats([record("greenhouse", filled=1, total=1) for _ in range(3)])

    assert report.by_ats["greenhouse"].forms == 3


def test_an_empty_run_is_an_empty_report() -> None:
    report = coverage_by_ats([])

    assert report.by_ats == {}
    assert "no fills" in report.as_markdown().casefold()


def test_the_markdown_names_each_ats_with_its_numbers() -> None:
    report = coverage_by_ats(
        [record("greenhouse", filled=9, total=10), record("workday", filled=5, total=10)]
    )

    markdown = report.as_markdown()
    assert "greenhouse" in markdown
    assert "90" in markdown
    assert "workday" in markdown


def test_the_markdown_warns_when_the_sample_is_too_small_to_quote() -> None:
    """A 100% from two forms is not a 100%."""
    report = coverage_by_ats([record("ashby", filled=5, total=5)])

    assert "too few" in report.as_markdown().casefold()


def test_a_large_enough_sample_is_not_warned_about() -> None:
    report = coverage_by_ats([record("greenhouse", filled=9, total=10) for _ in range(12)])

    assert "too few" not in report.as_markdown().casefold()


def test_the_report_is_a_coverage_report() -> None:
    assert isinstance(coverage_by_ats([]), CoverageReport)
