"""Loading hand-labelled job descriptions, and refusing to load a broken set."""

from __future__ import annotations

from pathlib import Path

import pytest

from jobpilot.eval.dataset import DatasetError, load_dataset
from jobpilot.models import FitLevel

GOOD = """
samples:
  - id: acme-soc
    company: Acme
    role_title: SOC Analyst
    label: high
    description: Monitor the SIEM and triage alerts. Two years of experience.
  - id: beta-devops
    company: Beta
    role_title: DevOps Engineer
    label: none
    description: Own our Kubernetes estate and CI pipelines.
"""


def write(tmp_path: Path, body: str, name: str = "samples.yaml") -> Path:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def test_loads_inline_samples(tmp_path: Path) -> None:
    samples = load_dataset(write(tmp_path, GOOD))

    assert [s.id for s in samples] == ["acme-soc", "beta-devops"]
    assert samples[0].label is FitLevel.HIGH
    assert "triage alerts" in samples[0].text


def test_a_description_can_live_in_a_sibling_file(tmp_path: Path) -> None:
    (tmp_path / "acme.txt").write_text("Monitor the SIEM around the clock.", encoding="utf-8")
    body = """
samples:
  - id: acme-soc
    company: Acme
    role_title: SOC Analyst
    label: high
    description_file: acme.txt
"""

    samples = load_dataset(write(tmp_path, body))

    assert samples[0].text == "Monitor the SIEM around the clock."


def test_duplicate_ids_are_rejected(tmp_path: Path) -> None:
    body = GOOD + """
  - id: acme-soc
    company: Acme
    role_title: SOC Analyst II
    label: stretch
    description: A second posting that reuses the id by mistake.
"""

    with pytest.raises(DatasetError, match="duplicate id"):
        load_dataset(write(tmp_path, body))


def test_an_unknown_label_names_the_offending_sample(tmp_path: Path) -> None:
    body = """
samples:
  - id: acme-soc
    company: Acme
    role_title: SOC Analyst
    label: excellent
    description: Monitor the SIEM.
"""

    with pytest.raises(DatasetError, match="acme-soc"):
        load_dataset(write(tmp_path, body))


def test_a_sample_with_no_text_is_rejected(tmp_path: Path) -> None:
    body = """
samples:
  - id: acme-soc
    company: Acme
    role_title: SOC Analyst
    label: high
"""

    with pytest.raises(DatasetError, match="no description"):
        load_dataset(write(tmp_path, body))


def test_a_missing_description_file_names_the_path(tmp_path: Path) -> None:
    body = """
samples:
  - id: acme-soc
    company: Acme
    role_title: SOC Analyst
    label: high
    description_file: nowhere.txt
"""

    with pytest.raises(DatasetError, match="nowhere.txt"):
        load_dataset(write(tmp_path, body))


def test_an_empty_dataset_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="no samples"):
        load_dataset(write(tmp_path, "samples: []\n"))


def test_a_missing_dataset_file_says_where_it_looked(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="samples.yaml"):
        load_dataset(tmp_path / "samples.yaml")
