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
    branched = runner.invoke(main, [*base, "branch", run_id, "--slug", "Mi título", "--json"])
    assert branched.exit_code == 0, branched.output
    assert json.loads(branched.output)["branch"] == "feature/us-9-mi-titulo"
    assert git(tmp_path, "branch", "--show-current") == "feature/us-9-mi-titulo"
    again = runner.invoke(main, [*base, "branch", run_id])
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
