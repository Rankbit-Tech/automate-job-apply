"""Confusion matrix, precision, recall, F1 — pure functions over (actual, predicted).

Deliberately dependency-free. Every number this project publishes about its own accuracy
comes from here, so it must be readable end to end by anyone checking the claim.

Two decisions worth stating:

* A ratio with a zero denominator is 0.0, never NaN and never a crash. A class the model
  never predicts scores zero, which is the truth; NaN would quietly vanish from an average
  and make a broken run look excellent.
* Macro F1 averages only the classes that appear in the data — as a true label, a
  prediction, or both. A label nobody used is not a failure to average in.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


@dataclass(frozen=True, slots=True)
class ClassMetrics:
    label: str
    support: int  # how many samples truly are this class
    predicted: int  # how many samples were called this class
    true_positives: int
    precision: float
    recall: float
    f1: float

    @property
    def is_present(self) -> bool:
        """False only for a label that appears in neither column."""
        return bool(self.support or self.predicted)


@dataclass(frozen=True, slots=True)
class EvalReport:
    labels: tuple[str, ...]
    matrix: dict[tuple[str, str], int]  # (actual, predicted) -> count
    per_class: tuple[ClassMetrics, ...]
    accuracy: float
    macro_f1: float
    total: int

    def metrics_for(self, label: str) -> ClassMetrics:
        return next(c for c in self.per_class if c.label == label)


def score(
    pairs: Iterable[tuple[str, str]],
    labels: Sequence[str],
) -> EvalReport:
    """Score (actual, predicted) pairs against a closed set of labels.

    Raises ValueError on any label outside `labels` — a typo in a hand-written dataset
    should stop the run, not silently skew the result.
    """
    names = tuple(str(label) for label in labels)
    known = set(names)

    matrix = {(actual, predicted): 0 for actual in names for predicted in names}
    correct = 0

    for raw_actual, raw_predicted in pairs:
        actual, predicted = str(raw_actual), str(raw_predicted)
        for value in (actual, predicted):
            if value not in known:
                raise ValueError(f"unknown label {value!r}; expected one of {', '.join(names)}")
        matrix[(actual, predicted)] += 1
        if actual == predicted:
            correct += 1

    total = sum(matrix.values())

    per_class: list[ClassMetrics] = []
    for name in names:
        support = sum(matrix[(name, other)] for other in names)
        predicted_count = sum(matrix[(other, name)] for other in names)
        true_positives = matrix[(name, name)]

        precision = _ratio(true_positives, predicted_count)
        recall = _ratio(true_positives, support)
        per_class.append(
            ClassMetrics(
                label=name,
                support=support,
                predicted=predicted_count,
                true_positives=true_positives,
                precision=precision,
                recall=recall,
                f1=_ratio(2 * precision * recall, precision + recall),
            )
        )

    present = [c.f1 for c in per_class if c.is_present]

    return EvalReport(
        labels=names,
        matrix=matrix,
        per_class=tuple(per_class),
        accuracy=_ratio(correct, total),
        macro_f1=_ratio(sum(present), len(present)),
        total=total,
    )
