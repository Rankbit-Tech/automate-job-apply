"""Deep-research layer: plan questions, harvest evidence, assess fit with citations.

    dossier = await ResearchAgent(llm, fetcher).research(
        company="Acme", role_title="SOC Analyst", role_url=url, profile=profile
    )

The agent never raises on an LLM or network failure — it returns a degraded dossier and
the pipeline carries on with the keyword classifier.
"""

from jobpilot.research.agent import ResearchAgent
from jobpilot.research.citations import Rejection, validate_claims
from jobpilot.research.factory import build_agent, build_llm
from jobpilot.research.fetcher import PlaywrightFetcher
from jobpilot.research.ports import (
    FetchPort,
    LLMBadOutput,
    LLMError,
    LLMPort,
    LLMUnavailable,
    RateLimited,
    Usage,
)

__all__ = [
    "FetchPort",
    "LLMBadOutput",
    "LLMError",
    "LLMPort",
    "LLMUnavailable",
    "PlaywrightFetcher",
    "RateLimited",
    "Rejection",
    "ResearchAgent",
    "Usage",
    "build_agent",
    "build_llm",
    "validate_claims",
]
