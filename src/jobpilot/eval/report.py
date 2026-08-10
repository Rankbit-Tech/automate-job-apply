"""Render a scored run as markdown, ready to paste into the README.

One output format, not two. The terminal shows exactly what the README will show, so a
number can never be quoted from a prettier version of itself.

The skipped count is printed next to every headline figure on purpose: an agent that
answered 34 of 40 postings and scored 0.88 has not beaten a baseline that answered all 40
and scored 0.85, and a table that hides the 6 would say it had.
"""

from __future__ import annotations

from collections.abc import Sequence

from jobpilot.eval.harness import StrategyResult
from jobpilot.eval.metrics import EvalReport


def _num(value: float) -> str:
    return f"{value:.3f}"


def _cell(text: str) -> str:
    return text.replace("|", r"\|").replace("\n", " ").strip()


def _headline(results: Sequence[StrategyResult]) -> list[str]:
    lines = [
        "| Strategy | Scored | Coverage | Accuracy | Macro F1 |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r.name} | {len(r.predictions)}/{r.attempted} | {r.coverage:.0%} | "
            f"{_num(r.report.accuracy)} | {_num(r.report.macro_f1)} |"
        )
    return lines


def _per_class(report: EvalReport) -> list[str]:
    lines = [
        "| Label | Support | Predicted | Precision | Recall | F1 |",
        "|---|---|---|---|---|---|",
    ]
    for c in report.per_class:
        lines.append(
            f"| {c.label} | {c.support} | {c.predicted} | "
            f"{_num(c.precision)} | {_num(c.recall)} | {_num(c.f1)} |"
        )
    return lines


def _confusion(report: EvalReport) -> list[str]:
    header = " | ".join(report.labels)
    lines = [
        f"| actual \\ predicted | {header} |",
        "|---" * (len(report.labels) + 1) + "|",
    ]
    for actual in report.labels:
        counts = " | ".join(str(report.matrix[(actual, p)]) for p in report.labels)
        lines.append(f"| **{actual}** | {counts} |")
    return lines


def _mistakes(result: StrategyResult) -> list[str]:
    wrong = result.mistakes()
    if not wrong:
        return ["No misclassified samples."]

    lines = ["| Sample | Actual | Predicted | Reason |", "|---|---|---|---|"]
    lines.extend(
        f"| {_cell(p.sample_id)} | {p.actual} | {p.predicted} | {_cell(p.reason)} |" for p in wrong
    )
    return lines


def render_markdown(
    results: Sequence[StrategyResult],
    *,
    dataset: str | None = None,
) -> str:
    """Full comparison: headline, then per-class, confusion and errors per strategy."""
    if not results:
        return "## Classifier evaluation\n\nNo strategies were run.\n"

    out: list[str] = ["## Classifier evaluation", ""]
    if dataset:
        out += [f"Dataset: `{dataset}`", ""]

    out += _headline(results)

    for r in results:
        if r.skipped:
            out += [
                "",
                f"> `{r.name}` skipped {len(r.skipped)} sample(s) and they are excluded "
                f"from its score: {', '.join(r.skipped)}",
            ]

    for r in results:
        out += ["", f"### {r.name} — per class", ""]
        out += _per_class(r.report)
        out += ["", f"### {r.name} — confusion matrix", ""]
        out += _confusion(r.report)
        out += ["", f"### {r.name} — misclassified", ""]
        out += _mistakes(r)

    return "\n".join(out) + "\n"
