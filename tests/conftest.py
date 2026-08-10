from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from jobpilot.config import Settings  # noqa: E402
from jobpilot.models import CandidateProfile  # noqa: E402
from jobpilot.store.repository import ApplicationRepository  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def profile() -> CandidateProfile:
    return CandidateProfile(
        first_name="Jay",
        last_name="Rathod",
        email="jay@example.com",
        phone="+919000000000",
        current_location="Ahmedabad, Gujarat, India",
        experience_years=2,
        experience_months=4,
        current_salary="4.8 LPA",
        expected_salary="8 LPA",
        notice_period="30 days",
        linkedin_url="https://linkedin.com/in/jay",
        cover_letter="SOC analyst with DFIR and VAPT experience.",
        screening_answers={"willing to relocate": "Yes", "how did you hear": "Careers page"},
    )


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    config = Settings(root=tmp_path)
    config.ensure_dirs()
    return config


@pytest.fixture
def repo(settings: Settings) -> ApplicationRepository:
    return ApplicationRepository(settings.db_path)


@pytest.fixture
def form_url() -> str:
    return (FIXTURES / "application_form.html").as_uri()
