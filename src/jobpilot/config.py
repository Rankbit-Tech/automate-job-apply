"""Configuration loading.

Layering, lowest priority first:
    built-in defaults  ->  config/settings.yaml  ->  JOBPILOT_* environment variables

The candidate profile lives in its own file (config/candidate.yaml) because it is the
part you actually edit, and it is gitignored.
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from jobpilot.models import CandidateProfile

_ENV_PREFIX = "JOBPILOT_"


def project_root() -> Path:
    """Directory that holds config/ and data/.

    Honours $JOBPILOT_ROOT, then the CWD if it looks like the project, then the
    repository layout relative to this file (src/jobpilot/config.py -> ../..).
    """
    env = os.environ.get(f"{_ENV_PREFIX}ROOT")
    if env:
        return Path(env).expanduser().resolve()

    cwd = Path.cwd()
    if (cwd / "pyproject.toml").exists() or (cwd / "config").is_dir():
        return cwd.resolve()

    return Path(__file__).resolve().parents[2]


class PathsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    excel_input: Path = Path("data/input/companies.xlsx")
    resume: Path = Path("data/input/resume.pdf")
    database: Path = Path("data/jobpilot.db")
    artifacts: Path = Path("data/artifacts")
    candidate: Path = Path("config/candidate.yaml")
    #: Optional. Several resumes, one picked per posting. Falls back to `resume` when empty.
    resumes: Path = Path("data/input/resumes")


class BrowserConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    headless: bool = True
    slow_mo_ms: int = 0
    nav_timeout_ms: int = 45_000
    action_timeout_ms: int = 15_000
    concurrency: int = Field(default=3, ge=1, le=12)
    user_agent: str | None = None
    locale: str = "en-IN"
    timezone: str = "Asia/Kolkata"
    viewport_width: int = 1440
    viewport_height: int = 1100


class MatchingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    high_fit_keywords: list[str] = Field(
        default_factory=lambda: [
            "soc",
            "dfir",
            "vapt",
            "siem",
            "soar",
            "security analyst",
            "incident response",
            "threat hunting",
            "cyber security",
            "cybersecurity",
            "information security",
            "infosec",
            "penetration test",
            "vulnerability assessment",
            "blue team",
            "security operations",
        ]
    )
    stretch_keywords: list[str] = Field(
        default_factory=lambda: [
            "security engineer",
            "cloud security",
            "application security",
            "appsec",
            "grc",
            "iso 27001",
            "risk analyst",
            "network security",
            "it security",
            "malware",
            "forensics",
            "red team",
        ]
    )
    exclude_keywords: list[str] = Field(
        default_factory=lambda: [
            "intern",
            "internship",
            "director",
            "principal",
            "head of",
            "vp",
            "vice president",
            "chief",
            "sales",
            "marketing",
            "physical security",
            "security guard",
        ]
    )
    max_years_required: int = 5


class PipelineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retries_per_company: int = Field(default=2, ge=0, le=5)
    retry_backoff_seconds: float = 3.0
    skip_already_submitted: bool = True
    max_jobs_per_company: int = Field(default=1, ge=1, le=5)


class ResearchConfig(BaseModel):
    """The deep-research pass. Every knob here is safe to leave alone.

    Research is strictly optional: with no API key the pipeline runs on the keyword
    classifier exactly as it always has.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    #: Read at run time, never stored in a config file.
    api_key_env: str = "GEMINI_API_KEY"
    model: str = "gemini-2.5-flash"

    max_questions: int = Field(default=5, ge=1, le=10)
    max_snippets: int = Field(default=12, ge=1, le=40)
    snippet_chars: int = Field(default=600, ge=100, le=4000)
    #: Share of a claim's words that must appear in the evidence it cites.
    min_support: float = Field(default=0.5, ge=0.0, le=1.0)
    #: Below this confidence, a verdict is not worth flagging a disagreement over.
    min_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    max_retries: int = Field(default=2, ge=0, le=5)
    #: Ceiling on model calls for one run. Gemini's free tier is a daily allowance, so a
    #: large batch can spend the whole day's quota. 0 disables research; None lifts the cap.
    max_calls_per_run: int | None = Field(default=120, ge=0)
    #: Serve a stored dossier rather than paying for it again. 0 disables the cache.
    cache_days: int = Field(default=14, ge=0, le=365)


class ServerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = 8765


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root: Path = Field(default_factory=project_root)
    paths: PathsConfig = Field(default_factory=PathsConfig)
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    matching: MatchingConfig = Field(default_factory=MatchingConfig)
    pipeline: PipelineConfig = Field(default_factory=PipelineConfig)
    research: ResearchConfig = Field(default_factory=ResearchConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)

    # ---- resolved paths -------------------------------------------------------------
    def resolve(self, p: Path | str) -> Path:
        p = Path(p)
        return p if p.is_absolute() else (self.root / p)

    @property
    def excel_path(self) -> Path:
        return self.resolve(self.paths.excel_input)

    @property
    def resume_path(self) -> Path:
        return self.resolve(self.paths.resume)

    @property
    def db_path(self) -> Path:
        return self.resolve(self.paths.database)

    @property
    def artifacts_dir(self) -> Path:
        return self.resolve(self.paths.artifacts)

    @property
    def candidate_path(self) -> Path:
        return self.resolve(self.paths.candidate)

    @property
    def resumes_dir(self) -> Path:
        return self.resolve(self.paths.resumes)

    def ensure_dirs(self) -> None:
        for d in (self.artifacts_dir, self.db_path.parent, self.excel_path.parent):
            d.mkdir(parents=True, exist_ok=True)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _env_overrides() -> dict[str, Any]:
    """JOBPILOT_BROWSER_HEADLESS=false -> {"browser": {"headless": False}}.

    Only two levels deep, which covers every knob we have.
    """
    sections = {"paths", "browser", "matching", "pipeline", "research", "server"}
    out: dict[str, Any] = {}
    for raw_key, raw_val in os.environ.items():
        if not raw_key.startswith(_ENV_PREFIX):
            continue
        tail = raw_key[len(_ENV_PREFIX) :].lower()
        section, _, field = tail.partition("_")
        if section not in sections or not field:
            continue
        out.setdefault(section, {})[field] = yaml.safe_load(raw_val)
    return out


def load_settings(root: Path | None = None, settings_file: Path | None = None) -> Settings:
    """Read config/settings.yaml (if present) and apply env overrides."""
    root = (root or project_root()).resolve()
    path = settings_file or (root / "config" / "settings.yaml")

    data: dict[str, Any] = {}
    if path.exists():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"{path} must contain a YAML mapping")
        data = loaded

    data = _deep_merge(data, _env_overrides())
    data["root"] = root
    return Settings.model_validate(data)


def load_candidate(settings: Settings) -> CandidateProfile:
    """Read config/candidate.yaml. Fails loudly — a wrong profile means wrong forms."""
    path = settings.candidate_path
    if not path.exists():
        raise FileNotFoundError(
            f"Candidate profile not found at {path}.\n"
            f"Fill it in from the dashboard, or copy config/candidate.example.yaml "
            f"to {path.name} and edit it."
        )
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must contain a YAML mapping")
    return CandidateProfile.model_validate(raw)


def load_candidate_if_present(settings: Settings) -> CandidateProfile | None:
    """Same, but None when the profile is missing or unusable.

    The dashboard has to start without a profile — filling one in is the first thing
    you do there.
    """
    try:
        return load_candidate(settings)
    except FileNotFoundError:
        return None
    except (ValueError, ValidationError) as exc:
        logging.getLogger(__name__).warning(
            "Ignoring %s — it does not parse: %s", settings.candidate_path, exc
        )
        return None


class _BlockStringDumper(yaml.SafeDumper):
    """Keeps multi-line values (the cover letter) readable when we rewrite the file."""


def _represent_str(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_BlockStringDumper.add_representer(str, _represent_str)


def save_candidate(settings: Settings, profile: CandidateProfile) -> Path:
    """Write the profile back to config/candidate.yaml, still hand-editable."""
    path = settings.candidate_path
    path.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.dump(
        profile.model_dump(),
        Dumper=_BlockStringDumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )
    header = (
        "# Managed by the JobPilot dashboard (Profile & files).\n"
        "# Editing by hand is fine - every value here is typed into application forms.\n"
    )
    path.write_text(header + body, encoding="utf-8")
    return path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
