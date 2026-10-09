from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from devtools.cli import main

from .helpers import result


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def _invoke(runner: CliRunner, project: Path, *args: str, input: str | None = None):
    return runner.invoke(main, [*args[:1], "--project-dir", str(project), *args[1:]], input=input)


def _start(runner: CliRunner, project: Path, branch: str = "feature/us-1") -> str:
    out = _invoke(runner, project, "run", "start", "--us", "US-1", "--branch", branch, "--json")
    assert out.exit_code == 0, out.output
    return json.loads(out.output)["run_id"]


def test_run_lifecycle_through_the_cli(runner, tmp_path):
    run_id = _start(runner, tmp_path)

    status = json.loads(_invoke(runner, tmp_path, "run", "status", "--json").output)
    assert status["run_id"] == run_id and status["step"] == "DISCOVER"

    contract = json.loads(_invoke(runner, tmp_path, "run", "next", "--json").output)
    assert contract["required_gates"] == ["project_inventory"]

    rejected = _invoke(runner, tmp_path, "run", "checkpoint", run_id, "--result", "-",
                       input=json.dumps(result(run_id, "INIT.DISCOVER", gates=[])))
    assert rejected.exit_code == 1 and "project_inventory" in rejected.output

    accepted = _invoke(runner, tmp_path, "run", "checkpoint", run_id, "--result", "-", "--json",
                       input=json.dumps(result(run_id, "INIT.DISCOVER")))
    assert accepted.exit_code == 0, accepted.output
    assert json.loads(accepted.output)["current_state"] == "INIT.STACK_DETECT"

    assert _invoke(runner, tmp_path, "run", "pause", "--note", "fin de jornada").exit_code == 0
    assert "paused" in _invoke(runner, tmp_path, "run", "list").output
    assert _invoke(runner, tmp_path, "run", "resume").exit_code == 0
    assert _invoke(runner, tmp_path, "run", "abort", "--reason", "x").exit_code == 0
    assert "no hay ningún run abierto" in _invoke(runner, tmp_path, "run", "status").output


def test_checkpoint_reads_result_from_a_file(runner, tmp_path):
    run_id = _start(runner, tmp_path)
    path = tmp_path / "r.json"
    path.write_text(json.dumps(result(run_id, "INIT.DISCOVER")))
    assert _invoke(runner, tmp_path, "run", "checkpoint", run_id, "--result", str(path)).exit_code == 0


def test_checkpoint_with_invalid_json_fails_cleanly(runner, tmp_path):
    run_id = _start(runner, tmp_path)
    out = _invoke(runner, tmp_path, "run", "checkpoint", run_id, "--result", "-", input="{no json")
    assert out.exit_code == 1 and "no se pudo leer" in out.output


def test_start_refuses_protected_branch(runner, tmp_path):
    out = _invoke(runner, tmp_path, "run", "start", "--us", "US-1", "--branch", "develop")
    assert out.exit_code == 1 and "protegida" in out.output


def test_start_uses_current_git_branch(runner, tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "develop"], cwd=tmp_path, check=True)
    refused = _invoke(runner, tmp_path, "run", "start", "--us", "US-1")
    assert refused.exit_code == 1 and "protegida" in refused.output
    subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/feature/x"], cwd=tmp_path, check=True)
    assert _invoke(runner, tmp_path, "run", "start", "--us", "US-1").exit_code == 0


def test_disabled_project_cannot_start_runs(runner, tmp_path):
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit" / "project.yaml").write_text("agent:\n  enabled: false\n")
    out = _invoke(runner, tmp_path, "run", "start", "--us", "US-1", "--branch", "feature/x")
    assert out.exit_code == 1 and "desactivado" in out.output
    assert _invoke(runner, tmp_path, "policy", "status").exit_code == 3


def test_invalid_project_config_is_reported(runner, tmp_path):
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit" / "project.yaml").write_text("agent:\n  data_policy: whatever\n")
    out = _invoke(runner, tmp_path, "run", "start", "--us", "US-1", "--branch", "feature/x")
    assert out.exit_code == 1 and "data_policy" in out.output


def test_policy_status_reports_defaults(runner, tmp_path):
    out = _invoke(runner, tmp_path, "policy", "status", "--json")
    assert out.exit_code == 0 and json.loads(out.output)["enabled"] is True


def test_policy_check_exit_codes(runner, tmp_path):
    rules = tmp_path / ".devkit" / "policies"
    rules.mkdir(parents=True)
    (rules / "access.rules").write_text("approve libs.toml\n")
    assert _invoke(runner, tmp_path, "policy", "check", "src/A.kt").exit_code == 0
    assert _invoke(runner, tmp_path, "policy", "check", "libs.toml").exit_code == 2
    assert _invoke(runner, tmp_path, "policy", "check", ".gitlab-ci.yml").exit_code == 3
    assert _invoke(runner, tmp_path, "policy", "check", ".env", "--op", "read").exit_code == 3


def test_policy_explain_shows_both_operations(runner, tmp_path):
    out = _invoke(runner, tmp_path, "policy", "explain", ".gitlab-ci.yml")
    assert "read" in out.output and "write" in out.output and "suelo" in out.output


def test_policy_reads_rules_from_the_base_ref_not_the_working_tree(runner, tmp_path):
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", "-b", "develop"], cwd=tmp_path, check=True)
    rules = tmp_path / ".devkit" / "policies" / "access.rules"
    rules.parent.mkdir(parents=True)
    rules.write_text("protect src/**\n")
    subprocess.run([*git, "add", "."], cwd=tmp_path, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "reglas"], cwd=tmp_path, check=True)
    rules.write_text("allow src/**\n")  # el agente intenta relajar sus propias reglas

    assert _invoke(runner, tmp_path, "policy", "check", "src/A.kt").exit_code == 0
    assert _invoke(runner, tmp_path, "policy", "check", "src/A.kt", "--base-ref", "develop").exit_code == 3


def test_invalid_rules_file_is_reported(runner, tmp_path):
    rules = tmp_path / ".devkit" / "policies"
    rules.mkdir(parents=True)
    (rules / "access.rules").write_text("denegar x\n")
    out = _invoke(runner, tmp_path, "policy", "check", "x")
    assert out.exit_code == 1 and "línea 1" in out.output
