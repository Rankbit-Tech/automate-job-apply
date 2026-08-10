"""The guard that keeps unsupported model output out of the dashboard."""

from __future__ import annotations

from jobpilot.models import Claim, Evidence
from jobpilot.research.citations import validate_claims


def ev(ident: str, snippet: str) -> Evidence:
    return Evidence(id=ident, url="https://example.com/jd", snippet=snippet)


def test_claim_with_no_citation_is_rejected() -> None:
    claims = [Claim(text="The role requires two years of SOC experience.")]

    result = validate_claims(claims, [])

    assert result.kept == []
    assert [r.reason for r in result.rejected] == ["uncited"]


def test_claim_citing_only_invented_evidence_is_rejected() -> None:
    evidence = [ev("e1", "We are hiring a SOC Analyst with two years of experience.")]
    claims = [Claim(text="The company was breached last year.", evidence_ids=["e7"])]

    result = validate_claims(claims, evidence)

    assert result.kept == []
    assert result.rejected[0].reason == "cites unknown evidence: e7"


def test_unknown_ids_are_stripped_when_a_real_citation_remains() -> None:
    evidence = [ev("e1", "We are hiring a SOC Analyst with two years of experience.")]
    claims = [
        Claim(text="The posting asks for a SOC Analyst with two years.", evidence_ids=["e1", "e7"])
    ]

    result = validate_claims(claims, evidence)

    assert result.rejected == []
    assert result.kept[0].evidence_ids == ["e1"]


def test_claim_unsupported_by_its_cited_snippet_is_rejected() -> None:
    """The dangerous case: a real citation attached to an invented statement."""
    evidence = [ev("e1", "We are hiring a SOC Analyst with two years of experience.")]
    claims = [Claim(text="The company suffered a ransomware breach.", evidence_ids=["e1"])]

    result = validate_claims(claims, evidence)

    assert result.kept == []
    assert result.rejected[0].reason == "not supported by cited text"


def test_claim_paraphrasing_its_cited_snippet_is_kept() -> None:
    evidence = [ev("e1", "We are hiring a SOC Analyst with two years of experience.")]
    claims = [Claim(text="They want a SOC Analyst with two years.", evidence_ids=["e1"])]

    result = validate_claims(claims, evidence)

    assert result.rejected == []
    assert [c.text for c in result.kept] == ["They want a SOC Analyst with two years."]


def test_support_ignores_case_punctuation_and_plurals() -> None:
    evidence = [ev("e1", "Requires CERTIFICATIONS: CEH, Security+, and incident-response skills.")]
    claims = [Claim(text="Certification in CEH and incident response.", evidence_ids=["e1"])]

    result = validate_claims(claims, evidence)

    assert result.rejected == []
    assert len(result.kept) == 1


def test_stopwords_alone_cannot_support_a_claim() -> None:
    evidence = [ev("e1", "The role is for the team and the office of the company.")]
    claims = [Claim(text="The salary is above the market rate.", evidence_ids=["e1"])]

    result = validate_claims(claims, evidence)

    assert result.kept == []


def test_min_support_threshold_is_configurable() -> None:
    evidence = [ev("e1", "SOC Analyst opening in Pune.")]
    claims = [Claim(text="SOC Analyst role based in Bengaluru office.", evidence_ids=["e1"])]

    strict = validate_claims(claims, evidence, min_support=0.9)
    lenient = validate_claims(claims, evidence, min_support=0.3)

    assert strict.kept == []
    assert len(lenient.kept) == 1
