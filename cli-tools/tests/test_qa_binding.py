from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner
from devtools.cli import main
from devtools.commands import qa_cmd
from devtools.runtime import cardexec, catalog, multirepo, qa
from devtools.runtime.errors import TransitionError, ValidationError
from devtools.runtime.plan import freeze_test_cards, plan_hash
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore


def _card() -> dict:
    return {
        "id": "TC-SCORE", "title": "Score is 42", "ac_refs": ["AC-1"],
        "layer": "integration", "automation": "full", "device": "none",
        "steps": [
            {"kind": "http_request", "method": "GET", "path": "/score"},
            {"kind": "http_assert", "check": "status", "expect": 200},
            {"kind": "http_assert", "check": "json_equals", "path": "score", "expect": 42},
        ],
    }


def _changed(card: dict) -> dict:
    altered = copy.deepcopy(card)
    altered["steps"][2] = {"kind": "http_assert", "check": "json_equals", "path": "ok", "expect": True}
    return altered


@pytest.fixture
def binding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    qdir = tmp_path / ".devkit/runs/synthetic/qa"
    qdir.mkdir(parents=True)
    card = _card()
    plan = {"changes": [{"acceptance_criteria": ["AC-1"]}], "test_cards": [card]}
    digest = plan_hash(plan)
    plan_dir = qdir.parent / "artifacts/multirepo-plans"
    plan_dir.mkdir(parents=True)
    (plan_dir / f"{digest.removeprefix('sha256:')}.json").write_text(json.dumps(plan))
    matrix = qa.build_plan([{"id": "AC-1", "text": "Score is 42"}], [],
                           {"integration": "pytest"}, False, "synthetic-tree", [card])
    matrix["init_plan_hash"] = digest
    qa.write_json(qdir / "traceability-matrix.json", matrix)
    state = SimpleNamespace(
        run_id="synthetic", current_state="QA.EXECUTE", artifacts=[], completed_steps=[],
        repositories={"api": {"status": "ready", "checkout": str(tmp_path)}},
        multirepo_plan_hash=digest,
        approvals=[{"action": "plan_approval", "status": "consumed", "params_hash": digest}],
        gates={"qa_plan": {"inputs_hash": qa.digest(matrix)}, "qa_cases": {"inputs_hash": qa.digest(matrix)}},
    )
    store = SimpleNamespace(_dir=lambda _id: qdir.parent, load=lambda _id: state)
    monkeypatch.setattr(qa_cmd, "_run_state", lambda *_args: (store, state))
    monkeypatch.setattr(qa_cmd, "_combined_tree_hash", lambda *_args: "synthetic-tree")
    monkeypatch.setattr(multirepo, "combined_tree_hash", lambda *_args: "synthetic-tree")
    return {"root": tmp_path, "qdir": qdir, "card": card, "plan": plan,
            "matrix": matrix, "state": state, "store": store}


def _http_report(qdir: Path, card: dict, matrix: dict) -> dict:
    class Response:
        status = 200

        def __init__(self):
            self.headers = {"Content-Type": "application/json"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _size):
            return b'{"score":42,"ok":true}'

    executor = cardexec.HttpCardExecutor("http://localhost", {"localhost"}, qdir / "evidence",
                                        open_url=lambda *_args, **_kwargs: Response())
    case = executor.run(card)
    return {
        "build_sha": "synthetic-tree", "environment_id": "test", "target_version": "api:1",
        "os": "test", "device": "none", "seed": "0", "producer": "devkit-qa-http-card-runner",
        "runner_version": "0.1.0", "cases": [case], "matrix_hash": qa.digest(matrix),
        "init_plan_hash": matrix["init_plan_hash"],
    }


