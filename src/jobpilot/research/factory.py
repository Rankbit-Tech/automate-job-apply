"""Build the research stack from settings — or decide, quietly, not to.

`build_llm` returning None is the normal path on a machine with no API key. The caller
skips research and the pipeline behaves exactly as it did before this package existed.
"""

from __future__ import annotations

import logging
import os

from playwright.async_api import Page

from jobpilot.config import ResearchConfig
from jobpilot.research.agent import ResearchAgent
from jobpilot.research.fetcher import PlaywrightFetcher
from jobpilot.research.gemini import GeminiLLM
from jobpilot.research.ports import LLMPort, LLMUnavailable

log = logging.getLogger(__name__)


def build_llm(config: ResearchConfig) -> LLMPort | None:
    """A driver, or None when research cannot or should not run."""
    if not config.enabled:
        log.debug("research: disabled in settings")
        return None

    try:
        return GeminiLLM(
            api_key=os.environ.get(config.api_key_env),
            model=config.model,
            max_retries=config.max_retries,
        )
    except LLMUnavailable as exc:
        log.info("research: off — %s", exc)
        return None


def build_agent(config: ResearchConfig, page: Page) -> ResearchAgent | None:
    """A ready agent bound to an open browser page, or None when research is off."""
    llm = build_llm(config)
    if llm is None:
        return None

    return ResearchAgent(
        llm,
        PlaywrightFetcher(page),
        max_questions=config.max_questions,
        max_snippets=config.max_snippets,
        min_support=config.min_support,
    )
