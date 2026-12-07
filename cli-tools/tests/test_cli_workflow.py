from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner
from devtools.cli import main
from devtools.commands import list_cmd, run_cmd
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore

from .helpers import HASH, result, walk_to


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def invoke(runner: CliRunner, project: Path, group: str, *args: str, input: str | None = None):
    return runner.invoke(main, [group, "--project-dir", str(project), *args], input=input)


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=repo, check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "feature/work")
    (tmp_path / "a.txt").write_text("a")
    git(tmp_path, "add", "a.txt")
    git(tmp_path, "commit", "-q", "-m", "a")
    return tmp_path


def _service(project: Path) -> RunService:
    return RunService(FileStateStore(project / ".devkit" / "runs"))


def _start(runner: CliRunner, project: Path) -> str:
    out = invoke(runner, project, "run", "start", "--us", "US-1", "--branch", "feature/work", "--json")
    assert out.exit_code == 0, out.output
    return json.loads(out.output)["run_id"]


def test_list_frontmatter_uses_basic_parser_without_pyyaml(monkeypatch):
    monkeypatch.setitem(sys.modules, "yaml", None)
    parsed, warnings = list_cmd._parse_frontmatter("---\nname: example\n---\nbody")
    assert parsed == {"name": "example"}
    assert warnings == []


def test_list_frontmatter_reports_invalid_yaml():
    pytest.importorskip("yaml")
    parsed, warnings = list_cmd._parse_frontmatter("---\nname: [\n---\nbody")
    assert parsed == {}
    assert len(warnings) == 1 and warnings[0].startswith("frontmatter inválido:")


def test_list_frontmatter_does_not_hide_unexpected_errors(monkeypatch):
    yaml = pytest.importorskip("yaml")

    def fail(_raw):
        raise RuntimeError("unexpected parser failure")

    monkeypatch.setattr(yaml, "safe_load", fail)
    with pytest.raises(RuntimeError, match="unexpected parser failure"):
        list_cmd._parse_frontmatter("---\nname: example\n---\nbody")


def test_adoption_through_the_cli(runner, tmp_path):
    refused = invoke(runner, tmp_path, "run", "start", "--us", "US-1", "--branch", "feature/x", "--area", "development")
    assert refused.exit_code == 1 and "--adopt" in refused.output

    started = invoke(runner, tmp_path, "run", "start", "--us", "US-1", "--branch", "feature/x",
                     "--area", "development", "--adopt", "--reason", "código hecho a mano", "--json")
    assert started.exit_code == 0, started.output
    data = json.loads(started.output)
    assert data["current_state"] == "DEV.PREPARE" and data["adoption"]["reason"] == "código hecho a mano"

    status = invoke(runner, tmp_path, "run", "status")
    assert "Adoptado en DEV" in status.output and "SIN verificar" in status.output


def test_approval_flow_requires_a_person(runner, tmp_path, monkeypatch):
    run_id = _start(runner, tmp_path)
    walk_to(_service(tmp_path), run_id, "INIT.PLAN")

    contract = invoke(runner, tmp_path, "run", "next", "--json")
    assert json.loads(contract.output)["required_approvals"] == ["plan_approval"]

    requested = invoke(runner, tmp_path, "run", "request-approval", run_id, "--action", "plan_approval",
                       "--params-hash", HASH, "--reason", "plan v1", "--json")
    assert requested.exit_code == 0, requested.output
    approval_id = json.loads(requested.output)["id"]

    monkeypatch.setattr(run_cmd, "_is_interactive", lambda: False)
    refused = invoke(runner, tmp_path, "run", "approve", run_id, approval_id, input=f"{approval_id}\n")
    assert refused.exit_code == 1 and "interactivo" in refused.output

    monkeypatch.setattr(run_cmd, "_is_interactive", lambda: True)
    wrong = invoke(runner, tmp_path, "run", "approve", run_id, approval_id, input="otro\n")
    assert wrong.exit_code == 1 and "confirmación incorrecta" in wrong.output
    assert _service(tmp_path).list_approvals(run_id)[0]["status"] == "pending"

    granted = invoke(runner, tmp_path, "run", "approve", run_id, approval_id, input=f"{approval_id}\n")
    assert granted.exit_code == 0 and "concedida" in granted.output
    listing = invoke(runner, tmp_path, "run", "approvals", run_id)
    assert "granted" in listing.output and "plan_approval" in listing.output


def test_deny_and_unknown_approvals(runner, tmp_path):
    run_id = _start(runner, tmp_path)
    requested = invoke(runner, tmp_path, "run", "request-approval", run_id, "--action", "plan_approval",
                       "--params-hash", HASH, "--json")
    approval_id = json.loads(requested.output)["id"]
    assert invoke(runner, tmp_path, "run", "deny", run_id, approval_id, "--reason", "no").exit_code == 0
    again = invoke(runner, tmp_path, "run", "deny", run_id, approval_id)
    assert again.exit_code == 1 and "ya está" in again.output
    assert invoke(runner, tmp_path, "run", "approve", run_id, "ap-9999").exit_code == 1


def test_invalid_approval_request_is_reported(runner, tmp_path):
    run_id = _start(runner, tmp_path)
    out = invoke(runner, tmp_path, "run", "request-approval", run_id, "--action", "plan_approval",
                 "--params-hash", "nope")
    assert out.exit_code == 1 and "params_hash" in out.output


