"""A second look when the first verdict was not grounded.

The citation check deletes claims the evidence does not support. When that leaves a verdict
with nothing behind it, asking again — this time telling the model exactly which sentences
were struck and why — costs one call and often recovers a usable answer from evidence that
was there all along.

It is a genuine reflection loop rather than a retry: the second prompt is different because
it carries what went wrong with the first.
"""

from __future__ import annotations

from jobpilot.models import CandidateProfile, FitLevel
from jobpilot.research.agent import ResearchAgent
from jobpilot.research.fake import FakeFetcher, FakeLLM

JD_URL = "https://acme.test/jobs/soc-analyst"
JD_PAGE = """
SOC Analyst

We are hiring a SOC Analyst in Pune to monitor our SIEM and triage alerts.

The role needs two years of hands-on experience with incident response tooling.
"""

PLAN = {"questions": ["What seniority is required?"]}

GROUNDED = {
    "fit": "high",
    "confidence": 0.85,
    "summary": "A direct match.",
    "claims": [
        {"text": "SOC Analyst in Pune monitoring SIEM and triaging alerts.", "evidence_ids": ["e1"]}
    ],
}

INVENTED = {
    "fit": "high",
    "confidence": 0.95,
    "summary": "Perfect.",
    "claims": [{"text": "They sponsor visas for everyone.", "evidence_ids": ["e1"]}],
}


def agent(llm: FakeLLM, **kwargs: object) -> ResearchAgent:
    return ResearchAgent(llm, FakeFetcher({JD_URL: JD_PAGE}), **kwargs)


async def research(llm: FakeLLM, profile: CandidateProfile, **kwargs: object):
    return await agent(llm, **kwargs).research(
        company="Acme", role_title="SOC Analyst", role_url=JD_URL, profile=profile
    )


async def test_a_grounded_verdict_is_not_asked_twice(profile: CandidateProfile) -> None:
    """Reflection is for failure. A good answer must not cost a second call."""
    llm = FakeLLM([PLAN, GROUNDED])  # a third call would run off the script

    dossier = await research(llm, profile)

    assert dossier.llm_calls == 2
    assert dossier.rounds == 1
    assert not dossier.degraded


async def test_an_ungrounded_verdict_gets_a_second_attempt(profile: CandidateProfile) -> None:
    llm = FakeLLM([PLAN, INVENTED, GROUNDED])

    dossier = await research(llm, profile)

    assert dossier.rounds == 2
    assert dossier.verdict is not None
    assert dossier.verdict.fit is FitLevel.HIGH
    assert not dossier.degraded  # the second attempt rescued it


async def test_the_second_prompt_says_what_was_struck_and_why(
    profile: CandidateProfile,
) -> None:
    """Otherwise it is a retry, not a reflection — same prompt, same answer."""
    llm = FakeLLM([PLAN, INVENTED, GROUNDED])

    await research(llm, profile)

    second = llm.prompts[2]
    assert "sponsor visas" in second
    assert "not supported by cited text" in second


async def test_two_failures_leave_the_row_degraded_not_looping(
    profile: CandidateProfile,
) -> None:
    llm = FakeLLM([PLAN, INVENTED, INVENTED])

    dossier = await research(llm, profile)

    assert dossier.rounds == 2
    assert dossier.degraded
    assert dossier.llm_calls == 3


async def test_the_round_cap_is_configurable(profile: CandidateProfile) -> None:
    llm = FakeLLM([PLAN, INVENTED])  # only one assessment is scripted

    dossier = await research(llm, profile, max_rounds=1)

    assert dossier.rounds == 1
    assert dossier.degraded


async def test_the_rejected_claims_of_the_final_attempt_are_the_ones_kept(
    profile: CandidateProfile,
) -> None:
    llm = FakeLLM([PLAN, INVENTED, GROUNDED])

    dossier = await research(llm, profile)

    assert dossier.rejected_claims == []  # the winning attempt invented nothing


async def test_running_out_of_quota_mid_reflection_keeps_the_first_answer(
    profile: CandidateProfile,
) -> None:
    """A failed second look must not lose what the first look established."""
    from jobpilot.research.ports import RateLimited

    llm = FakeLLM([PLAN, INVENTED, RateLimited("free tier: 50 requests per day")])

    dossier = await research(llm, profile)

    assert dossier.rounds == 2
    assert dossier.degraded
    assert dossier.rejected_claims  # the first attempt's rejections are still on record
