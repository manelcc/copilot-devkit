"""INIT crea la rama de feature (`run start --create-branch`)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime.branching import feature_branch_name
from devtools.runtime.errors import ValidationError


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "develop")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "i")
    return tmp_path


def start(repo: Path, *extra: str):
    return CliRunner().invoke(main, ["run", "--project-dir", str(repo), "start", "--us", "US-123", "--json", *extra])


@pytest.mark.parametrize("us,slug,expected", [
    ("US-123", "", "feature/us-123"),
    ("US-05", "Adaptador CardioScore", "feature/us-05-adaptador-cardioscore"),
    ("US-013-PLUS", "x", "feature/us-013-plus-x"),
    ("US-01F", "", "feature/us-01f"),
])
def test_branch_name(us: str, slug: str, expected: str) -> None:
    assert feature_branch_name(us, slug) == expected


@pytest.mark.parametrize("invalid", ["22", "#22", "US-22.0", "!!!"])
def test_tracker_issue_id_is_not_accepted_as_user_story_key(invalid: str) -> None:
    with pytest.raises(ValidationError):
        feature_branch_name(invalid, "")


def test_start_on_develop_without_flag_is_still_refused(repo: Path) -> None:
    assert start(repo).exit_code != 0 and git(repo, "branch", "--show-current") == "develop"


def test_create_branch_from_develop_starts_run(repo: Path) -> None:
    result = start(repo, "--create-branch", "--us-key", "US-123", "--slug", "login")
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["branch"] == "feature/us-123-login" and data["branch_created"] is True
    assert git(repo, "branch", "--show-current") == "feature/us-123-login"


def test_create_branch_never_uses_tracker_iid(repo: Path) -> None:
    result = CliRunner().invoke(
        main,
        ["run", "--project-dir", str(repo), "start", "--us", "22", "--create-branch", "--us-key", "US-05", "--json"],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["branch"] == "feature/us-05"


def test_create_branch_rejects_tracker_iid_without_story_key(repo: Path) -> None:
    result = CliRunner().invoke(
        main, ["run", "--project-dir", str(repo), "start", "--us", "22", "--create-branch", "--json"]
    )
    assert result.exit_code != 0
    assert "clave textual de US no válida" in result.output
    assert git(repo, "branch", "--show-current") == "develop"


def test_dirty_tree_blocks_branch_creation(repo: Path) -> None:
    (repo / "a.txt").write_text("x")
    git(repo, "add", "a.txt")
    assert start(repo, "--create-branch").exit_code != 0
    assert git(repo, "branch", "--show-current") == "develop"


def test_existing_branch_is_not_overwritten(repo: Path) -> None:
    git(repo, "branch", "feature/us-123")
    result = start(repo, "--create-branch")
    assert result.exit_code != 0 and "ya existe" in result.output


def test_missing_base_and_exclusive_flags(repo: Path) -> None:
    assert "no existe" in start(repo, "--create-branch", "--base", "nope").output
    assert start(repo, "--create-branch", "--branch", "feature/x").exit_code != 0


def test_failed_run_start_rolls_branch_back(repo: Path) -> None:
    (repo / ".devkit").mkdir()
    (repo / ".devkit" / "project.yaml").write_text("agent:\n  enabled: false\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "cfg")
    assert start(repo, "--create-branch").exit_code != 0
    assert git(repo, "branch", "--show-current") == "develop"
    assert "feature/us-123" not in git(repo, "branch", "--list")


def test_config_init_dry_run_then_write_and_no_overwrite(tmp_path: Path) -> None:
    run = lambda *a: CliRunner().invoke(main, ["config", "init", "--project-dir", str(tmp_path), *a])  # noqa: E731
    assert run().exit_code == 0 and not (tmp_path / ".devkit" / "project.yaml").exists()
    assert run("--write").exit_code == 0
    assert "mode: runtime" in (tmp_path / ".devkit" / "project.yaml").read_text()
    again = run("--write")
    assert again.exit_code != 0 and "ya existe" in again.output
