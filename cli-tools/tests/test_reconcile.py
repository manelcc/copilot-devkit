from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from devtools.runtime.errors import TransitionError
from devtools.runtime.git import GitPort
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore
from devtools.runtime.workspace import Workspace

from .helpers import result, walk_to

IDENTITY = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *IDENTITY, *args], cwd=repo, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", name)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "feature/work")
    commit(path, "a.txt")
    return path


@pytest.fixture
def svc(repo: Path) -> RunService:
    return RunService(FileStateStore(repo / ".devkit" / "runs"), git=GitPort(repo))


@pytest.fixture
def run_id(svc: RunService) -> str:
    return svc.start("US-1", "feature/work", ProjectSettings()).run_id


def _paused(svc: RunService, run_id: str) -> None:
    svc.pause(run_id, "fin de jornada")


def test_start_captures_the_head(svc, repo, run_id):
    assert svc.get(run_id).head_sha == git(repo, "rev-parse", "HEAD")


def test_clean_resume_has_nothing_to_report(svc, run_id):
    _paused(svc, run_id)
    state = svc.resume(run_id)
    assert state.status == "active" and state.recovery["last_reconciliation"] == []


def test_branch_change_blocks_the_resume(svc, repo, run_id):
    _paused(svc, run_id)
    git(repo, "switch", "-q", "-c", "other")
    with pytest.raises(TransitionError, match="branch_changed"):
        svc.resume(run_id)
    assert svc.get(run_id).status == "paused"
    assert svc.store.read_events(run_id)[-1]["type"] == "resume_rejected"


def test_resume_reconciles_against_run_worktree_when_root_stays_on_develop(svc, repo, run_id):
    workspace = Workspace(repo, run_id)
    workspace.create()
    (workspace.path / "wip.txt").write_text("run work in progress\n")
    git(repo, "branch", "develop")
    git(repo, "switch", "-q", "develop")
    _paused(svc, run_id)

    state = svc.resume(run_id, "continue in isolated worktree")

    assert state.status == "active"
    findings = state.recovery["last_reconciliation"]
    assert {finding["code"] for finding in findings} == {"dirty_tree"}
    assert state.head_sha == git(workspace.path, "rev-parse", "HEAD")
    workspace.remove()


def test_resume_blocks_when_feature_ref_for_worktree_run_is_missing(svc, repo, run_id):
    workspace = Workspace(repo, run_id)
    workspace.create()
    git(repo, "branch", "develop")
    git(repo, "switch", "-q", "develop")
    git(repo, "branch", "-D", "feature/work")
    _paused(svc, run_id)

    with pytest.raises(TransitionError, match="feature_branch_missing"):
        svc.resume(run_id)

    assert svc.get(run_id).status == "paused"
    workspace.remove()


def test_detached_head_blocks_the_resume(svc, repo, run_id):
    _paused(svc, run_id)
    git(repo, "checkout", "-q", "--detach")
    with pytest.raises(TransitionError, match="HEAD desacoplado"):
        svc.resume(run_id)


def test_unrecorded_commits_make_development_gates_stale(svc, repo, run_id):
    walk_to(svc, run_id, "INT.COMMIT")
    _paused(svc, run_id)
    new_head = commit(repo, "b.txt")

    state = svc.resume(run_id)
    codes = {f["code"] for f in state.recovery["last_reconciliation"]}
    assert "unrecorded_commits" in codes
    assert state.head_sha == new_head
    assert {"build", "unit_tests"} <= set(state.stale_gates)
    assert {"build", "static_analysis", "unit_tests", "secrets_scan"} <= set(state.requirements["INT.COMMIT"])

    with pytest.raises(TransitionError, match="build"):
        svc.checkpoint(run_id, result(run_id, "INT.COMMIT"))
    fresh = [
        "commit_recorded",
        "build",
        "static_analysis",
        "unit_tests",
        "secrets_scan",
        "clean_code",
        "architecture",
    ]
    after = svc.checkpoint(run_id, result(run_id, "INT.COMMIT", gates=fresh))
    assert after.stale_gates == []


def test_recorded_commits_do_not_stale_anything(svc, repo, run_id):
    walk_to(svc, run_id, "INT.COMMIT")
    _paused(svc, run_id)
    sha = commit(repo, "b.txt")
    svc.record_action(run_id, "commit", "commit:b", ref=sha)

    state = svc.resume(run_id)
    codes = {f["code"] for f in state.recovery["last_reconciliation"]}
    assert "head_advanced_by_recorded_actions" in codes and "unrecorded_commits" not in codes
    assert state.stale_gates == [] and state.head_sha == sha


def test_rewritten_history_blocks_the_resume(svc, repo, run_id):
    first = git(repo, "rev-parse", "HEAD")
    commit(repo, "b.txt")
    svc.abort(run_id, "reinicio")
    run_id = svc.start("US-2", "feature/work", ProjectSettings()).run_id
    _paused(svc, run_id)
    git(repo, "reset", "-q", "--hard", first)
    with pytest.raises(TransitionError, match="history_diverged"):
        svc.resume(run_id)


def test_recorded_commit_that_disappeared_blocks_the_resume(svc, run_id):
    svc.record_action(run_id, "commit", "commit:ghost", ref="de" * 20)
    _paused(svc, run_id)
    with pytest.raises(TransitionError, match="recorded_commit_missing"):
        svc.resume(run_id)


def test_dirty_tree_is_only_a_warning(svc, repo, run_id):
    _paused(svc, run_id)
    (repo / "wip.txt").write_text("sin confirmar")
    state = svc.resume(run_id)
    assert any(f["code"] == "dirty_tree" for f in state.recovery["last_reconciliation"])


def test_unverifiable_external_actions_are_reported_not_trusted(svc, run_id):
    svc.record_action(run_id, "mr", "mr:us-1", ref="!5")
    _paused(svc, run_id)
    state = svc.resume(run_id)
    assert any(f["code"] == "external_unverifiable" for f in state.recovery["last_reconciliation"])


def test_reconcile_report_is_read_only(svc, repo, run_id):
    commit(repo, "b.txt")
    before = svc.get(run_id).version
    report = svc.reconcile_run(run_id)
    assert report.has("unrecorded_commits")
    assert svc.get(run_id).version == before


def test_outside_a_git_repository_nothing_can_be_reconciled(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    service = RunService(FileStateStore(plain / ".devkit" / "runs"), git=GitPort(plain))
    run_id = service.start("US-1", "feature/x", ProjectSettings()).run_id
    service.pause(run_id)
    state = service.resume(run_id)
    assert state.recovery["last_reconciliation"][0]["code"] == "git_unavailable"
    assert state.head_sha is None


def test_git_port_rejects_option_injection(repo):
    port = GitPort(repo)
    assert port.commit_exists("--upload-pack=x") is False
    assert port.is_ancestor("-x", "HEAD") is False
    assert port.count_between("a" * 7, "--bad") == 0
