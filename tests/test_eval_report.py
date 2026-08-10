"""Rendering the score. The output is meant to be pasted into a README, so it is markdown."""

from __future__ import annotations

from jobpilot.eval.harness import Prediction, StrategyResult
from jobpilot.eval.metrics import score
from jobpilot.eval.report import render_markdown
from jobpilot.models import FitLevel

LABELS = (FitLevel.HIGH, FitLevel.STRETCH, FitLevel.NONE)


def result(name: str, pairs: list[tuple[str, FitLevel, FitLevel]], skipped: tuple[str, ...] = ()) -> StrategyResult:
    predictions = tuple(
        Prediction(sample_id=i, actual=a, predicted=p, reason="because") for i, a, p in pairs
    )
    return StrategyResult(
        name=name,
        predictions=predictions,
        report=score([(p.actual, p.predicted) for p in predictions], LABELS),
        skipped=skipped,
    )


PERFECT = result(
    "keyword",
    [("a", FitLevel.HIGH, FitLevel.HIGH), ("b", FitLevel.NONE, FitLevel.NONE)],
)
FLAWED = result(
    "research",
    [("a", FitLevel.HIGH, FitLevel.HIGH), ("b", FitLevel.NONE, FitLevel.HIGH)],
    skipped=("c",),
)


def test_the_headline_table_compares_every_strategy() -> None:
    out = render_markdown([PERFECT, FLAWED])

    assert "| keyword |" in out
    assert "| research |" in out
    assert "Macro F1" in out


def test_skipped_samples_are_named_never_silently_dropped() -> None:
    out = render_markdown([FLAWED])

    assert "skipped" in out.casefold()
    assert "c" in out
    assert "2/3" in out  # scored 2 of the 3 it was given


def test_per_class_rows_carry_precision_recall_and_f1() -> None:
    out = render_markdown([PERFECT])

    assert "Precision" in out
    assert "Recall" in out
    assert "| high |" in out


def test_the_confusion_matrix_is_rendered() -> None:
    out = render_markdown([PERFECT])

    assert "confusion" in out.casefold()


def test_misclassified_samples_are_listed_for_error_analysis() -> None:
    out = render_markdown([FLAWED])

    assert "misclassified" in out.casefold()
    assert "| b |" in out


def test_a_perfect_run_says_so_instead_of_an_empty_table() -> None:
    out = render_markdown([PERFECT])

    assert "no misclassified" in out.casefold()


def test_numbers_are_rounded_for_reading() -> None:
    thirds = result(
        "keyword",
        [
            ("a", FitLevel.HIGH, FitLevel.HIGH),
            ("b", FitLevel.HIGH, FitLevel.NONE),
            ("c", FitLevel.HIGH, FitLevel.NONE),
        ],
    )

    out = render_markdown([thirds])

    assert "0.333" in out
    assert "0.3333333" not in out


def test_no_results_renders_a_readable_notice() -> None:
    out = render_markdown([])

    assert out.strip()
    assert "no " in out.casefold()
