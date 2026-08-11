"""The filler can be told which resume to attach for this one posting.

Everything that does not pass one keeps the single configured resume, so the multi-resume
feature is additive: a user with one CV sees no change at all.
"""

from __future__ import annotations

from pathlib import Path

from jobpilot.browser.filler import FormFiller
from jobpilot.models import CandidateProfile


def test_the_configured_resume_is_used_by_default(
    profile: CandidateProfile, tmp_path: Path
) -> None:
    default = tmp_path / "default.pdf"
    filler = FormFiller(profile, default)

    assert filler.resume_to_use(None) == default


def test_an_override_wins_for_this_posting(profile: CandidateProfile, tmp_path: Path) -> None:
    filler = FormFiller(profile, tmp_path / "default.pdf")
    chosen = tmp_path / "soc.pdf"

    assert filler.resume_to_use(chosen) == chosen


def test_the_override_does_not_stick(profile: CandidateProfile, tmp_path: Path) -> None:
    """One posting's choice must not leak into the next one."""
    default = tmp_path / "default.pdf"
    filler = FormFiller(profile, default)

    filler.resume_to_use(tmp_path / "grc.pdf")

    assert filler.resume_to_use(None) == default
