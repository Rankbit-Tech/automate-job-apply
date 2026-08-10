"""What happens when the keyword classifier and the research agent disagree."""

from __future__ import annotations

from jobpilot.models import Claim, Evidence, FitLevel, FitVerdict, ResearchDossier
from jobpilot.pipeline.reconcile import Agreement, reconcile


def dossier(
    fit: FitLevel,
    confidence: float = 0.8,
    *,
    degraded: bool = False,
    reason: str | None = None,
    grounded: bool = True,
) -> ResearchDossier:
    claims = [Claim(text="Cited.", evidence_ids=["e1"])] if grounded else []
    return ResearchDossier(
        company="Acme",
        role_title="SOC Analyst",
        evidence=[Evidence(id="e1", url="https://acme.test", snippet="Cited.")],
        verdict=FitVerdict(fit=fit, confidence=confidence, summary="Because.", claims=claims),
        degraded=degraded,
        degraded_reason=reason,
    )


def test_without_research_the_keyword_verdict_stands_alone() -> None:
    result = reconcile(FitLevel.HIGH, None)

    assert result.fit is FitLevel.HIGH
    assert result.agreement is Agreement.UNAVAILABLE
    assert not result.needs_review


def test_a_degraded_dossier_explains_itself_without_raising_a_flag() -> None:
    result = reconcile(FitLevel.HIGH, dossier(FitLevel.NONE, degraded=True, reason="rate limited"))

    assert result.agreement is Agreement.UNAVAILABLE
    assert not result.needs_review
    assert "rate limited" in result.note


def test_an_ungrounded_verdict_carries_no_weight() -> None:
    result = reconcile(FitLevel.HIGH, dossier(FitLevel.NONE, grounded=False))

    assert result.agreement is Agreement.UNAVAILABLE
    assert not result.needs_review


def test_agreement_is_recorded_with_the_confidence() -> None:
    result = reconcile(FitLevel.HIGH, dossier(FitLevel.HIGH, 0.9))

    assert result.agreement is Agreement.AGREE
    assert not result.needs_review
    assert "0.9" in result.note


def test_disagreement_raises_a_review_flag_naming_both_sides() -> None:
    result = reconcile(FitLevel.HIGH, dossier(FitLevel.NONE, 0.85))

    assert result.agreement is Agreement.DISAGREE
    assert result.needs_review
    assert "high" in result.note
    assert "none" in result.note


def test_the_keyword_classifier_always_decides_what_the_pipeline_acts_on() -> None:
    """The agent advises. It has not earned a veto, and must not silently acquire one."""
    for keyword_fit in (FitLevel.HIGH, FitLevel.STRETCH):
        for research_fit in (FitLevel.HIGH, FitLevel.STRETCH, FitLevel.NONE):
            result = reconcile(keyword_fit, dossier(research_fit, 0.99))

            assert result.fit is keyword_fit


def test_a_low_confidence_disagreement_is_not_worth_interrupting_you_for() -> None:
    result = reconcile(FitLevel.HIGH, dossier(FitLevel.NONE, 0.2))

    assert result.agreement is Agreement.UNAVAILABLE
    assert not result.needs_review
    assert "confidence" in result.note


def test_confidence_exactly_at_the_threshold_counts() -> None:
    result = reconcile(FitLevel.HIGH, dossier(FitLevel.NONE, 0.5), min_confidence=0.5)

    assert result.agreement is Agreement.DISAGREE
    assert result.needs_review
