from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime.errors import TransitionError, ValidationError
from devtools.runtime.git import GitPort
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore

from .helpers import walk_to

IDENTITY = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
OLD_BRANCH = "feature/us-22-cardioscoring-adapter-score-policy"
NEW_BRANCH = "feature/us-05-cardioscoring-adapter-score-policy"
SLUG = "cardioscoring-adapter-score-policy"


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *IDENTITY, *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", OLD_BRANCH)
    (tmp_path / "tracked.txt").write_text("initial")
    git(tmp_path, "add", "tracked.txt")
    git(tmp_path, "commit", "-q", "-m", "initial")
    return tmp_path


@pytest.fixture
def service(repo: Path) -> RunService:
    return RunService(FileStateStore(repo / ".devkit" / "runs"), git=GitPort(repo))


@pytest.fixture
def ready_run(service: RunService) -> str:
    run_id = service.start("22", OLD_BRANCH, ProjectSettings()).run_id
    walk_to(service, run_id, "INT.PUSH")
    return run_id


def test_rebind_branch_validates_checkout_and_repairs_runtime_association(repo, service, ready_run):
    git(repo, "branch", "-m", NEW_BRANCH)

    state = service.rebind_branch(
        ready_run,
        expected_branch=OLD_BRANCH,
        user_story_key="US-05",
        slug=SLUG,
        settings=ProjectSettings(),
    )

    assert state.branch == NEW_BRANCH
    assert state.head_sha == git(repo, "rev-parse", "HEAD")
    assert service.reconcile_run(ready_run).findings == []
    event = service.store.read_events(ready_run)[-1]
    assert event["type"] == "branch_rebound"
    assert event["payload"]["previous_branch"] == OLD_BRANCH
    assert event["payload"]["branch"] == NEW_BRANCH


def test_rebind_branch_rejects_tracker_iid_as_story_key(repo, service, ready_run):
    git(repo, "branch", "-m", NEW_BRANCH)

    with pytest.raises(ValidationError, match="clave textual de US"):
        service.rebind_branch(
            ready_run,
            expected_branch=OLD_BRANCH,
            user_story_key="22",
            slug=SLUG,
            settings=ProjectSettings(),
        )


def test_rebind_branch_rejects_unrecorded_commits(repo, service, ready_run):
    git(repo, "branch", "-m", NEW_BRANCH)
    (repo / "new.txt").write_text("unrecorded")
    git(repo, "add", "new.txt")
    git(repo, "commit", "-q", "-m", "unrecorded")

    with pytest.raises(TransitionError, match="unrecorded_commits"):
        service.rebind_branch(
            ready_run,
            expected_branch=OLD_BRANCH,
            user_story_key="US-05",
            slug=SLUG,
            settings=ProjectSettings(),
        )

    assert service.get(ready_run).branch == OLD_BRANCH


def test_rebind_branch_rejects_after_push_action(repo, service, ready_run):
    git(repo, "branch", "-m", NEW_BRANCH)
    service.record_action(ready_run, "push", f"push:{NEW_BRANCH}:head")

    with pytest.raises(TransitionError, match="después de registrar un push o una MR"):
        service.rebind_branch(
            ready_run,
            expected_branch=OLD_BRANCH,
            user_story_key="US-05",
            slug=SLUG,
            settings=ProjectSettings(),
        )


def test_cli_rebind_branch_reconciles_the_actual_run(repo, service, ready_run):
    git(repo, "branch", "-m", NEW_BRANCH)
    result = CliRunner().invoke(
        main,
        [
            "run",
            "--project-dir",
            str(repo),
            "rebind-branch",
            ready_run,
            "--expected-branch",
            OLD_BRANCH,
            "--us-key",
            "US-05",
            "--slug",
            SLUG,
            "--json",
        ],
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["branch"] == NEW_BRANCH
    reconciliation = CliRunner().invoke(
        main,
        ["run", "--project-dir", str(repo), "reconcile", ready_run, "--json"],
    )
    assert reconciliation.exit_code == 0, reconciliation.output
    assert json.loads(reconciliation.output) == []
    events = CliRunner().invoke(
        main,
        ["run", "--project-dir", str(repo), "events", ready_run, "--validate"],
    )
    assert events.exit_code == 0, events.output
