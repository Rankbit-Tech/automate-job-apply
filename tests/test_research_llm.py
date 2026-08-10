"""The LLM boundary: a scripted driver so the whole suite runs offline."""

from __future__ import annotations

import pytest

from jobpilot.research.fake import FakeLLM
from jobpilot.research.ports import LLMUnavailable, RateLimited

SCHEMA = {"type": "object", "properties": {"fit": {"type": "string"}}}


async def test_scripted_responses_are_returned_in_order() -> None:
    llm = FakeLLM([{"fit": "high"}, {"fit": "none"}])

    assert await llm.structured("first", SCHEMA) == {"fit": "high"}
    assert await llm.structured("second", SCHEMA) == {"fit": "none"}


async def test_prompts_are_recorded_for_assertions() -> None:
    llm = FakeLLM([{"fit": "high"}])

    await llm.structured("does this role suit a SOC analyst?", SCHEMA)

    assert llm.prompts == ["does this role suit a SOC analyst?"]
    assert llm.usage.calls == 1


async def test_a_scripted_error_is_raised_instead_of_returned() -> None:
    llm = FakeLLM([RateLimited("free tier exhausted")])

    with pytest.raises(RateLimited):
        await llm.structured("anything", SCHEMA)


async def test_running_out_of_script_fails_loudly() -> None:
    llm = FakeLLM([{"fit": "high"}])
    await llm.structured("first", SCHEMA)

    with pytest.raises(AssertionError):
        await llm.structured("one call too many", SCHEMA)


async def test_rate_limited_and_unavailable_are_both_llm_errors() -> None:
    from jobpilot.research.ports import LLMError

    assert issubclass(RateLimited, LLMError)
    assert issubclass(LLMUnavailable, LLMError)