def test_http_runner_rejects_changed_assertion_with_same_id(binding: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    root, qdir, original = binding["root"], binding["qdir"], binding["card"]
    (root / ".devkit/project.yaml").write_text(yaml.safe_dump({"qa": {"http": {"allowed_hosts": ["localhost"]}}}))
    cards_path = root / "cards.json"
    response_body = {"score": 0, "ok": True}
    requests, executions = [], []

    class Response:
        status = 200

        def __init__(self):
            self.headers = {"Content-Type": "application/json"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _size):
            return json.dumps(response_body).encode()

    def open_url(request, timeout):
        requests.append((request.get_method(), request.full_url, timeout))
        return Response()

    monkeypatch.setattr(cardexec, "build_opener", lambda *_args: SimpleNamespace(open=open_url))
    execute_card = cardexec.HttpCardExecutor.run

    def record_execution(executor, card):
        executions.append(copy.deepcopy(card))
        return execute_card(executor, card)

    monkeypatch.setattr(cardexec.HttpCardExecutor, "run", record_execution)

    def gate_problems(report):
        qa.write_json(qdir / "execution-report.json", report)
        result = SimpleNamespace(evidence=[SimpleNamespace(gate_id="qa_execution", inputs_hash=qa.digest(report))])
        return multirepo.qa_problems(binding["store"], binding["state"], result)

    args = ["qa", "run-http-cards", "synthetic", "--cards", str(cards_path), "--base-url", "http://localhost",
            "--build-sha", "synthetic-tree", "--environment-id", "test", "--target-version", "api:1",
            "--project-dir", str(root)]
    cards_path.write_text(json.dumps({"test_cards": [original]}))
    failed = CliRunner().invoke(main, args)
    assert failed.exit_code == 1, failed.output
    report_path = qdir / "raw-report.json"
    report = qa.read_json(report_path, "report")
    case = report["cases"][0]
    assert (case["case_id"], case["status"], case["classification"]) == (original["id"], "failed", "product_defect")
    assert "score" in case["error"] and "valor esperado" in case["error"]
    assert [step["status"] for step in case["steps"]] == ["passed", "passed", "failed"]
    assert qa.blocking_failures(report) == [original["id"]]
    assert not qa.validate_report(report, binding["matrix"], qdir)
    assert gate_problems(report) == [f"QA: {original['id']}"]
    evidence_path = qdir / f"evidence/{original['id']}/execution.json"
    exchange_path = qdir / f"evidence/{original['id']}/http-exchange.json"
    assert qa.read_json(exchange_path, "exchange")[0]["response"] == {"score": 0, "ok": True}
    failed_report, failed_evidence = report_path.read_bytes(), evidence_path.read_bytes()

    changed = _changed(original)
    assert changed["id"] == original["id"]
    assert changed["steps"][-1] == {"kind": "http_assert", "check": "json_equals", "path": "ok", "expect": True}
    cards_path.write_text(json.dumps({"test_cards": [changed]}))
    altered = CliRunner().invoke(main, args)
    assert altered.exit_code == 1
    assert "ficha o aserciones distintas del plan QA aprobado" in altered.output
    assert executions == [original]
    assert requests == [("GET", "http://localhost/score", 15)]
    assert report_path.read_bytes() == failed_report
    assert evidence_path.read_bytes() == failed_evidence

    response_body["score"] = 42
    cards_path.write_text(json.dumps({"test_cards": [original]}))
    matching = CliRunner().invoke(main, args)
    assert matching.exit_code == 0, matching.output
    report = qa.read_json(report_path, "report")
    assert report["cases"][0]["status"] == "passed"
    assert all(step["status"] == "passed" for step in report["cases"][0]["steps"])
    assert qa.read_json(exchange_path, "exchange")[0]["response"] == {"score": 42, "ok": True}
    assert not qa.validate_report(report, binding["matrix"], qdir)
    assert not gate_problems(report)
    assert executions == [original, original]
    assert len(requests) == 2


def test_report_rejects_missing_executed_assertion(binding: dict) -> None:
    report = _http_report(binding["qdir"], binding["card"], binding["matrix"])
    assert not qa.validate_report(report, binding["matrix"], binding["qdir"])
    report["cases"][0]["steps"].pop()
    assert qa.validate_report(report, binding["matrix"], binding["qdir"])


def test_report_rejects_rehashed_execution_evidence_with_different_steps(binding: dict) -> None:
    report = _http_report(binding["qdir"], binding["card"], binding["matrix"])
    case = report["cases"][0]
    relative = "evidence/TC-SCORE/execution.json"
    trace_path = binding["qdir"] / relative
    trace = json.loads(trace_path.read_text())
    trace["steps"][-1]["step_hash"] = "sha256:" + "0" * 64
    trace_path.write_text(json.dumps(trace))
    case["artifact_hashes"][relative] = hashlib.sha256(trace_path.read_bytes()).hexdigest()
    assert any("evidencia de ejecución" in problem
               for problem in qa.validate_report(report, binding["matrix"], binding["qdir"]))


def test_invalid_card_or_matrix_returns_binding_problems(binding: dict) -> None:
    plan = copy.deepcopy(binding["plan"])
    plan["test_cards"][0]["steps"] = None
    problems = qa.plan_binding_problems(binding["matrix"], plan, plan_hash(plan))
    assert problems and "steps" in str(problems)

    matrix = copy.deepcopy(binding["matrix"])
    matrix["cases"][0]["id"] = []
    assert qa.plan_binding_problems(matrix, binding["plan"], binding["state"].multirepo_plan_hash)


def test_pending_repeats_passed_card_when_matrix_changes(binding: dict) -> None:
    matrix = binding["matrix"]
    report = _http_report(binding["qdir"], binding["card"], matrix)
    assert qa.pending_cases(matrix, report, "synthetic-tree") == []
    changed = copy.deepcopy(matrix)
    changed["cases"][0]["card_hash"] = "0" * 64
    assert qa.pending_cases(changed, report, "synthetic-tree") == ["TC-SCORE"]
    changed_report = copy.deepcopy(report)
    changed_report["cases"][0]["execution_mode"] = "manual"
    assert qa.pending_cases(matrix, changed_report, "synthetic-tree") == ["TC-SCORE"]
    changed_report = copy.deepcopy(report)
    changed_report["cases"][0]["steps"][-1]["status"] = "failed"
    assert qa.pending_cases(matrix, changed_report, "synthetic-tree") == ["TC-SCORE"]


def test_card_report_with_malformed_artifacts_returns_problems(binding: dict) -> None:
    report = _http_report(binding["qdir"], binding["card"], binding["matrix"])
    report["cases"][0]["artifacts"] = None
    assert qa.validate_report(report, binding["matrix"], binding["qdir"])


def test_report_rejects_unplanned_regression_card(binding: dict) -> None:
    report = _http_report(binding["qdir"], binding["card"], binding["matrix"])
    extra = copy.deepcopy(report["cases"][0])
    extra["case_id"] = "TC-UNAPPROVED"
    report["cases"].append(extra)
    assert any("matriz" in problem and "TC-UNAPPROVED" in problem
               for problem in qa.validate_report(report, binding["matrix"], binding["qdir"]))


@pytest.mark.parametrize("altered", [False, True])
def test_multirepo_gate_binds_matrix_to_approved_card(binding: dict, altered: bool) -> None:
    card = _changed(binding["card"]) if altered else binding["card"]
    matrix = qa.build_plan([{"id": "AC-1", "text": "Score is 42"}], [],
                           {"integration": "pytest"}, False, "synthetic-tree", [card])
    matrix["init_plan_hash"] = binding["state"].multirepo_plan_hash
    qa.write_json(binding["qdir"] / "traceability-matrix.json", matrix)
    binding["state"].gates = {
        "qa_plan": {"inputs_hash": qa.digest(matrix)}, "qa_cases": {"inputs_hash": qa.digest(matrix)}}
    report = _http_report(binding["qdir"], card, matrix)
    qa.write_json(binding["qdir"] / "execution-report.json", report)
    result = SimpleNamespace(evidence=[SimpleNamespace(gate_id="qa_execution", inputs_hash=qa.digest(report))])
    problems = multirepo.qa_problems(binding["store"], binding["state"], result)
    assert bool(problems) is altered, problems


def test_configured_command_cannot_replace_approved_oracle(binding: dict) -> None:
    root, qdir = binding["root"], binding["qdir"]
    (root / ".devkit/project.yaml").write_text(yaml.safe_dump({"qa": {"commands": [{
        "id": "no-oracle", "case_id": "TC-SCORE", "repo_id": "api", "argv": ["/bin/echo", "no assertions"],
    }]}}))
    result = CliRunner().invoke(main, [
        "qa", "run-configured", "synthetic", "--build-sha", "synthetic-tree",
        "--environment-id", "test", "--target-version", "api:1", "--project-dir", str(root)])
    assert result.exit_code != 0
    assert "vínculo" in result.output.lower() or "oráculo" in result.output.lower()
    assert not (qdir / "raw-report.json").exists()


def test_legacy_configured_success_is_not_accepted_as_card_evidence(binding: dict) -> None:
    report = _http_report(binding["qdir"], binding["card"], binding["matrix"])
    report["cases"][0]["runner"]["name"] = "devkit-qa-command-runner"
    assert any("oráculo aprobado" in problem
               for problem in qa.validate_report(report, binding["matrix"], binding["qdir"]))


def test_single_repo_checkpoint_rechecks_the_approved_plan(binding: dict) -> None:
    state, qdir = binding["state"], binding["qdir"]
    state.repositories = None
    state.qa_policy = {"cards": 1, "required": True, "plan_hash": state.multirepo_plan_hash}
    qa.write_json(qdir / "approved-plan.json", binding["plan"])
    report = _http_report(qdir, binding["card"], binding["matrix"])
    qa.write_json(qdir / "execution-report.json", report)
    result = SimpleNamespace(status="passed", evidence=[
        SimpleNamespace(gate_id="qa_execution", inputs_hash=qa.digest(report))])
    assert not qa.single_repo_checkpoint_problems(binding["store"], state, result)

    changed = _changed(binding["card"])
    matrix = qa.build_plan([{"id": "AC-1", "text": "Score is 42"}], [],
                           {"integration": "pytest"}, False, "synthetic-tree", [changed],
                           init_plan_hash=state.multirepo_plan_hash)
    qa.write_json(qdir / "traceability-matrix.json", matrix)
    state.gates = {"qa_plan": {"inputs_hash": qa.digest(matrix)}, "qa_cases": {"inputs_hash": qa.digest(matrix)}}
    report = _http_report(qdir, changed, matrix)
    qa.write_json(qdir / "execution-report.json", report)
    result.evidence[0].inputs_hash = qa.digest(report)
    assert qa.single_repo_checkpoint_problems(binding["store"], state, result)


@pytest.mark.parametrize("altered", [False, True])
def test_real_single_repo_checkpoint_rejects_changed_approved_card(binding: dict, altered: bool) -> None:
    store = FileStateStore(binding["root"] / ".devkit/runs")
    service = RunService(store)
    state = service.start("1", "feature/test", ProjectSettings())
    state.current_state = "QA.EXECUTE"
    approved_hash = plan_hash(binding["plan"])
    state.qa_policy = {"cards": 1, "required": True, "plan_hash": approved_hash}
    state.approvals = [{"action": "plan_approval", "status": "consumed", "params_hash": approved_hash}]
    card = _changed(binding["card"]) if altered else binding["card"]
    matrix = qa.build_plan([{"id": "AC-1", "text": "Score is 42"}], [],
                           {"integration": "pytest"}, False, "synthetic-tree", [card],
                           init_plan_hash=approved_hash)
    state.gates = {"qa_plan": {"inputs_hash": qa.digest(matrix)},
                   "qa_cases": {"inputs_hash": qa.digest(matrix)}}
    store.save(state, state.version)
    qdir = store._dir(state.run_id) / "qa"
    qdir.mkdir(parents=True)
    qa.write_json(qdir / "approved-plan.json", binding["plan"])
    qa.write_json(qdir / "traceability-matrix.json", matrix)
    report = _http_report(qdir, card, matrix)
    qa.write_json(qdir / "execution-report.json", report)
    result = {"run_id": state.run_id, "state": "QA.EXECUTE", "status": "passed", "summary": "Synthetic QA",
              "evidence": [{"gate_id": "qa_execution", "status": "passed", "tool": "test",
                            "inputs_hash": qa.digest(report), "summary": "Synthetic",
                            "started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:01Z"}]}
    if altered:
        with pytest.raises(TransitionError, match="ficha"):
            service.checkpoint(state.run_id, result)
        assert service.get(state.run_id).current_state == "QA.EXECUTE"
    else:
        assert service.checkpoint(state.run_id, result).current_state == "QA.REGRESSION"


def test_mobile_runner_preserves_matching_card_and_rejects_altered_assertion(
        binding: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    root, qdir, state = binding["root"], binding["qdir"], binding["state"]
    card = {"id": "TC-MOBILE", "title": "Ready screen", "ac_refs": ["AC-1"], "layer": "e2e",
            "automation": "full", "device": "emulator",
            "steps": [{"kind": "action", "do": "launch"},
                      {"kind": "assert", "check": "logcat_contains", "expect": "ready"}]}
    plan = {"changes": [{"acceptance_criteria": ["AC-1"]}], "test_cards": [card]}
    digest = plan_hash(plan)
    plan_dir = qdir.parent / "artifacts/multirepo-plans"
    (plan_dir / f"{digest.removeprefix('sha256:')}.json").write_text(json.dumps(plan))
    state.multirepo_plan_hash = digest
    state.approvals[0]["params_hash"] = digest
    matrix = qa.build_plan([{"id": "AC-1", "text": "Ready"}], [], {"e2e": "espresso"}, False,
                           "synthetic-tree", [card], init_plan_hash=digest)
    qa.write_json(qdir / "traceability-matrix.json", matrix)

    class Device:
        launches = 0

        def clear_logcat(self, _device):
            pass

        def launch(self, _device, _app):
            self.launches += 1

        def logcat(self, _device):
            return "ready ok"

    device = Device()
    monkeypatch.setattr(qa_cmd, "runner_for", lambda *_args: device)
    cards_path = root / "mobile.json"
    cards_path.write_text(json.dumps({"test_cards": [card]}))
    args = ["qa", "run-cards", "synthetic", "--cards", str(cards_path), "--device", "emulator",
            "--app-id", "test.app", "--build-sha", "synthetic-tree", "--os", "Android",
            "--environment-id", "test", "--target-version", "app:1", "--project-dir", str(root)]
    matching = CliRunner().invoke(main, args)
    assert matching.exit_code == 0, matching.output
    report = qa.read_json(qdir / "raw-report.json", "report")
    assert not qa.validate_report(report, matrix, qdir)

    catalog.promote_card(root, card, new_id="TC-UNAPPROVED")
    regression = CliRunner().invoke(main, [*args, "--regression"])
    assert regression.exit_code != 0 and device.launches == 1

    changed = copy.deepcopy(card)
    changed["steps"][1]["expect"] = "ok"
    cards_path.write_text(json.dumps({"test_cards": [changed]}))
    altered = CliRunner().invoke(main, args)
    assert altered.exit_code != 0 and device.launches == 1


def test_approved_http_and_mobile_reports_can_be_merged(
        binding: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    root, qdir, state = binding["root"], binding["qdir"], binding["state"]
    mobile = {"id": "TC-MOBILE", "title": "Ready screen", "ac_refs": ["AC-2"], "layer": "e2e",
              "automation": "full", "device": "emulator",
              "steps": [{"kind": "action", "do": "launch"},
                        {"kind": "assert", "check": "logcat_contains", "expect": "ready"}]}
    cards = [binding["card"], mobile]
    plan = {"changes": [{"acceptance_criteria": ["AC-1", "AC-2"]}], "test_cards": cards}
    digest = plan_hash(plan)
    (qdir.parent / "artifacts/multirepo-plans" / f"{digest.removeprefix('sha256:')}.json").write_text(json.dumps(plan))
    state.multirepo_plan_hash = state.approvals[0]["params_hash"] = digest
    matrix = qa.build_plan([{"id": "AC-1", "text": "Score"}, {"id": "AC-2", "text": "Ready"}], [],
                           {"integration": "pytest", "e2e": "espresso"}, False, "synthetic-tree",
                           cards, init_plan_hash=digest)
    qa.write_json(qdir / "traceability-matrix.json", matrix)
    (root / ".devkit/project.yaml").write_text(yaml.safe_dump({"qa": {"http": {"allowed_hosts": ["localhost"]}}}))
    cards_path = root / "plan.json"
    cards_path.write_text(json.dumps(plan))

    def request(_self, _step, _secrets, transcript):
        body = {"score": 42}
        transcript.append({"status": 200, "response": body})
        return 200, body

    class Device:
        def clear_logcat(self, _device):
            pass

        def launch(self, _device, _app):
            pass

        def logcat(self, _device):
            return "ready"

    monkeypatch.setattr(cardexec.HttpCardExecutor, "_request", request)
    monkeypatch.setattr(qa_cmd, "runner_for", lambda *_args: Device())
    common = ["--build-sha", "synthetic-tree", "--environment-id", "test",
              "--target-version", "1", "--project-dir", str(root)]
    http = CliRunner().invoke(main, ["qa", "run-http-cards", "synthetic", "--cards", str(cards_path),
                                    "--base-url", "http://localhost", *common])
    assert http.exit_code == 1 and (qdir / "raw-report.json").is_file()
    http_report = root / "http-report.json"
    http_report.write_bytes((qdir / "raw-report.json").read_bytes())
    merged = CliRunner().invoke(main, ["qa", "run-cards", "synthetic", "--cards", str(cards_path),
                                      "--device", "emulator", "--app-id", "test.app", "--os", "Android",
                                      "--merge", str(http_report), *common])
    assert merged.exit_code == 0, merged.output
    report = qa.read_json(qdir / "raw-report.json", "report")
    assert {case["case_id"] for case in report["cases"]} == {"TC-SCORE", "TC-MOBILE"}
    assert not qa.validate_report(report, matrix, qdir)


def test_approval_hash_includes_expanded_flow_content(tmp_path: Path) -> None:
    flow_dir = tmp_path / ".devkit/testcards/flows"
    flow_dir.mkdir(parents=True)
    card = _card()
    card["steps"] = [{"kind": "use", "flow": "score"}]
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"test_cards": [card]}))
    flow_path = flow_dir / "score.json"
    flow = {"id": "score", "title": "Score flow", "params": [], "steps": _card()["steps"]}
    flow_path.write_text(json.dumps(flow))
    args = ["plan", "approval-params", "--plan", str(plan_path), "--project-dir", str(tmp_path)]
    initial = CliRunner().invoke(main, args)
    assert initial.exit_code == 0, initial.output
    flow["steps"][2] = _changed(_card())["steps"][2]
    flow_path.write_text(json.dumps(flow))
    altered = CliRunner().invoke(main, args)
    assert altered.exit_code == 0, altered.output
    assert json.loads(initial.output)["plan_approval"] != json.loads(altered.output)["plan_approval"]


