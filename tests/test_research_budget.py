"""A cap on model calls, so one long run cannot burn a day's free-tier quota.

Gemini's free tier is counted per day, not per run. A 90-company run at two calls each is
180 requests — enough to exhaust the allowance and leave the rest of the day's runs
degraded. The guard stops asking once the cap is reached; it never stops the pipeline.
"""

from __future__ import annotations

import pytest

from jobpilot.research.budget import BudgetExhausted, CallBudget
from jobpilot.research.fake import FakeLLM


def test_calls_pass_through_while_budget_remains() -> None:
    llm = CallBudget(FakeLLM([{"ok": 1}, {"ok": 2}]), limit=2)

    assert llm.remaining == 2


async def test_it_forwards_the_call_and_the_answer() -> None:
    inner = FakeLLM([{"questions": ["why?"]}])
    llm = CallBudget(inner, limit=5)

    assert await llm.structured("prompt", {}) == {"questions": ["why?"]}
    assert inner.prompts == ["prompt"]


async def test_the_budget_falls_as_calls_are_made() -> None:
    llm = CallBudget(FakeLLM([{"a": 1}, {"b": 2}]), limit=5)

    await llm.structured("one", {})
    await llm.structured("two", {})

    assert llm.remaining == 3
    assert llm.spent == 2


async def test_the_call_past_the_cap_is_refused_before_it_is_sent() -> None:
    """Refusing locally is the point — a request that is sent has already been counted."""
    inner = FakeLLM([{"a": 1}])
    llm = CallBudget(inner, limit=1)
    await llm.structured("one", {})

    with pytest.raises(BudgetExhausted):
        await llm.structured("two", {})

    assert inner.prompts == ["one"]  # the second never reached the driver


async def test_exhaustion_is_an_llm_error_so_the_agent_degrades(profile: object) -> None:
    """The agent already turns LLMError into a degraded dossier. Reuse that."""
    from jobpilot.research.ports import LLMError

    assert issubclass(BudgetExhausted, LLMError)


async def test_a_zero_limit_means_research_is_off() -> None:
    inner = FakeLLM([{"a": 1}])
    llm = CallBudget(inner, limit=0)

    with pytest.raises(BudgetExhausted):
        await llm.structured("one", {})

    assert inner.prompts == []


def test_no_limit_means_no_ceiling() -> None:
    llm = CallBudget(FakeLLM([]), limit=None)

    assert llm.remaining == float("inf")


async def test_the_name_of_the_wrapped_driver_survives() -> None:
    """The dossier records which model produced it; wrapping must not erase that."""
    llm = CallBudget(FakeLLM([]), limit=3)

    assert llm.name == "fake"
