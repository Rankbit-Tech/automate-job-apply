"""Running each strategy over the labelled set and scoring what came back."""

from __future__ import annotations

from jobpilot.config import MatchingConfig
from jobpilot.eval.dataset import EvalSample
from jobpilot.eval.harness import KeywordStrategy, ResearchStrategy, run_strategy
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import CandidateProfile, FitLevel
from jobpilot.research.fake import FakeLLM

SOC_TEXT = "Monitor the SIEM around the clock and triage alerts raised by detection engineering."
DEVOPS_TEXT = "Own our Kubernetes estate, the CI pipelines, and the Terraform modules we ship."


def sample(ident: str, title: str, label: FitLevel, text: str) -> EvalSample:
    return EvalSample(
        id=ident, company="Acme", role_title=title, label=label, description=text, text=text
    )


SAMPLES = [
    sample("soc", "SOC Analyst", FitLevel.HIGH, SOC_TEXT),
    sample("devops", "DevOps Engineer", FitLevel.NONE, DEVOPS_TEXT),
]

PLAN = {"questions": ["What seniority is required?"]}


SOC_CLAIM = "Monitor the SIEM and triage alerts raised by detection engineering."
DEVOPS_CLAIM = "Owns the Kubernetes estate and the CI pipelines."


def verdict(fit: str, claim: str = SOC_CLAIM) -> dict[str, object]:
    """A verdict whose claim is genuinely grounded in the posting it is judging."""
    return {
        "fit": fit,
        "confidence": 0.8,
        "summary": "Decided.",
        "claims": [{"text": claim, "evidence_ids": ["e1"]}],
    }


async def test_the_keyword_strategy_scores_the_labelled_set() -> None:
    strategy = KeywordStrategy(RoleClassifier(MatchingConfig()))

    result = await run_strategy(strategy, SAMPLES)

    assert result.name == "keyword"
    assert result.report.total == 2
    assert result.report.accuracy == 1.0
    assert result.skipped == ()


async def test_predictions_keep_the_sample_id_for_error_analysis() -> None:
    strategy = KeywordStrategy(RoleClassifier(MatchingConfig()))

    result = await run_strategy(strategy, SAMPLES)

    assert {p.sample_id for p in result.predictions} == {"soc", "devops"}
    assert result.predictions[0].actual is FitLevel.HIGH
    assert result.predictions[0].reason  # the classifier explains itself


async def test_the_research_strategy_scores_the_same_set(profile: CandidateProfile) -> None:
    llm = FakeLLM([PLAN, verdict("high"), PLAN, verdict("none", DEVOPS_CLAIM)])

    result = await run_strategy(ResearchStrategy(llm, profile), SAMPLES)

    assert result.name == "research"
    assert result.report.total == 2
    assert result.report.accuracy == 1.0


async def test_a_degraded_sample_is_skipped_not_counted_as_wrong(
    profile: CandidateProfile,
) -> None:
    """An agent that could not answer must not be scored as if it answered badly."""
    ungrounded = {
        "fit": "high",
        "confidence": 0.9,
        "summary": "Sure.",
        "claims": [{"text": "They sponsor visas for everyone.", "evidence_ids": ["e1"]}],
    }
    # The second sample is scripted ungrounded twice: the agent reflects once before it
    # gives up, so a posting it cannot ground costs two assessment calls.
    llm = FakeLLM([PLAN, verdict("high"), PLAN, ungrounded, ungrounded])

    result = await run_strategy(ResearchStrategy(llm, profile), SAMPLES)

    assert result.skipped == ("devops",)
    assert result.report.total == 1
    assert result.coverage == 0.5


async def test_coverage_is_one_when_every_sample_was_judged() -> None:
    result = await run_strategy(KeywordStrategy(RoleClassifier(MatchingConfig())), SAMPLES)

    assert result.coverage == 1.0


async def test_an_empty_sample_list_yields_an_empty_report() -> None:
    result = await run_strategy(KeywordStrategy(RoleClassifier(MatchingConfig())), [])

    assert result.report.total == 0
    assert result.coverage == 0.0
