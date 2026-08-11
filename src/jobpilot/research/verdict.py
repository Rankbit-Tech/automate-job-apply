"""Ask the model for a verdict, then refuse to believe the parts it made up.

The model's confidence is not taken at face value. It is capped by the fraction of its own
claims that survived `citations.validate_claims`, so a verdict assembled from invented
reasoning arrives at the dashboard with a confidence of zero rather than a confident lie.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jobpilot.models import CandidateProfile, Claim, Evidence, FitLevel, FitVerdict
from jobpilot.research.citations import DEFAULT_MIN_SUPPORT, Rejection, validate_claims
from jobpilot.research.ports import LLMBadOutput, LLMPort
from jobpilot.research.prompts import REFLECTION_SUFFIX, VERDICT_PROMPT

VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "fit": {"type": "string", "enum": ["high", "stretch", "none"]},
        "confidence": {"type": "number"},
        "summary": {"type": "string"},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["text", "evidence_ids"],
            },
        },
    },
    "required": ["fit", "confidence", "claims"],
}


@dataclass(slots=True)
class Assessment:
    """A verdict plus the audit trail of what was thrown away to get it."""

    verdict: FitVerdict
    rejected: list[Rejection] = field(default_factory=list)
    claimed_confidence: float = 0.0

    @property
    def is_grounded(self) -> bool:
        return self.verdict.is_grounded


def _parse_fit(raw: Any) -> FitLevel:
    try:
        return FitLevel(str(raw).strip().casefold())
    except ValueError as exc:
        raise LLMBadOutput(f"unknown fit value {raw!r}") from exc


def _parse_confidence(raw: Any) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, value))


def _parse_claims(raw: Any) -> list[Claim]:
    if not isinstance(raw, list):
        return []
    claims: list[Claim] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        ids = item.get("evidence_ids") or []
        claims.append(
            Claim(text=text, evidence_ids=[str(i).strip() for i in ids if str(i).strip()])
        )
    return claims


def _format_evidence(evidence: list[Evidence]) -> str:
    return "\n".join(f"[{e.id}] {e.url}\n{e.snippet}" for e in evidence)


async def assess(
    llm: LLMPort,
    *,
    company: str,
    role_title: str,
    profile: CandidateProfile,
    questions: list[str],
    evidence: list[Evidence],
    min_support: float = DEFAULT_MIN_SUPPORT,
    rejected: list[Rejection] | None = None,
) -> Assessment:
    """Produce a verdict that cites only evidence we actually retrieved.

    `rejected` turns this into a second look: the model is shown which of its own claims
    were struck and why, so it answers with information the first attempt did not have.
    """
    prompt = VERDICT_PROMPT.format(
        name=profile.full_name,
        experience=profile.total_experience_decimal,
        location=profile.current_location,
        current_title=profile.current_title or "not stated",
        company=company,
        role_title=role_title,
        questions="\n".join(f"- {q}" for q in questions),
        evidence=_format_evidence(evidence),
    )

    if rejected:
        prompt += REFLECTION_SUFFIX.format(
            rejections="\n".join(f'- "{r.claim}" — {r.reason}' for r in rejected)
        )

    raw = await llm.structured(prompt, VERDICT_SCHEMA)
    if "fit" not in raw:
        raise LLMBadOutput("verdict is missing 'fit'")

    fit = _parse_fit(raw["fit"])
    claimed = _parse_confidence(raw.get("confidence"))
    claims = _parse_claims(raw.get("claims"))

    checked = validate_claims(claims, evidence, min_support=min_support)
    grounded_share = (len(checked.kept) / len(claims)) if claims else 0.0

    return Assessment(
        verdict=FitVerdict(
            fit=fit,
            confidence=round(min(claimed, grounded_share), 3),
            summary=str(raw.get("summary", "")).strip(),
            claims=checked.kept,
        ),
        rejected=checked.rejected,
        claimed_confidence=claimed,
    )