def test_legacy_flow_approval_requires_init_revalidation(binding: dict) -> None:
    legacy = copy.deepcopy(binding["plan"])
    legacy["test_cards"][0]["steps"] = [{"kind": "use", "flow": "score"}]
    problems = qa.plan_binding_problems(binding["matrix"], legacy, plan_hash(legacy))
    assert any("revalidación en INIT" in problem for problem in problems)


def test_user_plan_cannot_supply_internal_snapshot(binding: dict) -> None:
    plan = {**binding["plan"], "_devkit_effective_test_cards": [binding["card"]]}
    with pytest.raises(ValidationError, match="reservado"):
        freeze_test_cards(plan, {})


def test_changed_catalog_flow_cannot_be_planned_or_executed_after_approval(
        binding: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    root, qdir, state = binding["root"], binding["qdir"], binding["state"]
    flow_dir = root / ".devkit/testcards/flows"
    flow_dir.mkdir(parents=True)
    flow_path = flow_dir / "score.json"
    flow = {"id": "score", "title": "Score", "params": [], "steps": _card()["steps"]}
    flow_path.write_text(json.dumps(flow))
    raw_card = _card()
    raw_card["steps"] = [{"kind": "use", "flow": "score"}]
    raw_plan = {"changes": [{"acceptance_criteria": ["AC-1"]}], "test_cards": [raw_card]}
    frozen = freeze_test_cards(raw_plan, catalog.load_flows(root))
    digest = plan_hash(frozen)
    (qdir.parent / "artifacts/multirepo-plans" / f"{digest.removeprefix('sha256:')}.json").write_text(json.dumps(frozen))
    state.multirepo_plan_hash = digest
    state.approvals[0]["params_hash"] = digest
    state.qa_policy = {"cards": 1, "plan_hash": digest}
    source = root / "plan.json"
    source.write_text(json.dumps(raw_plan))
    acceptance = root / "acceptance.json"
    acceptance.write_text(json.dumps([{"id": "AC-1", "text": "Score is 42"}]))
    (root / ".devkit/project.yaml").write_text(yaml.safe_dump({"qa": {"http": {"allowed_hosts": ["localhost"]}}}))
    monkeypatch.setattr(qa, "dev_unit_evidence_problems", lambda *_args: [])
    plan_args = ["qa", "plan", "synthetic", "--acceptance", str(acceptance), "--cards", str(source),
                 "--framework", "integration=pytest", "--build-sha", "synthetic-tree", "--project-dir", str(root)]
    planned = CliRunner().invoke(main, plan_args)
    assert planned.exit_code == 0, planned.output
    matrix = qa.read_json(qdir / "traceability-matrix.json", "matrix")

    flow["steps"][2] = _changed(_card())["steps"][2]
    flow_path.write_text(json.dumps(flow))
    http = CliRunner().invoke(main, [
        "qa", "run-http-cards", "synthetic", "--cards", str(source), "--base-url", "http://localhost",
        "--build-sha", "synthetic-tree", "--environment-id", "test", "--target-version", "api:1",
        "--project-dir", str(root)])
    assert http.exit_code != 0
    replanned = CliRunner().invoke(main, plan_args)
    assert replanned.exit_code != 0
    assert qa.read_json(qdir / "traceability-matrix.json", "matrix") == matrix
