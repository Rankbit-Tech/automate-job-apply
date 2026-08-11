"""Prompts are code. A change to one is a change to every verdict it produces.

These tests fail loudly when a prompt's wording moves, because the alternative is a silent
behaviour change: the same posting, the same evidence, a different answer, and nothing in
the diff to say why. When a failure here is intended, update the snapshot and bump
PROMPT_VERSION in the same commit — dossiers record the version they were produced under,
so an old verdict is never attributed to new wording.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from jobpilot.models import CandidateProfile, Evidence
from jobpilot.research.citations import Rejection
from jobpilot.research.planner import QUESTION_SCHEMA, plan_questions
from jobpilot.research.prompts import PROMPT_VERSION
from jobpilot.research.verdict import VERDICT_SCHEMA, assess

SNAPSHOTS = Path(__file__).parent / "snapshots"

#: `retrieved_at` is deliberately left at its default — it never reaches the prompt, so a
#: timestamp in here would make the snapshot differ on every run.
FIXED_EVIDENCE = [
    Evidence(
        id="e1",
        url="https://acme.test/jobs/1",
        snippet="We are hiring a SOC Analyst in Pune to monitor our SIEM and triage alerts.",
    )
]


class Recorder:
    """Captures the prompt instead of answering it."""

    name = "recorder"

    def __init__(self, reply: dict[str, object]) -> None:
        self.reply = reply
        self.prompt = ""

    async def structured(self, prompt: str, schema: dict[str, object]) -> dict[str, object]:
        self.prompt = prompt
        return self.reply


def check(name: str, rendered: str) -> None:
    """Compare against the stored snapshot, or write it the first time."""
    path = SNAPSHOTS / name
    path.parent.mkdir(parents=True, exist_ok=True)

    if not path.exists():
        path.write_text(rendered, encoding="utf-8")
        pytest.skip(f"wrote a new snapshot: {path.name}")

    expected = path.read_text(encoding="utf-8")
    assert rendered == expected, (
        f"{name} changed.\n\n"
        f"If this was intended: delete tests/snapshots/{name}, re-run to regenerate it, "
        f"and bump PROMPT_VERSION in research/prompts.py in the same commit."
    )


async def test_the_planner_prompt_is_unchanged(profile: CandidateProfile) -> None:
    recorder = Recorder({"questions": ["What seniority is required?"]})

    await plan_questions(
        recorder,  # type: ignore[arg-type]
        company="Acme Security",
        role_title="SOC Analyst",
        profile=profile,
        max_questions=5,
    )

    check("planner_prompt.txt", recorder.prompt)


async def test_the_verdict_prompt_is_unchanged(profile: CandidateProfile) -> None:
    recorder = Recorder({"fit": "high", "confidence": 0.8, "summary": "x", "claims": []})

    await assess(
        recorder,  # type: ignore[arg-type]
        company="Acme Security",
        role_title="SOC Analyst",
        profile=profile,
        questions=["What seniority is required?", "Is it a shift role?"],
        evidence=FIXED_EVIDENCE,
    )

    check("verdict_prompt.txt", recorder.prompt)


async def test_the_reflection_prompt_is_unchanged(profile: CandidateProfile) -> None:
    """The second-attempt wording matters most — it is what rescues a failed verdict."""
    recorder = Recorder({"fit": "high", "confidence": 0.8, "summary": "x", "claims": []})

    await assess(
        recorder,  # type: ignore[arg-type]
        company="Acme Security",
        role_title="SOC Analyst",
        profile=profile,
        questions=["What seniority is required?"],
        evidence=FIXED_EVIDENCE,
        rejected=[Rejection("They sponsor visas.", "not supported by cited text")],
    )

    check("reflection_prompt.txt", recorder.prompt)


def test_the_schemas_are_unchanged() -> None:
    """A schema change alters what the model is asked to return."""
    import json

    check("question_schema.json", json.dumps(QUESTION_SCHEMA, indent=2, sort_keys=True))
    check("verdict_schema.json", json.dumps(VERDICT_SCHEMA, indent=2, sort_keys=True))


def test_the_prompt_version_looks_like_a_date() -> None:
    """It is recorded on every dossier, so it has to be orderable."""
    import re

    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d+", PROMPT_VERSION)
