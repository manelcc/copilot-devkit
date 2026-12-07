"""Cierre: política de retención de trazas (WP-08.7)."""
from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner
from devtools.cli import main
from devtools.runtime import retention
from devtools.runtime.errors import ValidationError
from devtools.runtime.git import GitPort
from devtools.runtime.projectconfig import (
    DocumentationSettings,
    ProjectSettings,
    load_settings,
)
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore


@pytest.fixture
def env(tmp_path: Path) -> dict:
    subprocess.run(["git", "init", "-q", "-b", "feature/us-1"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i"],
                   cwd=tmp_path, check=True)
    store = FileStateStore(tmp_path / ".devkit" / "runs")
    service = RunService(store, git=GitPort(tmp_path))
    done = service.start("US-1", "feature/us-1", ProjectSettings()).run_id
    service.abort(done, "fin")
    return {"root": tmp_path, "store": store, "service": service, "done": done}


def _future(days: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=days)


def test_recent_terminal_run_is_not_a_candidate(env: dict) -> None:
    assert retention.prune_candidates(env["store"], 30) == []


def test_old_terminal_run_is_candidate_and_dry_run_keeps_it(env: dict) -> None:
    items = retention.prune(env["store"], 30, apply=False, now=_future(60))
    assert [i["run_id"] for i in items] == [env["done"]]
    assert env["done"] in env["store"].list_ids()


def test_apply_deletes_only_terminal_runs(env: dict) -> None:
    other = env["service"].start("US-2", "feature/us-1", ProjectSettings()).run_id
    retention.prune(env["store"], 30, apply=True, now=_future(60))
    assert env["store"].list_ids() == [other]


def test_cli_prune_defaults_to_dry_run(env: dict) -> None:
    result = CliRunner().invoke(main, ["run", "--project-dir", str(env["root"]), "prune", "--older-than-days", "1"])
    assert result.exit_code == 0 and "dry-run" in result.output


def test_retention_days_setting(tmp_path: Path) -> None:
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit" / "project.yaml").write_text("retention:\n  days: 7\n")
    assert load_settings(tmp_path).retention_days == 7
    (tmp_path / ".devkit" / "project.yaml").write_text("retention:\n  days: 0\n")
    with pytest.raises(ValidationError):
        load_settings(tmp_path)


@pytest.mark.parametrize(
    ("configuration", "expected"),
    [
        ("documentation:\n  source: repository\n  location: ../product-docs\n  index: README.md\n",
         DocumentationSettings("repository", "../product-docs", "README.md")),
        ("documentation:\n  source: wiki\n  location: https://wiki.example/team\n  index: Home\n",
         DocumentationSettings("wiki", "https://wiki.example/team", "Home")),
    ],
)
def test_documentation_location_is_loaded(tmp_path: Path, configuration: str,
                                          expected: DocumentationSettings) -> None:
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit" / "project.yaml").write_text(configuration)
    assert load_settings(tmp_path).documentation == expected


@pytest.mark.parametrize(
    "configuration",
    [
        "documentation: []\n",
        "documentation:\n  source: unknown\n  location: docs\n",
        "documentation:\n  source: repository\n  location: /private/docs\n",
        "documentation:\n  source: wiki\n  location: /wiki\n",
        "documentation:\n  source: wiki\n  location: https://user:password@wiki.example\n",
        "documentation:\n  source: repository\n  location: docs\n  required: maybe\n",
    ],
)
def test_invalid_documentation_configuration_is_rejected(tmp_path: Path, configuration: str) -> None:
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit" / "project.yaml").write_text(configuration)
    with pytest.raises(ValidationError):
        load_settings(tmp_path)


def test_eval_dataset_covers_every_area_and_passes() -> None:
    from devtools.runtime.evals import load_scenarios, run_scenarios
    dataset = Path(__file__).resolve().parents[2] / "docs" / "agentic-architecture" / "evals"
    report = run_scenarios(load_scenarios(dataset))
    assert {r["area"] for r in report["results"]} >= {"INIT", "DEV", "INT", "QA"}
    assert report["score"] == 1.0, [r for r in report["results"] if not r["passed"]]
