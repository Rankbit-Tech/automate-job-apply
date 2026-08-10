"""Combine the keyword classifier's verdict with the research agent's.

The rule this file enforces, and the reason it is a separate testable function rather
than three lines inside the runner:

    **The research agent advises. It does not decide.**

`reconcile` never returns a fit the keyword classifier did not produce. An LLM that has
not been measured against a labelled set has not earned the power to suppress an
application, and a downgrade you never see is indistinguishable from a bug. When the two
disagree, the pipeline proceeds exactly as it always did and raises a flag for the human
instead.

Give the agent a veto only after `jobpilot eval` says it deserves one — and then change
this file deliberately, with the numbers in the commit message.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from jobpilot.models import FitLevel, ResearchDossier

#: Below this, a verdict is too uncertain to be worth interrupting anyone about.
DEFAULT_MIN_CONFIDENCE = 0.5


class Agreement(StrEnum):
    AGREE = "agree"
    DISAGREE = "disagree"
    #: Research was off, degraded, ungrounded, or too unsure to count.
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class Reconciliation:
    fit: FitLevel  # what the pipeline acts on — always the keyword classifier's
    agreement: Agreement
    needs_review: bool
    note: str


def reconcile(
    keyword_fit: FitLevel,
    dossier: ResearchDossier | None,
    *,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> Reconciliation:
    """Decide what to tell the human, never what to tell the pipeline."""

    def unavailable(note: str) -> Reconciliation:
        return Reconciliation(keyword_fit, Agreement.UNAVAILABLE, False, note)

    if dossier is None:
        return unavailable("")

    if dossier.degraded:
        return unavailable(f"Research was incomplete: {dossier.degraded_reason}")

    verdict = dossier.verdict
    if verdict is None or not verdict.is_grounded:
        return unavailable("Research produced no verdict grounded in the posting.")

    confidence = verdict.confidence
    if confidence < min_confidence:
        return unavailable(
            f"Research reached {verdict.fit} but at confidence {confidence:.2f}, "
            f"below the {min_confidence:.2f} threshold — not counted."
        )

    if verdict.fit is keyword_fit:
        return Reconciliation(
            fit=keyword_fit,
            agreement=Agreement.AGREE,
            needs_review=False,
            note=f"Research agrees this is a {keyword_fit} fit (confidence {confidence:.2f}).",
        )

    return Reconciliation(
        fit=keyword_fit,
        agreement=Agreement.DISAGREE,
        needs_review=True,
        note=(
            f"Keywords say {keyword_fit}, research says {verdict.fit} "
            f"(confidence {confidence:.2f}) — worth reading before you confirm."
        ),
    )
