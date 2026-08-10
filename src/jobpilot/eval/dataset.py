"""Read a hand-labelled set of job descriptions, or refuse to read it.

Every check here exists because the failure it prevents is invisible in the output. A
duplicated id quietly double-counts one posting; a mistyped label quietly moves a sample
to the wrong class; an empty description quietly scores the classifier on nothing. All
three produce a confident, wrong number, which is worse than an error.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from jobpilot.models import FitLevel


class DatasetError(RuntimeError):
    """The dataset is unusable. The message says which sample and why."""


class EvalSample(BaseModel):
    """One posting, with the fit level a human decided it deserves."""

    model_config = ConfigDict(extra="forbid")

    id: str
    company: str
    role_title: str
    label: FitLevel

    description: str = ""
    description_file: str | None = None

    #: Provenance. Worth filling in — it is what makes the label defensible later.
    source_url: str | None = None
    labelled_by: str | None = None
    note: str | None = None

    #: Resolved from `description` or `description_file` at load time.
    text: str = ""


def load_dataset(path: Path) -> list[EvalSample]:
    """Load and validate `path`. Raises DatasetError on anything that would skew a score."""
    if not path.exists():
        raise FileNotFoundError(
            f"No evaluation dataset at {path}. "
            f"Copy data/eval/example-samples.yaml and label your own postings."
        )

    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise DatasetError(f"{path} must contain a YAML mapping with a 'samples' key")

    entries = raw.get("samples")
    if not isinstance(entries, list) or not entries:
        raise DatasetError(f"{path} has no samples")

    samples: list[EvalSample] = []
    seen: set[str] = set()

    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise DatasetError(f"{path}: sample {index} is not a mapping")

        sample = _build(path, index, entry)
        if sample.id in seen:
            raise DatasetError(f"{path}: duplicate id {sample.id!r}")
        seen.add(sample.id)
        samples.append(sample)

    return samples


def _build(path: Path, index: int, entry: dict[str, Any]) -> EvalSample:
    identifier = entry.get("id", f"#{index}")

    try:
        sample = EvalSample.model_validate(entry)
    except ValidationError as exc:
        raise DatasetError(f"{path}: sample {identifier!r} is invalid — {exc}") from exc

    return sample.model_copy(update={"text": _resolve_text(path, sample)})


def _resolve_text(path: Path, sample: EvalSample) -> str:
    if sample.description_file:
        source = path.parent / sample.description_file
        if not source.exists():
            raise DatasetError(
                f"{path}: sample {sample.id!r} points at {sample.description_file}, "
                f"which does not exist"
            )
        text = source.read_text(encoding="utf-8").strip()
    else:
        text = sample.description.strip()

    if not text:
        raise DatasetError(f"{path}: sample {sample.id!r} has no description to score")
    return text
