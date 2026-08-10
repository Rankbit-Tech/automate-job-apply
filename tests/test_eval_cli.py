"""The `jobpilot eval` command. Sync tests on purpose — the command owns its event loop."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from jobpilot.cli import app

runner = CliRunner()

DATASET = """
samples:
  - id: soc
    company: Acme
    role_title: SOC Analyst
    label: high
    description: Monitor the SIEM around the clock and triage alerts for the blue team.
  - id: devops
    company: Beta
    role_title: DevOps Engineer
    label: none
    description: Own our Kubernetes estate, the CI pipelines and the Terraform modules.
"""


def dataset(tmp_path: Path) -> Path:
    path = tmp_path / "samples.yaml"
    path.write_text(DATASET, encoding="utf-8")
    return path


def test_scoring_a_dataset_prints_the_comparison_table(tmp_path: Path) -> None:
    result = runner.invoke(app, ["eval", "--dataset", str(dataset(tmp_path)), "--no-research"])

    assert result.exit_code == 0
    assert "| keyword |" in result.stdout
    assert "Macro F1" in result.stdout


def test_the_report_can_be_written_to_a_file(tmp_path: Path) -> None:
    out = tmp_path / "reports" / "eval.md"

    result = runner.invoke(
        app,
        ["eval", "--dataset", str(dataset(tmp_path)), "--no-research", "--out", str(out)],
    )

    assert result.exit_code == 0
    assert out.exists()
    assert "Classifier evaluation" in out.read_text(encoding="utf-8")


def test_a_missing_dataset_exits_nonzero(tmp_path: Path) -> None:
    result = runner.invoke(app, ["eval", "--dataset", str(tmp_path / "absent.yaml")])

    assert result.exit_code == 1


def test_a_broken_dataset_exits_nonzero_rather_than_scoring_part_of_it(tmp_path: Path) -> None:
    path = tmp_path / "broken.yaml"
    path.write_text(DATASET + DATASET.split("samples:")[1], encoding="utf-8")  # duplicate ids

    result = runner.invoke(app, ["eval", "--dataset", str(path)])

    assert result.exit_code == 1


def test_evaluation_never_touches_the_database(tmp_path: Path) -> None:
    """Scoring is a read-only exercise; it must not create or migrate anything."""
    before = set(tmp_path.iterdir())

    runner.invoke(app, ["eval", "--dataset", str(dataset(tmp_path)), "--no-research"])

    assert set(tmp_path.iterdir()) == before | {tmp_path / "samples.yaml"}
