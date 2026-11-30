from __future__ import annotations

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event

import pytest
import yaml

from devtools.runtime.errors import PolicyViolation, ValidationError
from devtools.runtime.git import GitPort
from devtools.runtime.models import RunState
from devtools.runtime.observability import validate_events
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.repositories import RepositoryCoordinator, snapshot_repositories
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore

_IDENTITY = (
    "-c", "user.name=Repository Test", "-c", "user.email=repository-test@example.invalid",
    "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
)


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *_IDENTITY, *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def config(path: Path, repository: dict) -> None:
    target = path / ".devkit" / "project.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump({"repository": repository}, sort_keys=False), encoding="utf-8")


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, hours: int) -> None:
        self.now += timedelta(hours=hours)


@pytest.fixture
def project(tmp_path: Path) -> tuple[Path, Path, Path]:
    coordinator = tmp_path / "coordinator"
    alpha, beta = tmp_path / "alpha", tmp_path / "beta"
    coordinator.mkdir()
    for repo, base in ((alpha, "stable"), (beta, "develop")):
        repo.mkdir()
        git(repo, "init", "-q", "-b", base)
        (repo / "source.txt").write_text(f"initial {base}\n", encoding="utf-8")
        git(repo, "add", "source.txt")
        git(repo, "commit", "-q", "-m", "initial")
    git(alpha, "branch", "develop")
    git(alpha, "remote", "add", "origin", "https://user:example@example.invalid/repository.git")
    config(coordinator, {
        "repos": {"alpha": "../alpha", "beta": "../beta"},
        "protected_branches": ["coordinator/*"],
    })
    config(alpha, {"base_branch": "stable", "protected_branches": ["stable", "local/*"]})
    return coordinator, alpha, beta


@pytest.fixture
def context(project: tuple[Path, Path, Path]) -> tuple[RepositoryCoordinator, str, Clock]:
    project_dir, _, _ = project
    coordinator = RepositoryCoordinator(project_dir)
    clock = Clock()
    coordinator._service._clock = clock
    run_id = "run-multirepo-001"
    now = clock.now.isoformat()
    state = RunState(
        run_id=run_id, work_item_id="US-1", branch="develop", status="active",
        current_state="INIT.PLAN", created_at=now, updated_at=now, schema_version=2,
        repositories=snapshot_repositories(project_dir, (), "develop"),
    )
    coordinator.store.create(state)
    return coordinator, run_id, clock


def grant(
    context: tuple[RepositoryCoordinator, str, Clock], repo_id: str, branch: str, ttl_hours: int = 24
) -> dict:
    coordinator, run_id, _ = context
    requested = coordinator.request_branch(run_id, repo_id, branch, ttl_hours)
    coordinator._service.decide_approval(
        run_id, requested["id"], True, {"user": "tester", "interactive": True}
    )
    return requested


def test_snapshot_freezes_two_roots_effective_policy_and_local_base(project):
    project_dir, alpha, beta = project
    snapshot = snapshot_repositories(project_dir, (), "develop")

    assert set(snapshot) == {"alpha", "beta"}
    assert snapshot["alpha"] == {
        "root": str(alpha.resolve()),
        "git_common_dir": str((alpha / ".git").resolve()),
        "base_branch": "stable",
        "base_sha": git(alpha, "rev-parse", "stable"),
        "protected_branches": sorted({
            "develop", "main", "master", "release/*", "coordinator/*", "stable", "local/*",
        }),
        "branch": None,
        "checkout": None,
        "status": "pending",
        "default_base": "develop",
    }
    assert snapshot["beta"]["root"] == str(beta.resolve())
    assert snapshot["beta"]["base_branch"] == "develop"
    assert snapshot["beta"]["base_sha"] == git(beta, "rev-parse", "develop")
    assert set(snapshot_repositories(project_dir, ("beta",), "develop")) == {"beta"}
    assert "example.invalid" not in json.dumps(snapshot)
    assert "https://" not in json.dumps(snapshot)


