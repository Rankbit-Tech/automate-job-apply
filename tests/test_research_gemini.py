"""The Gemini driver's offline surface: key handling, JSON extraction, error mapping."""

from __future__ import annotations

import pytest

from jobpilot.research.gemini import GeminiLLM, classify_error, extract_json
from jobpilot.research.ports import LLMBadOutput, LLMError, LLMUnavailable, RateLimited


def test_a_missing_api_key_is_unavailable_not_a_crash() -> None:
    with pytest.raises(LLMUnavailable):
        GeminiLLM(api_key=None)

    with pytest.raises(LLMUnavailable):
        GeminiLLM(api_key="   ")


def test_plain_json_is_parsed() -> None:
    assert extract_json('{"fit": "high"}') == {"fit": "high"}


def test_a_fenced_code_block_is_unwrapped() -> None:
    raw = 'Here you go:\n```json\n{"fit": "stretch", "confidence": 0.4}\n```\n'

    assert extract_json(raw) == {"fit": "stretch", "confidence": 0.4}


def test_prose_around_a_json_object_is_tolerated() -> None:
    raw = 'Sure. {"fit": "none"} Hope that helps!'

    assert extract_json(raw) == {"fit": "none"}


def test_output_that_is_not_json_is_bad_output() -> None:
    with pytest.raises(LLMBadOutput):
        extract_json("I cannot help with that request.")


def test_a_json_list_is_not_an_acceptable_reply() -> None:
    with pytest.raises(LLMBadOutput):
        extract_json('["high", "stretch"]')


def test_empty_output_is_bad_output() -> None:
    with pytest.raises(LLMBadOutput):
        extract_json("")


@pytest.mark.parametrize(
    "message",
    [
        "429 RESOURCE_EXHAUSTED: quota exceeded",
        "You exceeded your current quota, please check your plan",
        "Rate limit reached for model",
    ],
)
def test_quota_failures_map_to_rate_limited(message: str) -> None:
    assert isinstance(classify_error(RuntimeError(message)), RateLimited)


@pytest.mark.parametrize(
    "message",
    [
        "API key not valid. Please pass a valid API key.",
        "401 UNAUTHENTICATED",
        "Failed to establish a new connection: getaddrinfo failed",
    ],
)
def test_auth_and_network_failures_map_to_unavailable(message: str) -> None:
    assert isinstance(classify_error(RuntimeError(message)), LLMUnavailable)


def test_an_unrecognised_failure_is_still_an_llm_error() -> None:
    mapped = classify_error(RuntimeError("something new went wrong"))

    assert isinstance(mapped, LLMError)
    assert not isinstance(mapped, RateLimited | LLMUnavailable)
