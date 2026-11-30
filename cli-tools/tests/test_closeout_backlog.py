"""Backlog (candidatas/start), stack guardado y rama creada por INIT tras el contexto."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime.backlog import BacklogConfig, GitLabBacklog, load_backlog_config
from devtools.runtime.errors import ValidationError
from devtools.runtime.gitlab_api import RateLimited
from devtools.runtime.workitem import WorkItemUnavailable


class Fake:
    def __init__(self, issues: list[dict]) -> None:
        self.issues = {i["iid"]: i for i in issues}
        self.puts: list[tuple] = []
        self.list_calls: list[tuple[str, int]] = []
        self.list_responses: dict[tuple[str, int], tuple[int, object]] = {}
        self.page_size: int | None = None

    def __call__(self, method, url, headers, body):
        assert headers["PRIVATE-TOKEN"] == "tok"
        if method == "GET" and "/issues?" in url:
            query = parse_qs(urlsplit(url).query)
            label = query["labels"][0]
            page = int(query.get("page", ["1"])[0])
            self.list_calls.append((label, page))
            if (label, page) in self.list_responses:
                return self.list_responses[label, page]
            size = self.page_size or int(query["per_page"][0])
            matching = [i for i in self.issues.values() if label in i["labels"]]
            return 200, matching[(page - 1) * size:page * size]
        iid = int(url.rsplit("/", 1)[1])
        if method == "GET":
            return (200, self.issues[iid]) if iid in self.issues else (404, None)
        self.puts.append((iid, body))
        issue = self.issues[iid]
        issue["labels"] = [x for x in issue["labels"] if x != body["remove_labels"]] + [body["add_labels"]]
        return 200, issue


def issue(iid: int, labels: list[str]) -> dict:
    return {"iid": iid, "title": f"US {iid}", "labels": labels, "web_url": f"u/{iid}"}


def ranked_issue(iid: int, state: str, priority: str | None = None, rank: str | None = None) -> dict:
    labels = [state, f"priority/{priority}"] if priority else [state]
    item = issue(iid, labels)
    if rank is not None:
        item["description"] = f"**Rank:** {rank}"
    return item


def enable_priority_order(project_dir: Path, adapter: GitLabBacklog) -> None:
    (project_dir / ".devkit" / "project.yaml").write_text(
        "backlog:\n  candidate_order: priority\n", encoding="utf-8"
    )
    adapter.backlog = load_backlog_config(project_dir)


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


def test_default_preserves_active_order_and_sorts_only_waiting(backlog) -> None:
    adapter, fake = backlog
    items = [
        ranked_issue(47, "IN-PROGRESS", "p2", "P2.0001"),
        ranked_issue(92, "IN-PROGRESS", "p0", "P0.0001"),
        ranked_issue(90, "BACKLOG", "p0", "P0.0020"),
        ranked_issue(91, "BACKLOG", "p0", "P0.0010"),
    ]
    fake.issues = {item["iid"]: item for item in items}

    assert [item["id"] for item in adapter.candidates(4)] == ["47", "92", "91", "90"]


def test_priority_order_interleaves_active_and_waiting(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    items = [
        ranked_issue(47, "IN-PROGRESS", "p1", "P1.0001"),
        ranked_issue(92, "IN-PROGRESS", "P0", "P0.0030"),
        ranked_issue(90, "BACKLOG", "p0", "P0.0020"),
        ranked_issue(91, "BACKLOG", "p0", "P0.0010"),
        ranked_issue(95, "BACKLOG", "p0", "P0.0040"),
    ]
    fake.issues = {item["iid"]: item for item in items}

    result = adapter.candidates(5)

    assert [item["id"] for item in result] == ["91", "90", "92", "95", "47"]
    assert [item["state"] for item in result] == [
        "BACKLOG", "BACKLOG", "IN-PROGRESS", "BACKLOG", "IN-PROGRESS"
    ]
    assert not fake.puts


def test_priority_order_handles_ties_and_missing_metadata(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    items = [
        ranked_issue(1, "IN-PROGRESS", "p0"),
        ranked_issue(10, "BACKLOG", "p0", "P0.0010"),
        ranked_issue(2, "IN-PROGRESS", "P0", "P0.0010"),
        ranked_issue(9, "BACKLOG", "p0", "P0.9999"),
        ranked_issue(5, "BACKLOG", "p1", "P1.0000"),
        ranked_issue(8, "BACKLOG", rank="P0.0001"),
        ranked_issue(7, "BACKLOG"),
        ranked_issue(6, "IN-PROGRESS", rank="P0.0001"),
    ]
    items[1]["description"] = "Rank: P0.0010"
    fake.issues = {item["iid"]: item for item in items}

    result = adapter.candidates(10)

    assert [item["id"] for item in result] == ["2", "10", "9", "1", "5", "6", "8", "7"]
    assert result[-1]["priority"] == 99 and result[-1]["rank"] == 9999
    assert set(result[0]) == {"id", "title", "state", "priority", "rank", "repo", "url", "labels", "target_path"}


@pytest.mark.parametrize("state", ["IN-PROGRESS", "BACKLOG"])
def test_priority_rejects_conflicting_rank_prefix(backlog, tmp_path: Path, state: str) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    item = ranked_issue(42, state, "p0", "P1.0010")
    fake.issues = {42: item}

    with pytest.raises(WorkItemUnavailable) as error:
        adapter.candidates(4)

    message = str(error.value)
    assert "#42" in message and "priority/p0" in message and "P1.0010" in message
    assert not fake.puts


@pytest.mark.parametrize(
    ("state", "labels"),
    [
        ("BACKLOG", ["priority/p0", "priority/p1"]),
        ("IN-PROGRESS", ["priority/p0", "priority/P0"]),
        ("BACKLOG", ["priority/p0", "priority/high"]),
    ],
)
def test_priority_rejects_multiple_priority_labels(backlog, tmp_path: Path, state: str, labels: list[str]) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    fake.issues = {42: issue(42, [state, *labels])}

    with pytest.raises(WorkItemUnavailable) as error:
        adapter.candidates(4)

    message = str(error.value)
    assert "#42" in message and all(label in message for label in labels)
    assert not fake.puts


def test_priority_validates_metadata_before_applying_limit(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    items = [
        ranked_issue(1, "BACKLOG", "p0", "P0.0010"),
        ranked_issue(99, "BACKLOG", "p3", "P0.0050"),
    ]
    fake.issues = {item["iid"]: item for item in items}

    with pytest.raises(WorkItemUnavailable, match="#99"):
        adapter.candidates(1)


@pytest.mark.parametrize("race", [False, True])
def test_priority_rejects_issue_in_both_states(backlog, tmp_path: Path, race: bool) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    if race:
        fake.issues = {}
        fake.list_responses["IN-PROGRESS", 1] = (200, [ranked_issue(42, "IN-PROGRESS", "p0")])
        waiting = ranked_issue(42, "BACKLOG", "p0")
        waiting["iid"] = "042"
        fake.list_responses["BACKLOG", 1] = (200, [waiting])
    else:
        fake.issues = {42: issue(42, ["IN-PROGRESS", "BACKLOG", "priority/p0"])}

    with pytest.raises(WorkItemUnavailable) as error:
        adapter.candidates(1)

    message = str(error.value)
    assert "#42" in message and "IN-PROGRESS" in message and "BACKLOG" in message
    assert not fake.puts


def test_legacy_keeps_permissive_metadata_and_both_state_entries(backlog) -> None:
    adapter, fake = backlog
    item = issue(42, ["IN-PROGRESS", "BACKLOG", "priority/p0", "priority/p1"])
    item["description"] = "**Rank:** P1.0010"
    fake.issues = {42: item}

    result = adapter.candidates(4)

    assert [item["id"] for item in result] == ["42", "42"]
    assert [item["priority"] for item in result] == [0, 0]
    assert [item["rank"] for item in result] == [10, 10]


def test_exclude_gates_keeps_stories_without_kind_us(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    (tmp_path / ".devkit" / "project.yaml").write_text(
        "backlog:\n  candidate_order: priority\n  exclude_gates: true\n", encoding="utf-8"
    )
    adapter.backlog = load_backlog_config(tmp_path)
    items = [
        issue(57, ["BACKLOG", "kind/gate", "priority/p0"]),
        issue(58, ["IN-PROGRESS", "KIND/GATE", "priority/p0"]),
        issue(92, ["BACKLOG", "priority/p1"]),
        issue(93, ["BACKLOG", "kind/us", "priority/p2"]),
    ]
    fake.issues = {item["iid"]: item for item in items}

    assert [item["id"] for item in adapter.candidates(4)] == ["92", "93"]
    assert set(fake.issues) == {57, 58, 92, 93} and not fake.puts


def test_excluded_gate_priority_metadata_does_not_block_candidates(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    (tmp_path / ".devkit" / "project.yaml").write_text(
        "backlog:\n  candidate_order: priority\n  exclude_gates: true\n", encoding="utf-8"
    )
    adapter.backlog = load_backlog_config(tmp_path)
    gate = issue(57, ["BACKLOG", "kind/gate", "priority/p0", "priority/p1"])
    story = ranked_issue(92, "BACKLOG", "p1", "P1.0010")
    fake.issues = {57: gate, 92: story}

    assert [item["id"] for item in adapter.candidates(4)] == ["92"]


def test_priority_rejects_gate_returned_in_both_states_even_if_excluded(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    (tmp_path / ".devkit" / "project.yaml").write_text(
        "backlog:\n  candidate_order: priority\n  exclude_gates: true\n", encoding="utf-8"
    )
    adapter.backlog = load_backlog_config(tmp_path)
    gate = issue(57, ["BACKLOG", "IN-PROGRESS", "kind/gate"])
    story = ranked_issue(92, "BACKLOG", "p1", "P1.0010")
    fake.issues = {57: gate, 92: story}

    with pytest.raises(WorkItemUnavailable, match="#57"):
        adapter.candidates(4)


def test_default_does_not_filter_gates(backlog) -> None:
    adapter, fake = backlog
    items = [
        issue(57, ["BACKLOG", "kind/gate", "priority/p0"]),
        issue(92, ["BACKLOG", "priority/p1"]),
    ]
    fake.issues = {item["iid"]: item for item in items}

    assert [item["id"] for item in adapter.candidates(2)] == ["57", "92"]


def test_exclude_gates_paginates_even_with_legacy_order(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    (tmp_path / ".devkit" / "project.yaml").write_text(
        "backlog:\n  exclude_gates: true\n", encoding="utf-8"
    )
    adapter.backlog = load_backlog_config(tmp_path)
    items = [issue(i, ["BACKLOG", "kind/gate"]) for i in range(1, 101)]
    items.append(issue(250, ["BACKLOG", "priority/p2"]))
    fake.issues = {item["iid"]: item for item in items}

    assert [item["id"] for item in adapter.candidates(4)] == ["250"]
    assert [page for label, page in fake.list_calls if label == "BACKLOG"] == [1, 2, 3]
    assert not fake.puts


def test_priority_order_paginates_both_states_before_applying_limit(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    items = [ranked_issue(i, "IN-PROGRESS", "p3") for i in range(1, 101)]
    items += [ranked_issue(101, "IN-PROGRESS", "p0", "P0.0010")]
    items += [ranked_issue(i, "BACKLOG", "p2") for i in range(201, 301)]
    items += [ranked_issue(301, "BACKLOG", "p0", "P0.0005")]
    fake.issues = {item["iid"]: item for item in items}

    assert [item["id"] for item in adapter.candidates(2)] == ["301", "101"]
    assert fake.list_calls == [
        ("IN-PROGRESS", 1), ("IN-PROGRESS", 2), ("IN-PROGRESS", 3),
        ("BACKLOG", 1), ("BACKLOG", 2), ("BACKLOG", 3),
    ]
    assert not fake.puts


def test_priority_pagination_follows_short_nonterminal_pages(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    fake.page_size = 2
    items = [
        ranked_issue(1, "BACKLOG", "p2"),
        ranked_issue(2, "BACKLOG", "p3"),
        ranked_issue(3, "BACKLOG", "p0", "P0.0002"),
        ranked_issue(4, "BACKLOG", "p0", "P0.0001"),
        ranked_issue(5, "BACKLOG", "p1"),
    ]
    fake.issues = {item["iid"]: item for item in items}

    assert [item["id"] for item in adapter.candidates(2)] == ["4", "3"]
    assert [page for label, page in fake.list_calls if label == "BACKLOG"] == [1, 2, 3, 4]


def test_legacy_order_keeps_first_page_behavior(backlog) -> None:
    adapter, fake = backlog
    items = [ranked_issue(i, "BACKLOG", "p2") for i in range(1, 101)]
    items += [ranked_issue(101, "BACKLOG", "p0", "P0.0001")]
    fake.issues = {item["iid"]: item for item in items}

    assert [item["id"] for item in adapter.candidates(1)] == ["1"]
    assert fake.list_calls == [("IN-PROGRESS", 1), ("BACKLOG", 1)]


@pytest.mark.parametrize("label", ["IN-PROGRESS", "BACKLOG"])
@pytest.mark.parametrize(
    ("response", "error", "message"),
    [
        ((500, None), WorkItemUnavailable, "HTTP 500"),
        ((200, {"issues": []}), WorkItemUnavailable, "HTTP 200"),
        ((403, None), WorkItemUnavailable, "HTTP 403"),
        ((429, None), RateLimited, "HTTP 429"),
    ],
)
def test_priority_pagination_fails_on_later_page(
    backlog, tmp_path: Path, label: str, response: tuple, error: type[Exception], message: str
) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    items = [ranked_issue(i, label, "p2") for i in range(1, 102)]
    fake.issues = {item["iid"]: item for item in items}
    fake.list_responses[label, 2] = response

    with pytest.raises(error, match=message):
        adapter.candidates(4)


def test_priority_pagination_rejects_repeated_pages(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    items = [ranked_issue(i, "BACKLOG", "p2") for i in range(1, 101)]
    fake.issues = {item["iid"]: item for item in items}
    fake.list_responses["BACKLOG", 2] = (200, items)

    with pytest.raises(WorkItemUnavailable, match="página.*repetida"):
        adapter.candidates(4)


def test_priority_pagination_rejects_overlapping_issue_ids(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    fake.page_size = 2
    items = [ranked_issue(i, "BACKLOG", "p2") for i in range(1, 4)]
    fake.issues = {item["iid"]: item for item in items}
    fake.list_responses["BACKLOG", 2] = (200, [items[1], items[2]])

    with pytest.raises(WorkItemUnavailable, match="issues duplicadas"):
        adapter.candidates(4)


@pytest.mark.parametrize(
    "invalid",
    [None, "not-an-object", {}, {"iid": "not-numeric"}, {"iid": 0},
     {"iid": -1}, {"iid": True}, {"iid": 1.5}],
)
def test_opt_in_pagination_rejects_invalid_issue_on_later_page(backlog, tmp_path: Path, invalid) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    fake.page_size = 2
    items = [ranked_issue(i, "BACKLOG", "p2") for i in range(1, 3)]
    fake.issues = {item["iid"]: item for item in items}
    fake.list_responses["BACKLOG", 2] = (200, [invalid])

    with pytest.raises(WorkItemUnavailable, match=r"página 2.*(objeto|IID)"):
        adapter.candidates(1)


def test_opt_in_pagination_rejects_invalid_active_issue(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    fake.list_responses["IN-PROGRESS", 1] = (200, [{"iid": None}])

    with pytest.raises(WorkItemUnavailable, match=r"página 1.*IID"):
        adapter.candidates(4)


def test_gate_filter_opt_in_also_rejects_malformed_pages(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    (tmp_path / ".devkit" / "project.yaml").write_text(
        "backlog:\n  exclude_gates: true\n", encoding="utf-8"
    )
    adapter.backlog = load_backlog_config(tmp_path)
    fake.list_responses["BACKLOG", 1] = (200, [None])

    with pytest.raises(WorkItemUnavailable, match=r"página 1.*objeto"):
        adapter.candidates(4)


def test_legacy_keeps_permissive_handling_of_invalid_issue_payloads(backlog) -> None:
    adapter, fake = backlog
    fake.issues = {}
    fake.list_responses["BACKLOG", 1] = (200, [None, {}, issue(42, ["BACKLOG", "priority/p0"])])

    assert [item["id"] for item in adapter.candidates(4)] == ["42", ""]


def test_opt_in_accepts_decimal_string_iid_without_changing_json(backlog, tmp_path: Path) -> None:
    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    item = ranked_issue(42, "BACKLOG", "p1", "P1.0010")
    item["iid"] = "42"
    fake.issues = {"42": item}

    assert adapter.candidates(4)[0]["id"] == "42"


@pytest.mark.parametrize("reason", ["rank", "multiple", "dual_state", "malformed"])
def test_candidates_command_reports_invalid_data_without_partial_json(
    backlog, tmp_path: Path, monkeypatch, reason: str
) -> None:
    from devtools.commands import backlog_cmd

    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    fake.issues = {}
    if reason == "rank":
        fake.issues[42] = ranked_issue(42, "BACKLOG", "p0", "P1.0010")
    elif reason == "multiple":
        fake.issues[42] = issue(42, ["BACKLOG", "priority/p0", "priority/p1"])
    elif reason == "dual_state":
        fake.issues[42] = issue(42, ["BACKLOG", "IN-PROGRESS", "priority/p0"])
    else:
        fake.list_responses["BACKLOG", 1] = (200, [{}])
    monkeypatch.setattr(backlog_cmd, "_adapter", lambda _root: (adapter, 4))

    result = CliRunner().invoke(
        main, ["backlog", "candidates", "--project-dir", str(tmp_path), "--json"]
    )

    assert result.exit_code != 0 and "BLOCKED:" in result.output
    assert ("página 1" if reason == "malformed" else "#42") in result.output
    assert '"id"' not in result.output


def test_priority_config_is_used_by_candidates_command(backlog, tmp_path: Path, monkeypatch) -> None:
    from devtools.commands import backlog_cmd

    _, fake = backlog
    (tmp_path / ".devkit" / "project.yaml").write_text(
        "backlog:\n  candidate_order: priority\n  candidates: 2\n", encoding="utf-8"
    )
    monkeypatch.setattr(backlog_cmd.os, "environ", {})
    monkeypatch.setattr(backlog_cmd, "load_provider_environment", lambda *_args: {"TOK": "tok"})
    monkeypatch.setattr(
        backlog_cmd, "GitLabBacklog", lambda root, config, environ: GitLabBacklog(root, config, environ, fake)
    )

    result = CliRunner().invoke(
        main, ["backlog", "candidates", "--project-dir", str(tmp_path), "--json"]
    )

    assert result.exit_code == 0, result.output
    assert [item["id"] for item in json.loads(result.output)] == ["2", "6"]


def test_candidate_command_does_not_emit_partial_results_on_page_error(backlog, tmp_path: Path, monkeypatch) -> None:
    from devtools.commands import backlog_cmd

    adapter, fake = backlog
    enable_priority_order(tmp_path, adapter)
    items = [ranked_issue(i, "BACKLOG", "p2") for i in range(1, 102)]
    fake.issues = {item["iid"]: item for item in items}
    fake.list_responses["BACKLOG", 2] = (500, None)
    monkeypatch.setattr(backlog_cmd, "_adapter", lambda _root: (adapter, 4))

    result = CliRunner().invoke(
        main, ["backlog", "candidates", "--project-dir", str(tmp_path), "--json"]
    )

    assert result.exit_code != 0
    assert "BLOCKED:" in result.output and "HTTP 500" in result.output
    assert '"id"' not in result.output


@pytest.mark.parametrize("value", ["unknown", False, 3, [], None])
def test_backlog_config_rejects_invalid_candidate_order(tmp_path: Path, value) -> None:
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit" / "project.yaml").write_text(
        yaml.safe_dump({"backlog": {"candidate_order": value}}), encoding="utf-8"
    )

    with pytest.raises(ValidationError, match="backlog.candidate_order"):
        load_backlog_config(tmp_path)


@pytest.mark.parametrize("value", ["true", 1, [], None])
def test_backlog_config_rejects_invalid_exclude_gates(tmp_path: Path, value) -> None:
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit" / "project.yaml").write_text(
        yaml.safe_dump({"backlog": {"exclude_gates": value}}), encoding="utf-8"
    )

    with pytest.raises(ValidationError, match="backlog.exclude_gates"):
        load_backlog_config(tmp_path)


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
