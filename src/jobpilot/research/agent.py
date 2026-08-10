"""Plan, harvest, assess — the whole research pass for one opening.

The contract this file exists to keep: **research is optional**. No missing API key, no
exhausted free-tier quota, and no unreachable careers page may stop JobPilot from filling
forms. Every LLM failure becomes a degraded dossier the caller can ignore; only genuine
programming errors are allowed to propagate.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from jobpilot.models import CandidateProfile, RejectedClaim, ResearchDossier
from jobpilot.research.citations import DEFAULT_MIN_SUPPORT
from jobpilot.research.harvester import DEFAULT_MAX_SNIPPETS, harvest
from jobpilot.research.planner import DEFAULT_MAX_QUESTIONS, plan_questions
from jobpilot.research.ports import FetchPort, LLMError, LLMPort, Usage
from jobpilot.research.prompts import PROMPT_VERSION
from jobpilot.research.verdict import assess

log = logging.getLogger(__name__)

NO_EVIDENCE = "no evidence retrieved"
UNGROUNDED = "verdict was not grounded in the evidence"


class _CountingLLM:
    """Counts the calls one research pass made, whatever the driver reports."""

    def __init__(self, inner: LLMPort) -> None:
        self._inner = inner
        self.name = getattr(inner, "name", "unknown")
        self.usage = Usage()

    async def structured(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        self.usage.add(input_tokens=len(prompt) // 4)
        return await self._inner.structured(prompt, schema)


class ResearchAgent:
    """One opening in, one dossier out. Never raises on an LLM or network failure."""

    def __init__(
        self,
        llm: LLMPort,
        fetcher: FetchPort,
        *,
        max_questions: int = DEFAULT_MAX_QUESTIONS,
        max_snippets: int = DEFAULT_MAX_SNIPPETS,
        min_support: float = DEFAULT_MIN_SUPPORT,
    ) -> None:
        self.llm = llm
        self.fetcher = fetcher
        self.max_questions = max_questions
        self.max_snippets = max_snippets
        self.min_support = min_support

    async def research(
        self,
        *,
        company: str,
        role_title: str,
        profile: CandidateProfile,
        role_url: str | None = None,
        extra_urls: Sequence[str] = (),
    ) -> ResearchDossier:
        counting = _CountingLLM(self.llm)
        dossier = ResearchDossier(
            company=company,
            role_title=role_title,
            role_url=role_url,
            model=counting.name,
            prompt_version=PROMPT_VERSION,
        )

        try:
            dossier.questions = await plan_questions(
                counting,
                company=company,
                role_title=role_title,
                profile=profile,
                max_questions=self.max_questions,
            )
        except LLMError as exc:
            return self._degrade(dossier, counting, f"planning failed: {exc}")

        urls = [u for u in (role_url, *extra_urls) if u]
        dossier.evidence = await harvest(self.fetcher, urls, max_snippets=self.max_snippets)
        if not dossier.evidence:
            return self._degrade(dossier, counting, NO_EVIDENCE)

        try:
            assessment = await assess(
                counting,
                company=company,
                role_title=role_title,
                profile=profile,
                questions=dossier.questions,
                evidence=dossier.evidence,
                min_support=self.min_support,
            )
        except LLMError as exc:
            return self._degrade(dossier, counting, f"assessment failed: {exc}")

        dossier.verdict = assessment.verdict
        dossier.rejected_claims = [
            RejectedClaim(text=r.claim, reason=r.reason) for r in assessment.rejected
        ]
        dossier.llm_calls = counting.usage.calls

        if not assessment.is_grounded:
            dossier.degraded = True
            dossier.degraded_reason = UNGROUNDED
            log.info("research: %s / %s — %s", company, role_title, UNGROUNDED)

        return dossier

    @staticmethod
    def _degrade(dossier: ResearchDossier, counting: _CountingLLM, reason: str) -> ResearchDossier:
        dossier.degraded = True
        dossier.degraded_reason = reason
        dossier.llm_calls = counting.usage.calls
        log.info("research: %s / %s degraded — %s", dossier.company, dossier.role_title, reason)
        return dossier