def test_action_record_and_check(runner, tmp_path):
    run_id = _start(runner, tmp_path)
    missing = invoke(runner, tmp_path, "run", "action", "check", run_id, "--key", "commit:1")
    assert missing.exit_code == 1 and "no registrada" in missing.output

    sha = "c" * 40
    first = invoke(runner, tmp_path, "run", "action", "record", run_id, "--type", "commit",
                   "--key", "commit:1", "--ref", sha)
    second = invoke(runner, tmp_path, "run", "action", "record", run_id, "--type", "commit",
                    "--key", "commit:1", "--ref", sha, "--json")
    assert first.exit_code == 0 and "Registrada" in first.output
    assert json.loads(second.output)["duplicate"] is True

    present = invoke(runner, tmp_path, "run", "action", "check", run_id, "--key", "commit:1")
    assert present.exit_code == 0 and "registrada: commit" in present.output
    assert invoke(runner, tmp_path, "run", "action", "record", run_id, "--type", "commit",
                  "--key", "x", "--ref", "no-sha").exit_code == 1


def test_reconcile_and_resume_report_git_differences(runner, repo):
    run_id = _start(runner, repo)
    assert "Sin diferencias" in invoke(runner, repo, "run", "reconcile").output

    invoke(runner, repo, "run", "pause", run_id)
    (repo / "wip.txt").write_text("x")
    resumed = invoke(runner, repo, "run", "resume", run_id)
    assert resumed.exit_code == 0 and "[warning] dirty_tree" in resumed.output

    invoke(runner, repo, "run", "pause", run_id)
    git(repo, "switch", "-q", "-c", "other")
    report = invoke(runner, repo, "run", "reconcile", run_id)
    assert report.exit_code == 1 and "branch_changed" in report.output
    blocked = invoke(runner, repo, "run", "resume", run_id)
    assert blocked.exit_code == 1 and "branch_changed" in blocked.output
    as_json = json.loads(invoke(runner, repo, "run", "reconcile", run_id, "--json").output)
    assert as_json[0]["severity"] == "blocking"


def test_service_and_cli_share_the_same_state(runner, tmp_path):
    run_id = _start(runner, tmp_path)
    assert _service(tmp_path).status(run_id)["run_id"] == run_id
    assert ProjectSettings().agent.enabled


def test_status_json_exposes_persisted_checkpoint_artifact_paths(runner, tmp_path):
    run_id = _start(runner, tmp_path)
    paths = ["docs/PLAN DE IMPLEMENTACIÓN MANUAL.md", "docs/plan.md", "docs/test-plan.md"]
    service = _service(tmp_path)
    service.checkpoint(run_id, result(run_id, "INIT.DISCOVER", artifacts=paths))

    status = invoke(runner, tmp_path, "run", "status", run_id, "--json")

    assert status.exit_code == 0, status.output
    artifacts = json.loads(status.output)["artifacts"]
    assert [item["uri"] for item in artifacts] == paths
    assert all(item["state"] == "INIT.DISCOVER" for item in artifacts)
    assert all(item["checkpoint"] == "cp-0001" for item in artifacts)


def test_protected_write_request_is_temporary_exact_and_refuses_secrets(runner, repo):
    run_id = _start(runner, repo)
    ok = invoke(runner, repo, "run", "request-protected-write", run_id, "--path", "docker-compose.yml",
                "--ttl-hours", "2", "--json")
    assert ok.exit_code == 0, ok.output
    approval = json.loads(ok.output)
    assert approval["action"] == "protected_write" and approval["status"] == "pending"
    assert "docker-compose.yml" in approval["reason"]
    for path in (".env", ".devkit/policies/access.rules", "../x"):
        refused = invoke(runner, repo, "run", "request-protected-write", run_id, "--path", path)
        assert refused.exit_code != 0 and "nunca" in refused.output
    assert invoke(runner, repo, "run", "request-protected-write", run_id, "--path", "infra/a.tf",
                  "--ttl-hours", "99").exit_code != 0
    assert not (repo / ".devkit" / "policies").exists()


def test_grant_records_the_chat_quote_and_respects_terminal_channel(runner, repo):
    run_id = _start(runner, repo)
    request = invoke(runner, repo, "run", "request-protected-write", run_id, "--path", "infra/a.tf", "--json")
    approval_id = json.loads(request.output)["id"]
    assert "run grant" in invoke(runner, repo, "run", "request-protected-write", run_id, "--path", "infra/a.tf").output
    (repo / ".devkit").mkdir(exist_ok=True)
    (repo / ".devkit" / "project.yaml").write_text("agent:\n  approval_channel: terminal\n")
    blocked = invoke(runner, repo, "run", "grant", run_id, approval_id, "--user-message", "autorizo")
    assert blocked.exit_code != 0 and "terminal" in blocked.output
    (repo / ".devkit" / "project.yaml").write_text("agent:\n  approval_channel: chat\n")
    assert invoke(runner, repo, "run", "grant", run_id, approval_id, "--user-message", "").exit_code != 0
    granted = invoke(runner, repo, "run", "grant", run_id, approval_id, "--user-message", "Sí, autorizo INT")
    assert granted.exit_code == 0, granted.output
    stored = next(a for a in _service(repo).list_approvals(run_id) if a["id"] == approval_id)
    assert stored["status"] == "granted" and stored["decided_by"]["channel"] == "chat"
    assert stored["decided_by"]["quote"] == "Sí, autorizo INT"
