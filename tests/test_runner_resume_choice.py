"""The runner picking a resume per posting."""

from __future__ import annotations

from pathlib import Path

from jobpilot.config import Settings
from jobpilot.models import CandidateProfile
from jobpilot.pipeline.runner import PipelineRunner
from jobpilot.store.repository import ApplicationRepository

SOC_JD = "SOC Analyst: monitor the SIEM, triage alerts, incident response with Splunk."
GRC_JD = "GRC Analyst: ISO 27001 controls, internal audits, risk register, questionnaires."


def make_resumes(settings: Settings) -> Path:
    directory = settings.resolve(Path("data/input/resumes"))
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "soc.pdf").write_bytes(b"%PDF-1.4 soc")
    (directory / "soc.txt").write_text(
        "SOC analyst. SIEM monitoring, alert triage, incident response, Splunk.",
        encoding="utf-8",
    )
    (directory / "grc.pdf").write_bytes(b"%PDF-1.4 grc")
    (directory / "grc.txt").write_text(
        "GRC analyst. ISO 27001 controls, internal audits, risk register, questionnaires.",
        encoding="utf-8",
    )
    return directory


def test_without_a_resumes_folder_the_single_resume_is_used(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    runner = PipelineRunner(settings, profile, repo)

    assert runner.resume_for(SOC_JD) == settings.resume_path


def test_the_soc_posting_gets_the_soc_resume(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    make_resumes(settings)
    runner = PipelineRunner(settings, profile, repo)

    assert runner.resume_for(SOC_JD).stem == "soc"


def test_the_grc_posting_gets_the_grc_resume(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    make_resumes(settings)
    runner = PipelineRunner(settings, profile, repo)

    assert runner.resume_for(GRC_JD).stem == "grc"


def test_an_empty_description_falls_back_to_the_single_resume(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    make_resumes(settings)
    runner = PipelineRunner(settings, profile, repo)

    assert runner.resume_for("").stem in {"soc", "grc"}


def test_a_folder_with_no_usable_resumes_falls_back(
    settings: Settings, profile: CandidateProfile, repo: ApplicationRepository
) -> None:
    directory = settings.resolve(Path("data/input/resumes"))
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "notes.md").write_text("not a resume", encoding="utf-8")

    runner = PipelineRunner(settings, profile, repo)

    assert runner.resume_for(SOC_JD) == settings.resume_path
