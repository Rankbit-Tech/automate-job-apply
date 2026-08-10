"""Run one strategy over the labelled set and score what it returned.

A strategy that cannot judge a sample returns None, and the sample is *skipped* rather
than scored as a wrong answer — an agent that ran out of quota did not get the answer
wrong, it never answered. Skipping is only honest if it is visible, so every result
carries `skipped` and `coverage`, and the report prints both next to the F1.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from jobpilot.eval.dataset import EvalSample
from jobpilot.eval.metrics import EvalReport, score
from jobpilot.matching.classifier import RoleClassifier
from jobpilot.models import CandidateProfile, FitLevel
from jobpilot.research.agent import ResearchAgent
from jobpilot.research.citations import DEFAULT_MIN_SUPPORT
from jobpilot.research.fake import FakeFetcher
from jobpilot.research.planner import DEFAULT_MAX_QUESTIONS
from jobpilot.research.ports import LLMPort

DEFAULT_LABELS: tuple[FitLevel, ...] = (FitLevel.HIGH, FitLevel.STRETCH, FitLevel.NONE)


@dataclass(frozen=True, slots=True)
class Prediction:
    sample_id: str
    actual: FitLevel
    predicted: FitLevel
    reason: str = ""
    confidence: float = 1.0


@dataclass(frozen=True, slots=True)
class StrategyResult:
    name: str
    predictions: tuple[Prediction, ...]
    report: EvalReport
    skipped: tuple[str, ...] = ()

    @property
    def attempted(self) -> int:
        return len(self.predictions) + len(self.skipped)

    @property
    def coverage(self) -> float:
        """Share of the labelled set this strategy actually produced an answer for."""
        return len(self.predictions) / self.attempted if self.attempted else 0.0

    def mistakes(self) -> list[Prediction]:
        """The rows worth reading. Error analysis is the point of running this."""
        return [p for p in self.predictions if p.actual is not p.predicted]


class Strategy(Protocol):
    name: str

    async def predict(self, sample: EvalSample) -> Prediction | None: ...


class KeywordStrategy:
    """The existing deterministic classifier — the baseline the agent has to beat."""

    def __init__(self, classifier: RoleClassifier) -> None:
        self.classifier = classifier
        self.name = "keyword"

    async def predict(self, sample: EvalSample) -> Prediction | None:
        result = self.classifier.classify(sample.role_title, sample.text)
        return Prediction(
            sample_id=sample.id,
            actual=sample.label,
            predicted=result.fit,
            reason=result.reason,
        )


class ResearchStrategy:
    """The agent, fed each posting as if it had been retrieved from a page."""

    def __init__(
        self,
        llm: LLMPort,
        profile: CandidateProfile,
        *,
        max_questions: int = DEFAULT_MAX_QUESTIONS,
        min_support: float = DEFAULT_MIN_SUPPORT,
    ) -> None:
        self.llm = llm
        self.profile = profile
        self.max_questions = max_questions
        self.min_support = min_support
        self.name = "research"

    async def predict(self, sample: EvalSample) -> Prediction | None:
        url = f"eval://{sample.id}"
        agent = ResearchAgent(
            self.llm,
            FakeFetcher({url: sample.text}),
            max_questions=self.max_questions,
            min_support=self.min_support,
        )

        dossier = await agent.research(
            company=sample.company,
            role_title=sample.role_title,
            role_url=url,
            profile=self.profile,
        )

        if dossier.verdict is None or not dossier.is_usable:
            return None  # no answer is not a wrong answer — the caller records the skip

        return Prediction(
            sample_id=sample.id,
            actual=sample.label,
            predicted=dossier.verdict.fit,
            reason=dossier.verdict.summary,
            confidence=dossier.verdict.confidence,
        )


async def run_strategy(
    strategy: Strategy,
    samples: Sequence[EvalSample],
    labels: Sequence[FitLevel] = DEFAULT_LABELS,
) -> StrategyResult:
    """Predict every sample, then score the ones that got an answer."""
    predictions: list[Prediction] = []
    skipped: list[str] = []

    for sample in samples:
        prediction = await strategy.predict(sample)
        if prediction is None:
            skipped.append(sample.id)
        else:
            predictions.append(prediction)

    return StrategyResult(
        name=strategy.name,
        predictions=tuple(predictions),
        report=score([(p.actual, p.predicted) for p in predictions], labels),
        skipped=tuple(skipped),
    )
