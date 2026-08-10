"""Research settings, and the factory that decides whether research runs at all."""

from __future__ import annotations

from pathlib import Path

import pytest

from jobpilot.config import ResearchConfig, Settings, load_settings
from jobpilot.research.factory import build_llm


def test_research_is_configured_but_optional_by_default() -> None:
    settings = Settings()

    assert settings.research.enabled is True
    assert settings.research.api_key_env == "GEMINI_API_KEY"
    assert 0.0 <= settings.research.min_support <= 1.0


def test_settings_yaml_can_tune_the_research_section(tmp_path: Path) -> None:
    config = tmp_path / "settings.yaml"
    config.write_text(
        "research:\n  max_questions: 3\n  min_support: 0.7\n  model: gemini-2.5-pro\n",
        encoding="utf-8",
    )

    settings = load_settings(root=tmp_path, settings_file=config)

    assert settings.research.max_questions == 3
    assert settings.research.min_support == 0.7
    assert settings.research.model == "gemini-2.5-pro"


def test_an_env_var_can_switch_research_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOBPILOT_RESEARCH_ENABLED", "false")

    settings = load_settings(root=tmp_path, settings_file=tmp_path / "absent.yaml")

    assert settings.research.enabled is False


def test_disabled_research_builds_no_client() -> None:
    assert build_llm(ResearchConfig(enabled=False)) is None


def test_a_missing_api_key_disables_research_rather_than_failing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    assert build_llm(ResearchConfig(enabled=True)) is None
