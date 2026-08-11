"""A ceiling on model calls for one run.

Gemini's free tier is counted per day, not per run, so a single large batch can spend the
whole allowance and leave every later run that day degraded. This wrapper refuses calls
past the cap **locally**, before the request leaves the machine — a request that is sent
has already been counted against the quota, so refusing after the fact would save nothing.

`BudgetExhausted` is an `LLMError` on purpose. The agent already turns those into a
degraded dossier and carries on filling forms, so hitting the cap costs research on the
remaining rows and nothing else.
"""

from __future__ import annotations

from typing import Any

from jobpilot.research.ports import LLMError, LLMPort, Usage


class BudgetExhausted(LLMError):
    """The run has used its allowance of model calls."""


class CallBudget:
    """Wraps a driver and stops asking once `limit` calls have been made."""

    def __init__(self, inner: LLMPort, *, limit: int | None) -> None:
        self._inner = inner
        self._limit = limit
        self.spent = 0
        self.name = getattr(inner, "name", "unknown")
        self.usage = Usage()

    @property
    def remaining(self) -> float:
        if self._limit is None:
            return float("inf")
        return max(0, self._limit - self.spent)

    async def structured(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        if self.remaining <= 0:
            raise BudgetExhausted(
                f"this run has used its {self._limit} model call(s); "
                f"raise research.max_calls_per_run to allow more"
            )

        self.spent += 1
        self.usage.add(input_tokens=len(prompt) // 4)
        return await self._inner.structured(prompt, schema)
