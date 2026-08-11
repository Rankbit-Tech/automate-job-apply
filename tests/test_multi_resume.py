"""Several resumes, and picking the one that fits the posting.

A SOC CV and a GRC CV are different documents. Sending the wrong one is a worse mistake than
not applying, because the employer reads it and concludes you did not read the posting.

Selection reuses the gap report: the resume whose words overlap the posting most wins. No
model involved — it is the same arithmetic, run once per candidate document.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from jobpilot.matching.resumes import ResumeLibrary, ResumeSet, best_resume

SOC_JD = """
SOC Analyst to monitor the SIEM, triage alerts, and run incident response with the blue
team. Splunk and CrowdStrike experience required.
"""

GRC_JD = """
Information Security Analyst for GRC: maintain ISO 27001 controls, run internal audits and
answer customer security questionnaires. Risk register ownership.
"""

SOC_RESUME = "SOC analyst. SIEM monitoring, alert triage, incident response, Splunk, CrowdStrike."
GRC_RESUME = "GRC analyst. ISO 27001 controls, internal audits, risk register, questionnaires."


def library(tmp_path: Path) -> ResumeLibrary:
    (tmp_path / "soc.pdf").write_bytes(b"%PDF-1.4 soc")
    (tmp_path / "grc.pdf").write_bytes(b"%PDF-1.4 grc")
    return ResumeLibrary(
        [
            ResumeSet(name="soc", path=tmp_path / "soc.pdf", text=SOC_RESUME),
            ResumeSet(name="grc", path=tmp_path / "grc.pdf", text=GRC_RESUME),
        ]
    )


def test_the_soc_posting_picks_the_soc_resume(tmp_path: Path) -> None:
    chosen = best_resume(library(tmp_path), SOC_JD)

    assert chosen is not None
    assert chosen.name == "soc"


def test_the_grc_posting_picks_the_grc_resume(tmp_path: Path) -> None:
    chosen = best_resume(library(tmp_path), GRC_JD)

    assert chosen is not None
    assert chosen.name == "grc"


def test_a_single_resume_is_always_the_answer(tmp_path: Path) -> None:
    (tmp_path / "only.pdf").write_bytes(b"%PDF-1.4")
    one = ResumeLibrary([ResumeSet(name="only", path=tmp_path / "only.pdf", text="Anything.")])

    assert best_resume(one, SOC_JD).name == "only"  # type: ignore[union-attr]


def test_an_empty_library_has_no_answer(tmp_path: Path) -> None:
    assert best_resume(ResumeLibrary([]), SOC_JD) is None


def test_a_posting_matching_nothing_still_returns_a_resume(tmp_path: Path) -> None:
    """Better to send the first one than to send none."""
    chosen = best_resume(library(tmp_path), "Pastry chef, laminated dough, viennoiserie.")

    assert chosen is not None


def test_the_scores_are_available_for_showing_your_work(tmp_path: Path) -> None:
    ranked = library(tmp_path).ranked(SOC_JD)

    assert ranked[0][0].name == "soc"
    assert ranked[0][1] > ranked[-1][1]


# ---- loading from disk ----------------------------------------------------------------


def test_a_directory_of_resumes_is_loaded(tmp_path: Path) -> None:
    (tmp_path / "soc.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "grc.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "soc.txt").write_text(SOC_RESUME, encoding="utf-8")

    loaded = ResumeLibrary.from_directory(tmp_path)

    assert {r.name for r in loaded.resumes} == {"soc", "grc"}


def test_the_sidecar_text_file_is_what_gets_matched(tmp_path: Path) -> None:
    """A PDF's bytes are not readable text, so the match uses a .txt beside it."""
    (tmp_path / "soc.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "soc.txt").write_text(SOC_RESUME, encoding="utf-8")

    loaded = ResumeLibrary.from_directory(tmp_path)

    assert "Splunk" in loaded.resumes[0].text


def test_a_resume_without_a_sidecar_still_loads_with_empty_text(tmp_path: Path) -> None:
    (tmp_path / "soc.pdf").write_bytes(b"%PDF-1.4")

    loaded = ResumeLibrary.from_directory(tmp_path)

    assert loaded.resumes[0].text == ""


def test_a_missing_directory_is_an_empty_library(tmp_path: Path) -> None:
    assert ResumeLibrary.from_directory(tmp_path / "absent").resumes == []


def test_non_pdf_files_are_ignored(tmp_path: Path) -> None:
    (tmp_path / "notes.md").write_text("not a resume", encoding="utf-8")
    (tmp_path / "soc.pdf").write_bytes(b"%PDF-1.4")

    assert {r.name for r in ResumeLibrary.from_directory(tmp_path).resumes} == {"soc"}


def test_resumes_load_in_a_stable_order(tmp_path: Path) -> None:
    for name in ("zulu", "alpha", "mike"):
        (tmp_path / f"{name}.pdf").write_bytes(b"%PDF-1.4")

    assert [r.name for r in ResumeLibrary.from_directory(tmp_path).resumes] == [
        "alpha",
        "mike",
        "zulu",
    ]


@pytest.mark.parametrize("bad", [b"", b"not a pdf at all"])
def test_a_file_that_is_not_a_pdf_is_skipped(tmp_path: Path, bad: bytes) -> None:
    """The same header check the single-resume upload already applies."""
    (tmp_path / "broken.pdf").write_bytes(bad)
    (tmp_path / "good.pdf").write_bytes(b"%PDF-1.4")

    assert {r.name for r in ResumeLibrary.from_directory(tmp_path).resumes} == {"good"}
