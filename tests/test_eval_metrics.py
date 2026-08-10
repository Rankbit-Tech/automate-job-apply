"""Scoring. Every number the README ever quotes comes out of this file."""

from __future__ import annotations

import pytest

from jobpilot.eval.metrics import score
from jobpilot.models import FitLevel

LABELS = (FitLevel.HIGH, FitLevel.STRETCH, FitLevel.NONE)


def test_perfect_predictions_score_one() -> None:
    pairs = [(FitLevel.HIGH, FitLevel.HIGH), (FitLevel.NONE, FitLevel.NONE)]

    report = score(pairs, LABELS)

    assert report.accuracy == 1.0
    assert report.macro_f1 == 1.0
    assert all(c.f1 == 1.0 for c in report.per_class if c.support)


def test_a_worked_example_matches_hand_calculation() -> None:
    pairs = [
        (FitLevel.HIGH, FitLevel.HIGH),
        (FitLevel.HIGH, FitLevel.HIGH),
        (FitLevel.HIGH, FitLevel.STRETCH),
        (FitLevel.STRETCH, FitLevel.STRETCH),
        (FitLevel.STRETCH, FitLevel.NONE),
        (FitLevel.NONE, FitLevel.NONE),
        (FitLevel.NONE, FitLevel.NONE),
        (FitLevel.NONE, FitLevel.HIGH),
    ]

    report = score(pairs, LABELS)
    by_label = {c.label: c for c in report.per_class}

    assert report.total == 8
    assert report.accuracy == pytest.approx(0.625)
    assert by_label["high"].precision == pytest.approx(2 / 3)
    assert by_label["high"].recall == pytest.approx(2 / 3)
    assert by_label["stretch"].precision == pytest.approx(0.5)
    assert by_label["stretch"].recall == pytest.approx(0.5)
    assert by_label["none"].f1 == pytest.approx(2 / 3)
    assert report.macro_f1 == pytest.approx((2 / 3 + 0.5 + 2 / 3) / 3)


def test_a_class_that_is_never_predicted_scores_zero_not_nan() -> None:
    """The failure mode that silently produces a beautiful, meaningless table."""
    pairs = [(FitLevel.HIGH, FitLevel.NONE), (FitLevel.HIGH, FitLevel.NONE)]

    report = score(pairs, LABELS)
    high = next(c for c in report.per_class if c.label == "high")

    assert high.support == 2
    assert high.precision == 0.0
    assert high.recall == 0.0
    assert high.f1 == 0.0


def test_the_confusion_matrix_counts_every_pair() -> None:
    pairs = [
        (FitLevel.HIGH, FitLevel.STRETCH),
        (FitLevel.HIGH, FitLevel.STRETCH),
        (FitLevel.NONE, FitLevel.NONE),
    ]

    report = score(pairs, LABELS)

    assert report.matrix[("high", "stretch")] == 2
    assert report.matrix[("none", "none")] == 1
    assert report.matrix[("high", "high")] == 0
    assert sum(report.matrix.values()) == 3


def test_an_empty_dataset_scores_zero_without_dividing_by_zero() -> None:
    report = score([], LABELS)

    assert report.total == 0
    assert report.accuracy == 0.0
    assert report.macro_f1 == 0.0


def test_a_label_outside_the_schema_is_rejected() -> None:
    """A typo in a hand-labelled dataset must fail loudly, not skew the score."""
    with pytest.raises(ValueError, match="unknown label"):
        score([("high", "brilliant")], LABELS)


def test_macro_f1_ignores_classes_with_no_examples_and_no_predictions() -> None:
    """A label nobody used in either column should not drag the average to zero."""
    pairs = [(FitLevel.HIGH, FitLevel.HIGH), (FitLevel.STRETCH, FitLevel.STRETCH)]

    report = score(pairs, LABELS)

    assert report.macro_f1 == pytest.approx(1.0)