def test_real_run_service_accepts_snapshot_and_reconciles_worktrees(context, project):
    coordinator, _, _ = context
    snapshot = snapshot_repositories(project[0], (), "develop")
    state = coordinator._service.start("US-2", "multirepo", ProjectSettings(), repositories=snapshot)
    assert state.schema_version == 2
    approval = coordinator.request_branch(state.run_id, "alpha", "feature/service")
    coordinator._service.decide_approval(
        state.run_id, approval["id"], True, {"user": "tester", "interactive": True}
    )
    result = coordinator.create_branch(state.run_id, "alpha", "feature/service", approval["id"])
    assert result["status"] == "ready"
    assert not coordinator._service.reconcile_run(state.run_id).blocking


@pytest.mark.parametrize("names", [("alpha", "alpha"), ("../alpha",), ("missing",), ("CON",)])
def test_snapshot_rejects_duplicate_unsafe_and_unknown_ids(project, names):
    with pytest.raises(ValidationError):
        snapshot_repositories(project[0], names, "develop")


def test_snapshot_rejects_duplicate_yaml_ids(project):
    target = project[0] / ".devkit" / "project.yaml"
    target.write_text("repository:\n  repos:\n    alpha: ../alpha\n    alpha: ../beta\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        snapshot_repositories(project[0], (), "develop")


def test_snapshot_rejects_absolute_url_and_non_git_paths(project):
    project_dir, alpha, _ = project
    for path in (str(alpha), "https://user:example@example.invalid/repo", "../missing"):
        config(project_dir, {"repos": {"alpha": path}})
        with pytest.raises(ValidationError):
            snapshot_repositories(project_dir, (), "develop")


def test_snapshot_does_not_persist_credential_urls_in_policy(project):
    project_dir, alpha, _ = project
    config(alpha, {
        "base_branch": "stable",
        "protected_branches": ["https://user:example@example.invalid/repository"],
    })
    with pytest.raises(ValidationError) as error:
        snapshot_repositories(project_dir, (), "develop")
    assert "example.invalid" not in str(error.value)


def test_snapshot_rejects_duplicate_git_common_dir_in_linked_worktrees(project):
    project_dir, alpha, _ = project
    linked = project_dir.parent / "linked"
    git(alpha, "worktree", "add", "-q", "-b", "feature/linked", str(linked), "stable")
    config(project_dir, {"repos": {"alpha": "../alpha", "linked": "../linked"}})

    with pytest.raises(ValidationError, match="common dir"):
        snapshot_repositories(project_dir, (), "develop")


@pytest.mark.parametrize(
    "branch",
    ["main", "develop", "release/1", "coordinator/release", "local/unsafe", "stable",
     "bad..name", "-invalid", "@{-1}", "invalid.lock"],
)
def test_request_rejects_protected_or_malformed_target_without_mutation(context, branch):
    coordinator, run_id, _ = context
    before = coordinator.store.load(run_id).to_dict()
    with pytest.raises((PolicyViolation, ValidationError)):
        coordinator.request_branch(run_id, "alpha", branch)
    assert coordinator.store.load(run_id).to_dict() == before


def test_approval_is_per_repository_and_bound_to_all_creation_parameters(context):
    coordinator, run_id, _ = context
    alpha = grant(context, "alpha", "feature/shared")
    beta = grant(context, "beta", "feature/shared")
    assert alpha["params_hash"] != beta["params_hash"]
    assert alpha["id"] != beta["id"]
    assert coordinator.request_branch(run_id, "alpha", "feature/shared")["id"] == alpha["id"]
    with pytest.raises(ValidationError, match="aprobacion"):
        coordinator.create_branch(run_id, "beta", "feature/shared", alpha["id"])
    with pytest.raises(ValidationError, match="aprobacion"):
        coordinator.create_branch(run_id, "alpha", "feature/different", alpha["id"])
    state = coordinator.store.load(run_id)
    assert all(repo["status"] == "pending" for repo in state.repositories.values())
    assert all(item["status"] == "granted" for item in state.approvals)
    policy_events = [e for e in coordinator.store.read_events(run_id) if e["type"] == "policy"]
    assert {e["payload"]["repo_id"] for e in policy_events} == {"alpha", "beta"}
    assert len(policy_events) == 2
    assert validate_events(coordinator.store.read_events(run_id)) == []


def test_request_and_creation_are_serialized_by_the_run_lock(context, monkeypatch):
    coordinator, run_id, _ = context
    first = grant(context, "alpha", "feature/first")
    request_entered, release_request, creation_saved = Event(), Event(), Event()
    original_request, original_save = RunService.request_approval, FileStateStore.save

    def delayed_request(self, run_id, action, params_hash, reason="", ttl_hours=24):
        if "feature/second" in reason:
            request_entered.set()
            if not release_request.wait(10):
                raise RuntimeError("request was not released")
        return original_request(self, run_id, action, params_hash, reason, ttl_hours)

    def watch_save(self, state, expected_version):
        if state.repositories and state.repositories["alpha"]["status"] == "creating":
            creation_saved.set()
        return original_save(self, state, expected_version)

    monkeypatch.setattr(RunService, "request_approval", delayed_request)
    monkeypatch.setattr(FileStateStore, "save", watch_save)
    with ThreadPoolExecutor(max_workers=2) as executor:
        requested = executor.submit(coordinator.request_branch, run_id, "alpha", "feature/second")
        try:
            assert request_entered.wait(5)
            created = executor.submit(
                coordinator.create_branch, run_id, "alpha", "feature/first", first["id"]
            )
            assert not creation_saved.wait(0.75)
        finally:
            release_request.set()
        assert requested.result(timeout=10)["status"] == "pending"
        assert created.result(timeout=10)["status"] == "ready"


@pytest.mark.parametrize("ttl", [0, 169, True, 1.5])
def test_request_rejects_invalid_ttl(context, ttl):
    coordinator, run_id, _ = context
    with pytest.raises(ValidationError, match="ttl_hours"):
        coordinator.request_branch(run_id, "alpha", "feature/ttl", ttl)


def test_expired_or_non_human_approval_cannot_create_worktree(context):
    coordinator, run_id, clock = context
    approval = grant(context, "alpha", "feature/expired", ttl_hours=1)
    clock.advance(2)
    with pytest.raises(ValidationError):
        coordinator.create_branch(run_id, "alpha", "feature/expired", approval["id"])
    other = coordinator.request_branch(run_id, "beta", "feature/bot")
    coordinator._service.decide_approval(run_id, other["id"], True, {"user": "bot", "interactive": False})
    with pytest.raises(ValidationError, match="humana"):
        coordinator.create_branch(run_id, "beta", "feature/bot", other["id"])
    assert not (coordinator.store._dir(run_id) / "worktrees").exists()


def test_branch_creation_is_isolated_and_preserves_user_checkouts(context, project):
    coordinator, run_id, _ = context
    _, alpha, beta = project
    hook_marker = alpha / "hook-ran.txt"
    hook = alpha / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/usr/bin/env python3\nopen({str(hook_marker)!r}, 'w').write('ran')\n", encoding="utf-8")
    hook.chmod(0o755)
    (alpha / "source.txt").write_text("uncommitted user changes\n", encoding="utf-8")
    (beta / "user-note.txt").write_text("user-owned\n", encoding="utf-8")
    alpha_approval = grant(context, "alpha", "feature/alpha")
    beta_approval = grant(context, "beta", "feature/beta")

    alpha_result = coordinator.create_branch(run_id, "alpha", "feature/alpha", alpha_approval["id"])
    beta_result = coordinator.create_branch(run_id, "beta", "feature/beta", beta_approval["id"])

    for result, repo, branch, approval in (
        (alpha_result, alpha, "feature/alpha", alpha_approval),
        (beta_result, beta, "feature/beta", beta_approval),
    ):
        checkout = Path(result["checkout"])
        assert checkout == coordinator.store._dir(run_id) / "worktrees" / result["repo_id"]
        assert result["status"] == "ready" and result["branch"] == branch
        assert git(checkout, "branch", "--show-current") == branch
        assert git(checkout, "rev-parse", "HEAD") == result["base_sha"]
        assert result["attempts"][-1]["approval_id"] == approval["id"]
        assert git(repo, "branch", "--show-current") == result["base_branch"]
    assert (alpha / "source.txt").read_text(encoding="utf-8") == "uncommitted user changes\n"
    assert (beta / "user-note.txt").read_text(encoding="utf-8") == "user-owned\n"
    assert not hook_marker.exists()
    assert not coordinator.reconcile(coordinator.store.load(run_id)).blocking
    assert {a["repo_id"] for a in coordinator.store.read_actions(run_id)} == {"alpha", "beta"}
    assert [a["status"] for a in coordinator.store.load(run_id).approvals] == ["consumed", "consumed"]


def test_existing_branch_is_never_reused_or_removed(context, project):
    coordinator, run_id, _ = context
    alpha = project[1]
    approval = grant(context, "alpha", "feature/existing")
    git(alpha, "branch", "feature/existing", "stable")
    with pytest.raises(PolicyViolation, match="conflicto"):
        coordinator.create_branch(run_id, "alpha", "feature/existing", approval["id"])
    assert git(alpha, "rev-parse", "feature/existing") == git(alpha, "rev-parse", "stable")
    assert coordinator.store.load(run_id).approvals[0]["status"] == "granted"


def test_symlinked_worktree_parent_is_rejected_without_touching_target(context, project):
    coordinator, run_id, _ = context
    approval = grant(context, "alpha", "feature/symlink")
    target = project[0].parent / "other-user-files"
    target.mkdir()
    (target / "sentinel.txt").write_text("keep\n", encoding="utf-8")
    (coordinator.store._dir(run_id) / "worktrees").symlink_to(target, target_is_directory=True)
    with pytest.raises(PolicyViolation, match="no segura"):
        coordinator.create_branch(run_id, "alpha", "feature/symlink", approval["id"])
    assert sorted(p.name for p in target.iterdir()) == ["sentinel.txt"]
    assert coordinator.store.load(run_id).approvals[0]["status"] == "granted"


def test_corrupt_creation_history_fails_closed(context):
    coordinator, run_id, _ = context
    state = coordinator.store.load(run_id)
    state.repositories["alpha"]["attempts"] = "corrupt"
    coordinator.store.save(state, state.version)
    with pytest.raises(ValidationError, match="historial"):
        coordinator.request_branch(run_id, "alpha", "feature/corrupt")
    report = coordinator.reconcile(coordinator.store.load(run_id))
    assert any(f.code == "repository_invalid" and "[alpha]" in f.message for f in report.blocking)


def test_base_changes_after_approval_block_creation(context, project):
    coordinator, run_id, _ = context
    alpha = project[1]
    approval = grant(context, "alpha", "feature/stale")
    (alpha / "new.txt").write_text("new base\n", encoding="utf-8")
    git(alpha, "add", "new.txt")
    git(alpha, "commit", "-q", "-m", "advance base")
    with pytest.raises(PolicyViolation, match="base"):
        coordinator.create_branch(run_id, "alpha", "feature/stale", approval["id"])
    state = coordinator.store.load(run_id)
    assert state.repositories["alpha"]["status"] == "pending"
    assert state.approvals[0]["status"] == "granted"
    assert any(f.code == "base_changed" and "[alpha]" in f.message for f in coordinator.reconcile(state).blocking)


@pytest.mark.parametrize("change", ["policy", "root", "local_base_removed"])
def test_changed_configuration_cannot_reuse_approval(context, project, change):
    coordinator, run_id, _ = context
    project_dir, alpha, _ = project
    approval = grant(context, "alpha", "feature/config")
    if change == "policy":
        config(alpha, {"base_branch": "stable", "protected_branches": ["stable", "local/*", "feature/*"]})
    elif change == "root":
        config(project_dir, {"repos": {"alpha": "../beta", "beta": "../alpha"}})
    else:
        config(alpha, {"protected_branches": ["stable", "local/*"]})
    with pytest.raises(PolicyViolation):
        coordinator.create_branch(run_id, "alpha", "feature/config", approval["id"])
    assert coordinator.store.load(run_id).repositories["alpha"]["status"] == "pending"


def test_interrupted_after_git_recovers_expired_approval_and_preserves_dirty_files(context, monkeypatch):
    coordinator, run_id, clock = context
    approval = grant(context, "alpha", "feature/recover", ttl_hours=1)
    original = GitPort._run

    def crash_after_git(self, *args):
        result = original(self, *args)
        if args[:4] == ("-c", "core.hooksPath=/dev/null", "worktree", "add"):
            state = coordinator.store.load(run_id)
            assert state.repositories["alpha"]["status"] == "creating"
            assert state.approvals[0]["status"] == "consumed"
            assert result is not None and result.returncode == 0
            raise RuntimeError("simulated interruption after Git")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(GitPort, "_run", crash_after_git)
        with pytest.raises(RuntimeError, match="simulated interruption"):
            coordinator.create_branch(run_id, "alpha", "feature/recover", approval["id"])
    checkout = coordinator.store._dir(run_id) / "worktrees" / "alpha"
    (checkout / "source.txt").write_text("unsaved tracked changes\n", encoding="utf-8")
    (checkout / "untracked.txt").write_text("unsaved new file\n", encoding="utf-8")
    clock.advance(2)

    recovered = coordinator.create_branch(run_id, "alpha", "feature/recover", approval["id"])
    again = coordinator.create_branch(run_id, "alpha", "feature/recover", approval["id"])
    assert recovered == again
    assert recovered["status"] == "ready"
    assert (checkout / "source.txt").read_text(encoding="utf-8") == "unsaved tracked changes\n"
    assert (checkout / "untracked.txt").read_text(encoding="utf-8") == "unsaved new file\n"
    assert len(coordinator.store.read_actions(run_id)) == 1
    report = coordinator.reconcile(coordinator.store.load(run_id))
    assert not report.blocking
    assert any(f.code == "dirty_tree" and "[alpha]" in f.message for f in report.warnings)


def test_interrupted_before_git_can_be_reapproved_after_expiration(context, monkeypatch):
    coordinator, run_id, clock = context
    first = grant(context, "alpha", "feature/retry", ttl_hours=1)
    original = GitPort._run

    def crash_before_git(self, *args):
        if args[:4] == ("-c", "core.hooksPath=/dev/null", "worktree", "add"):
            raise RuntimeError("simulated interruption before Git")
        return original(self, *args)

    with monkeypatch.context() as patch:
        patch.setattr(GitPort, "_run", crash_before_git)
        with pytest.raises(RuntimeError):
            coordinator.create_branch(run_id, "alpha", "feature/retry", first["id"])
    clock.advance(2)
    with pytest.raises(ValidationError):
        coordinator.create_branch(run_id, "alpha", "feature/retry", first["id"])
    second = grant(context, "alpha", "feature/retry")
    result = coordinator.create_branch(run_id, "alpha", "feature/retry", second["id"])
    assert [item["approval_id"] for item in result["attempts"]] == [first["id"], second["id"]]
    assert [item["status"] for item in coordinator.store.load(run_id).approvals] == ["consumed", "consumed"]


def test_approval_expiring_after_intent_cannot_authorize_late_git_effect(context, project, monkeypatch):
    coordinator, run_id, clock = context
    first = grant(context, "alpha", "feature/deadline", ttl_hours=1)
    original = coordinator._require_current
    advanced = False

    def cross_deadline(repo_id, repo):
        nonlocal advanced
        original(repo_id, repo)
        if repo["status"] == "creating" and not advanced:
            clock.advance(2)
            advanced = True

    with monkeypatch.context() as patch:
        patch.setattr(coordinator, "_require_current", cross_deadline)
        with pytest.raises(ValidationError):
            coordinator.create_branch(run_id, "alpha", "feature/deadline", first["id"])
    assert not GitPort(project[1]).branch_exists("feature/deadline")
    assert coordinator.store.load(run_id).repositories["alpha"]["status"] == "creating"
    second = grant(context, "alpha", "feature/deadline")
    assert coordinator.create_branch(run_id, "alpha", "feature/deadline", second["id"])["status"] == "ready"


def test_interrupted_during_final_save_reuses_journal_without_duplicate_events(context, monkeypatch):
    coordinator, run_id, _ = context
    approval = grant(context, "alpha", "feature/journal")
    original = coordinator.store.save

    def interrupt_final_save(state, expected):
        if state.repositories["alpha"]["status"] == "ready":
            assert len(coordinator.store.read_actions(run_id)) == 1
            raise RuntimeError("simulated failure before final save")
        return original(state, expected)

    with monkeypatch.context() as patch:
        patch.setattr(coordinator.store, "save", interrupt_final_save)
        with pytest.raises(RuntimeError, match="final save"):
            coordinator.create_branch(run_id, "alpha", "feature/journal", approval["id"])
    assert coordinator.store.load(run_id).repositories["alpha"]["status"] == "creating"
    checkout = coordinator.store._dir(run_id) / "worktrees" / "alpha"
    (checkout / "later.txt").write_text("committed after the interruption\n", encoding="utf-8")
    git(checkout, "add", "later.txt")
    git(checkout, "commit", "-q", "-m", "preserve later work")
    result = coordinator.create_branch(run_id, "alpha", "feature/journal", approval["id"])
    assert result["status"] == "ready"
    assert (checkout / "later.txt").read_text(encoding="utf-8") == "committed after the interruption\n"
    assert coordinator.reconcile(coordinator.store.load(run_id)).has("unrecorded_commits")
    assert len(coordinator.store.read_actions(run_id)) == 1
    events = coordinator.store.read_events(run_id)
    assert sum(event["type"] == "action_recorded" for event in events) == 1


def test_recovery_rejects_unproven_worktree_created_from_a_different_sha(context, project, monkeypatch):
    coordinator, run_id, _ = context
    alpha = project[1]
    approval = grant(context, "alpha", "feature/wrong-base")
    original = GitPort._run

    def crash_before_git(self, *args):
        if args[:4] == ("-c", "core.hooksPath=/dev/null", "worktree", "add"):
            raise RuntimeError("interruption before Git")
        return original(self, *args)

    with monkeypatch.context() as patch:
        patch.setattr(GitPort, "_run", crash_before_git)
        with pytest.raises(RuntimeError):
            coordinator.create_branch(run_id, "alpha", "feature/wrong-base", approval["id"])
    base = git(alpha, "rev-parse", "stable")
    tree = git(alpha, "rev-parse", "stable^{tree}")
    other_sha = git(alpha, "commit-tree", tree, "-p", base, "-m", "different starting commit")
    checkout = coordinator.store._dir(run_id) / "worktrees" / "alpha"
    git(alpha, "worktree", "add", "-q", "-b", "feature/wrong-base", str(checkout), other_sha)
    (checkout / "wip.txt").write_text("preserve this work\n", encoding="utf-8")
    with pytest.raises(PolicyViolation, match="SHA aprobado"):
        coordinator.create_branch(run_id, "alpha", "feature/wrong-base", approval["id"])
    assert (checkout / "wip.txt").read_text(encoding="utf-8") == "preserve this work\n"
    assert git(checkout, "rev-parse", "HEAD") == other_sha
    assert any(f.code == "worktree_conflict" for f in coordinator.reconcile(coordinator.store.load(run_id)).blocking)


def test_conflicting_interrupted_worktree_fails_without_losing_changes(context, monkeypatch):
    coordinator, run_id, _ = context
    approval = grant(context, "alpha", "feature/conflict")
    original = GitPort._run

    def crash_after_git(self, *args):
        result = original(self, *args)
        if args[:4] == ("-c", "core.hooksPath=/dev/null", "worktree", "add"):
            raise RuntimeError("simulated interruption")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(GitPort, "_run", crash_after_git)
        with pytest.raises(RuntimeError):
            coordinator.create_branch(run_id, "alpha", "feature/conflict", approval["id"])
    checkout = coordinator.store._dir(run_id) / "worktrees" / "alpha"
    (checkout / "wip.txt").write_text("do not remove\n", encoding="utf-8")
    git(checkout, "switch", "-q", "-c", "feature/other")
    with pytest.raises(PolicyViolation, match="conflicto"):
        coordinator.create_branch(run_id, "alpha", "feature/conflict", approval["id"])
    assert (checkout / "wip.txt").read_text(encoding="utf-8") == "do not remove\n"
    assert git(checkout, "branch", "--show-current") == "feature/other"
    assert coordinator.reconcile(coordinator.store.load(run_id)).blocking


def test_reconcile_checks_actions_independently_per_repository(context):
    coordinator, run_id, _ = context
    for repo_id in ("alpha", "beta"):
        branch = f"feature/{repo_id}"
        approval = grant(context, repo_id, branch)
        coordinator.create_branch(run_id, repo_id, branch, approval["id"])
    alpha_checkout = coordinator.store._dir(run_id) / "worktrees" / "alpha"
    (alpha_checkout / "wip.txt").write_text("keep\n", encoding="utf-8")
    coordinator.store.append_action(run_id, {
        "key": "commit:beta:missing", "type": "commit", "repo_id": "beta", "ref": "f" * 40,
    })
    state = coordinator.store.load(run_id)
    before = state.to_dict()
    report = coordinator.reconcile(state)
    assert any(f.code == "recorded_commit_missing" and "[beta]" in f.message for f in report.blocking)
    assert not any("[alpha]" in f.message for f in report.blocking)
    assert any(f.code == "dirty_tree" and "[alpha]" in f.message for f in report.warnings)
    assert coordinator.store.load(run_id).to_dict() == before


def test_reconcile_does_not_ignore_unknown_or_unattributed_actions(context):
    coordinator, run_id, _ = context
    coordinator.store.append_action(run_id, {
        "key": "commit:unknown", "type": "commit", "repo_id": "gamma", "ref": "f" * 40,
    })
    coordinator.store.append_action(run_id, {"key": "commit:unscoped", "type": "commit", "ref": "a" * 40})
    coordinator.store.append_action(run_id, {"key": "push:unscoped", "type": "push", "ref": "a" * 40})
    report = coordinator.reconcile(coordinator.store.load(run_id))
    assert any(f.code == "action_repository_unknown" and "[gamma]" in f.message for f in report.blocking)
    assert {f.message.split("]")[0] for f in report.blocking if f.code == "unattributed_commit"} == {
        "[alpha", "[beta",
    }
    assert len([f for f in report.blocking if f.code == "unattributed_action"]) == 2


def test_reconcile_distinguishes_recorded_and_unrecorded_repo_commits(context):
    coordinator, run_id, _ = context
    approval = grant(context, "alpha", "feature/commits")
    result = coordinator.create_branch(run_id, "alpha", "feature/commits", approval["id"])
    checkout = Path(result["checkout"])
    (checkout / "new.txt").write_text("new commit\n", encoding="utf-8")
    git(checkout, "add", "new.txt")
    git(checkout, "commit", "-q", "-m", "repo commit")
    sha = git(checkout, "rev-parse", "HEAD")
    report = coordinator.reconcile(coordinator.store.load(run_id))
    assert any(f.code == "unrecorded_commits" and "[alpha]" in f.message for f in report.warnings)
    coordinator.store.append_action(run_id, {
        "key": "commit:alpha:new", "type": "commit", "repo_id": "alpha", "ref": sha,
    })
    report = coordinator.reconcile(coordinator.store.load(run_id))
    assert not report.blocking
    assert not report.has("unrecorded_commits")
    assert any(f.code == "head_advanced_by_recorded_actions" and "[alpha]" in f.message for f in report.findings)


def test_reconcile_blocks_rewritten_worktree_history(context, project):
    coordinator, run_id, _ = context
    approval = grant(context, "alpha", "feature/rewrite")
    result = coordinator.create_branch(run_id, "alpha", "feature/rewrite", approval["id"])
    alpha = project[1]
    tree = git(alpha, "rev-parse", "stable^{tree}")
    unrelated = git(alpha, "commit-tree", tree, "-m", "unrelated")
    git(alpha, "update-ref", "refs/heads/feature/rewrite", unrelated)
    report = coordinator.reconcile(coordinator.store.load(run_id))
    assert any(f.code == "worktree_conflict" and "[alpha]" in f.message for f in report.blocking)
    assert Path(result["checkout"]).is_dir()


def test_legacy_reconciliation_is_unaffected(project):
    project_dir = project[0]
    coordinator = RepositoryCoordinator(project_dir)
    now = datetime.now(timezone.utc).isoformat()
    state = RunState(
        run_id="run-legacy-001", work_item_id="US-1", branch="feature/legacy", status="active",
        current_state="INIT.PLAN", created_at=now, updated_at=now,
    )
    coordinator.store.create(state)
    before = coordinator.store.load(state.run_id).to_dict()
    assert coordinator.reconcile(coordinator.store.load(state.run_id)).findings == []
    with pytest.raises(PolicyViolation, match="legacy"):
        coordinator.request_branch(state.run_id, "alpha", "feature/new")
    assert coordinator.store.load(state.run_id).to_dict() == before
    assert "repositories" not in before
