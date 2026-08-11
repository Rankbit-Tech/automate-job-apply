"""What the posting asks for that your resume does not mention.

The classifier tells you whether to apply. This tells you what to fix — which is the more
actionable of the two, and it needs no model at all.
"""

from __future__ import annotations

from jobpilot.matching.gap import GapReport, keyword_gap

JD = """
We are hiring a SOC Analyst to monitor our SIEM and triage alerts.
You will use Splunk and CrowdStrike daily, write detection rules in Sigma,
and run incident response with the blue team. Kubernetes exposure is a plus.
Certifications such as CEH or Security+ are welcome.
"""

RESUME = """
SOC Analyst with two years monitoring a SIEM and running incident response.
Hands-on with Splunk, alert triage, and phishing analysis. CEH certified.
"""


def test_terms_the_resume_already_covers_are_not_reported() -> None:
    report = keyword_gap(JD, RESUME)

    assert "splunk" not in report.missing
    assert "siem" not in report.missing
    assert "ceh" not in report.missing


def test_terms_the_posting_wants_and_the_resume_lacks_are_reported() -> None:
    report = keyword_gap(JD, RESUME)

    assert "crowdstrike" in report.missing
    assert "sigma" in report.missing


def test_ordinary_english_is_not_reported_as_a_missing_skill() -> None:
    """ "you", "daily" and "welcome" are not skills."""
    report = keyword_gap(JD, RESUME)

    for word in ("you", "will", "daily", "welcome", "such", "plus"):
        assert word not in report.missing


def test_the_covered_terms_are_listed_too() -> None:
    """Useful in an interview: these are the words you can point at."""
    report = keyword_gap(JD, RESUME)

    assert "splunk" in report.covered
    assert "incident" in report.covered


def test_coverage_is_a_fraction_between_zero_and_one() -> None:
    report = keyword_gap(JD, RESUME)

    assert 0.0 < report.coverage < 1.0


def test_a_resume_matching_nothing_scores_zero() -> None:
    report = keyword_gap(JD, "Pastry chef with ten years of experience in laminated dough.")

    assert report.coverage == 0.0
    assert report.covered == []


def test_an_empty_posting_is_an_empty_report_not_a_crash() -> None:
    report = keyword_gap("", RESUME)

    assert report.missing == []
    assert report.coverage == 0.0


def test_missing_terms_come_back_most_mentioned_first() -> None:
    """A word the posting repeats matters more than one it says once."""
    jd = "Kubernetes. Kubernetes. Kubernetes. Terraform."

    report = keyword_gap(jd, "SOC analyst.")

    assert report.missing[0] == "kubernetes"


def test_the_report_can_be_read_as_a_sentence() -> None:
    report = keyword_gap(JD, RESUME)

    summary = report.summary()
    assert "%" in summary
    assert "crowdstrike" in summary.casefold()


def test_a_limit_keeps_the_list_actionable() -> None:
    report = keyword_gap(JD, "", limit=3)

    assert len(report.missing) == 3


def test_plurals_do_not_count_as_a_separate_gap() -> None:
    report = keyword_gap("You will write detection rules.", "I write detection rule sets.")

    assert "rules" not in report.missing
    assert "rule" not in report.missing


def test_the_report_is_a_gap_report() -> None:
    assert isinstance(keyword_gap(JD, RESUME), GapReport)
