"""Backlog (candidatas/start), stack guardado y rama creada por INIT tras el contexto."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime.backlog import BacklogConfig, GitLabBacklog, load_backlog_config
from devtools.runtime.errors import ValidationError


class Fake:
    def __init__(self, issues: list[dict]) -> None:
        self.issues = {i["iid"]: i for i in issues}
        self.puts: list[tuple] = []

    def __call__(self, method, url, headers, body):
        assert headers["PRIVATE-TOKEN"] == "tok"
        if method == "GET" and "/issues?" in url:
            label = [p for p in url.split("&") if p.startswith("labels=")][0][7:]
            return 200, [i for i in self.issues.values() if label in i["labels"]]
        iid = int(url.rsplit("/", 1)[1])
        if method == "GET":
            return (200, self.issues[iid]) if iid in self.issues else (404, None)
        self.puts.append((iid, body))
        issue = self.issues[iid]
        issue["labels"] = [x for x in issue["labels"] if x != body["remove_labels"]] + [body["add_labels"]]
        return 200, issue


def issue(iid: int, labels: list[str]) -> dict:
    return {"iid": iid, "title": f"US {iid}", "labels": labels, "web_url": f"u/{iid}"}


@pytest.fixture
def backlog(tmp_path: Path, monkeypatch):
    env = tmp_path / ".devkit" / "environments"
    env.mkdir(parents=True)
    (env / "default.yaml").write_text("gitlab:\n  url: https://gitlab.example\n  project: g/p\n  token_ref: TOK\n")
    fake = Fake([issue(1, ["BACKLOG", "priority/P2"]), issue(2, ["BACKLOG", "priority/P0", "repo/api"]),
                 issue(3, ["IN-PROGRESS"]), issue(4, ["BACKLOG", "priority/P1"]), issue(5, ["BACKLOG"]),
                 issue(6, ["BACKLOG", "priority/P0"])])
    return GitLabBacklog(tmp_path, BacklogConfig(), {"TOK": "tok"}, fake), fake


def test_candidates_order_by_rank_within_priority(backlog) -> None:
    adapter, fake = backlog
    fake.issues[2]["description"] = "**Priority:** P0\n**Rank:** P0.0020"
    fake.issues[6]["description"] = "**Priority:** P0\n**Rank:** P0.0010"
    ids = [c["id"] for c in adapter.candidates(4)]
    assert ids == ["3", "6", "2", "4"]


def test_candidates_in_progress_first_then_priority(backlog) -> None:
    adapter, _ = backlog
    assert [c["id"] for c in adapter.candidates(4)] == ["3", "2", "6", "4"]
    assert adapter.candidates(1)[0]["state"] == "IN-PROGRESS"


def test_start_moves_label_and_is_idempotent(backlog) -> None:
    adapter, fake = backlog
    assert adapter.start("2")["moved"] is True
    assert "IN-PROGRESS" in fake.issues[2]["labels"] and "BACKLOG" not in fake.issues[2]["labels"]
    assert "repo/api" in fake.issues[2]["labels"]
    assert adapter.start("2")["moved"] is False and len(fake.puts) == 1


def test_backlog_start_command_attaches_gitlab_confirmation_to_run(backlog, tmp_path: Path, monkeypatch) -> None:
    from devtools.commands import backlog_cmd
    from devtools.runtime import machine
    from devtools.runtime.projectconfig import ProjectSettings
    from devtools.runtime.service import RunService
    from devtools.runtime.store import FileStateStore

    adapter, _ = backlog
    service = RunService(FileStateStore(tmp_path / ".devkit" / "runs"))
    run = service.start("2", "feature/us-2-story", ProjectSettings())
    current = service.store.load(run.run_id)
    current.current_state = "INIT.WORK_ITEM"
    service.store.save(current, current.version)
    monkeypatch.setattr(backlog_cmd, "_adapter", lambda _root: (adapter, 4))

    result = CliRunner().invoke(
        main, ["backlog", "start", "2", "--run-id", run.run_id, "--evidence",
               "--project-dir", str(tmp_path)],
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["gate_id"] == "backlog_in_progress"
    assert service.get(run.run_id).backlog_transition == {
        "provider": "gitlab",
        "work_item_id": "2",
        "state": "IN-PROGRESS",
        "labels": ["IN-PROGRESS", "priority/P0", "repo/api"],
        "verified": True,
        "verified_at": service.get(run.run_id).backlog_transition["verified_at"],
    }
    assert machine.DEFAULT_REQUIREMENTS["INIT.WORK_ITEM"] == ("work_item_resolved", "backlog_in_progress")


def test_backlog_confirm_records_explicit_user_attestation(tmp_path: Path) -> None:
    from devtools.runtime.observability import validate_events
    from devtools.runtime.projectconfig import ProjectSettings
    from devtools.runtime.service import RunService
    from devtools.runtime.store import FileStateStore

    service = RunService(FileStateStore(tmp_path / ".devkit" / "runs"))
    run = service.start("2", "feature/us-2-story", ProjectSettings())
    current = service.store.load(run.run_id)
    current.current_state = "INIT.WORK_ITEM"
    service.store.save(current, current.version)

    result = CliRunner().invoke(
        main, ["backlog", "confirm", "2", "--run-id", run.run_id, "--confirm-in-progress",
               "--evidence", "--project-dir", str(tmp_path)],
    )

    assert result.exit_code == 0, result.output
    evidence = json.loads(result.output)
    assert evidence["gate_id"] == "backlog_in_progress"
    confirmation = service.get(run.run_id).backlog_transition
    assert confirmation["verification"] == "user_confirmed"
    assert confirmation["confirmed"] is True
    assert "verified" not in confirmation
    assert validate_events(service.store.read_events(run.run_id)) == []


def test_start_rejects_unknown_and_wrong_state(backlog) -> None:
    adapter, _ = backlog
    with pytest.raises(Exception, match="no existe"):
        adapter.start("99")
    fake_done = {"iid": 7, "title": "x", "labels": ["DONE"]}
    adapter._transport = Fake([fake_done])
    with pytest.raises(ValidationError):
        adapter.start("7")


def test_backlog_config_validation(tmp_path: Path) -> None:
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit" / "project.yaml").write_text("backlog:\n  provider: jira\n  candidates: 50\n")
    with pytest.raises(ValidationError) as err:
        load_backlog_config(tmp_path)
    assert len(err.value.problems) == 2


def test_github_backlog_is_pending(tmp_path: Path) -> None:
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit" / "project.yaml").write_text("backlog:\n  provider: github\n")
    out = CliRunner().invoke(main, ["backlog", "candidates", "--project-dir", str(tmp_path)])
    assert out.exit_code != 0 and "pendiente" in out.output


def test_config_init_saves_stack_and_detect_reuses_it(tmp_path: Path) -> None:
    (tmp_path / "build.gradle.kts").write_text("plugins { kotlin(\"jvm\") }\n")
    (tmp_path / "settings.gradle.kts").write_text("rootProject.name = \"x\"\n")
    run = CliRunner()
    assert run.invoke(main, ["config", "init", "--project-dir", str(tmp_path), "--write"]).exit_code == 0
    data = yaml.safe_load((tmp_path / ".devkit" / "project.yaml").read_text())
    assert data["backlog"]["provider"] == "gitlab"
    assert "stack" not in data or "markers_hash" in data["stack"]


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()


def test_init_branch_after_context_before_plan(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "develop")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "i")
    runner = CliRunner()
    base = ["run", "--project-dir", str(tmp_path)]
    started = runner.invoke(main, [*base, "start", "--us", "US-9", "--pre-branch", "--json"])
    assert started.exit_code == 0, started.output
    run_id = json.loads(started.output)["run_id"]
    assert runner.invoke(main, [*base, "start", "--us", "US-9"]).exit_code != 0
    branched = runner.invoke(
        main, [*base, "branch", run_id, "--us-key", "US-09", "--slug", "Mi título", "--json"]
    )
    assert branched.exit_code == 0, branched.output
    assert json.loads(branched.output)["branch"] == "feature/us-09-mi-titulo"
    assert git(tmp_path, "branch", "--show-current") == "feature/us-09-mi-titulo"
    again = runner.invoke(main, [*base, "branch", run_id, "--us-key", "US-09"])
    assert again.exit_code != 0 and "ya está" in again.output


def test_plan_checkpoint_refused_on_protected_branch(tmp_path: Path) -> None:
    from devtools.runtime.projectconfig import ProjectSettings
    from devtools.runtime.service import RunService
    from devtools.runtime.store import FileStateStore
    service = RunService(FileStateStore(tmp_path / "runs"))
    state = service.start("US-1", "develop", ProjectSettings(), pre_branch=True)
    state.current_state = "INIT.PLAN"
    service.store.save(state, state.version)
    with pytest.raises(Exception, match="rama protegida"):
        service.checkpoint(state.run_id, {"run_id": state.run_id, "state": "INIT.PLAN", "status": "passed", "summary": "ok"})


def test_finish_moves_to_testing_and_is_idempotent(backlog) -> None:
    adapter, fake = backlog
    assert adapter.finish("3")["moved"] is True
    assert "TESTING" in fake.issues[3]["labels"] and "IN-PROGRESS" not in fake.issues[3]["labels"]
    assert adapter.finish("3")["moved"] is False and len(fake.puts) == 1


def test_finish_rejects_a_story_that_is_not_in_progress(backlog) -> None:
    adapter, _ = backlog
    with pytest.raises(ValidationError, match="IN-PROGRESS"):
        adapter.finish("1")
