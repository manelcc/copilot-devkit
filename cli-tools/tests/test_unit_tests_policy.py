from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner
from devtools.cli import main
from devtools.runtime import machine, unitpolicy
from devtools.runtime.errors import PolicyViolation, TransitionError, ValidationError
from devtools.runtime.git import GitPort
from devtools.runtime.models import Evidence
from devtools.runtime.projectconfig import (
    ProjectSettings,
    UnitTestsSettings,
    load_settings,
)
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore

from .helpers import approve, evidence, result, walk_to

REASON = "El proyecto no dispone de suite de tests unitarios"
NA_SETTINGS = ProjectSettings(unit_tests=UnitTestsSettings("not_applicable", REASON), config_hash="sha256:" + "c" * 64)
NA_HASH = unitpolicy.policy_hash("not_applicable", REASON)
NA_EVIDENCE = {"unit_tests": {"status": "not_applicable", "inputs_hash": NA_HASH, "tool": "devtools-policy"}}


def _write_config(root: Path, body: str) -> None:
    (root / ".devkit").mkdir(exist_ok=True)
    (root / ".devkit" / "project.yaml").write_text(body, encoding="utf-8")


def _unit_yaml(policy: str | None, reason: str | None = None) -> str:
    lines = ["testing:", "  unit_tests:"]
    if policy is not None:
        lines.append(f"    policy: {policy}")
    if reason is not None:
        lines.append(f"    reason: {json.dumps(reason)}")
    return "\n".join(lines) + "\n"


# -- configuración --------------------------------------------------------------------

def test_missing_policy_defaults_to_required(tmp_path: Path) -> None:
    assert load_settings(tmp_path).unit_tests == UnitTestsSettings("required", "")
    _write_config(tmp_path, "agent:\n  enabled: true\n")
    assert load_settings(tmp_path).unit_tests.policy == "required"
    _write_config(tmp_path, "testing:\n  unit_tests: {}\n")
    assert load_settings(tmp_path).unit_tests.policy == "required"


def test_required_is_accepted_explicitly(tmp_path: Path) -> None:
    _write_config(tmp_path, _unit_yaml("required"))
    assert load_settings(tmp_path).unit_tests == UnitTestsSettings("required", "")


def test_not_applicable_requires_a_reason_and_normalizes_it(tmp_path: Path) -> None:
    _write_config(tmp_path, _unit_yaml("not_applicable", "  sin   suite \n  unitaria "))
    settings = load_settings(tmp_path)
    assert settings.unit_tests == UnitTestsSettings("not_applicable", "sin suite unitaria")
    assert settings.config_hash and settings.config_hash.startswith("sha256:")
    for bad in (None, "", "   "):
        _write_config(tmp_path, _unit_yaml("not_applicable", bad))
        with pytest.raises(ValidationError, match="reason"):
            load_settings(tmp_path)


@pytest.mark.parametrize("body, message", [
    (_unit_yaml("maybe", "x"), "policy"),
    (_unit_yaml("false", "x"), "policy"),
    ("testing: [a]\n", "testing"),
    ("testing:\n  unit_tests: skip\n", "unit_tests"),
    ('testing:\n  unit_tests:\n    policy: not_applicable\n    reason: [1]\n', "reason"),
])
def test_invalid_unit_tests_policy_is_rejected(tmp_path: Path, body: str, message: str) -> None:
    _write_config(tmp_path, body)
    with pytest.raises(ValidationError, match=message):
        load_settings(tmp_path)


def test_config_validate_reports_actionable_message(tmp_path: Path) -> None:
    _write_config(tmp_path, _unit_yaml("not_applicable"))
    out = CliRunner().invoke(main, ["config", "validate", "--project-dir", str(tmp_path)])
    assert out.exit_code != 0 and "testing.unit_tests.reason" in out.output


# -- snapshot por run -------------------------------------------------------------------

def test_new_run_freezes_default_required_snapshot(service: RunService, settings: ProjectSettings) -> None:
    state = service.start("US-1", "feature/x", settings)
    assert state.unit_tests_policy["policy"] == "required" and state.unit_tests_policy["source"] == "default"
    assert service.status(state.run_id)["unit_tests_policy"]["policy"] == "required"


def test_new_run_freezes_not_applicable_with_provenance(service: RunService) -> None:
    state = service.start("US-1", "feature/x", NA_SETTINGS)
    snapshot = state.unit_tests_policy
    assert snapshot["policy"] == "not_applicable" and snapshot["reason"] == REASON
    assert snapshot["policy_hash"] == NA_HASH and snapshot["config_hash"] == NA_SETTINGS.config_hash
    assert snapshot["source"] == "project.yaml"
    assert service.status(state.run_id)["unit_tests_policy"]["reason"] == REASON


def test_later_config_change_does_not_alter_a_started_run(service: RunService, store: FileStateStore) -> None:
    run_id = service.start("US-1", "feature/x", NA_SETTINGS).run_id
    service.start("US-2", "feature/y", ProjectSettings())  # la configuración vigente vuelve a required
    assert store.load(run_id).unit_tests_policy["policy"] == "not_applicable"


# -- DEV.GATES ---------------------------------------------------------------------------

def test_required_policy_rejects_not_applicable_evidence(service: RunService, settings: ProjectSettings) -> None:
    run_id = service.start("US-1", "feature/x", settings).run_id
    walk_to(service, run_id, "DEV.GATES")
    with pytest.raises(TransitionError, match="not_applicable no está autorizado"):
        service.checkpoint(run_id, result(run_id, "DEV.GATES", gate_overrides={
            "unit_tests": {"status": "not_applicable"}}))


def test_not_applicable_policy_accepts_only_its_own_record(service: RunService) -> None:
    run_id = service.start("US-1", "feature/x", NA_SETTINGS).run_id
    walk_to(service, run_id, "DEV.GATES", NA_EVIDENCE)
    state = service.get(run_id)
    assert state.current_state == "DEV.GATES"
    assert service.get(run_id).gates.get("unit_tests") is None
    done = service.checkpoint(run_id, result(run_id, "DEV.GATES", gate_overrides=NA_EVIDENCE))
    assert done.current_state == "DEV.READY"
    assert done.gates["unit_tests"]["status"] == "not_applicable"
    assert done.gates["build"]["status"] == "passed"


def test_not_applicable_policy_rejects_passed_evidence(service: RunService) -> None:
    run_id = service.start("US-1", "feature/x", NA_SETTINGS).run_id
    walk_to(service, run_id, "DEV.GATES", NA_EVIDENCE)
    with pytest.raises(TransitionError, match="no passed"):
        service.checkpoint(run_id, result(run_id, "DEV.GATES"))


def test_not_applicable_evidence_must_match_frozen_policy_hash(service: RunService) -> None:
    run_id = service.start("US-1", "feature/x", NA_SETTINGS).run_id
    walk_to(service, run_id, "DEV.GATES", NA_EVIDENCE)
    forged = {"unit_tests": {"status": "not_applicable"}}  # inputs_hash genérico, no el de la política
    with pytest.raises(TransitionError, match="no corresponde a la política congelada"):
        service.checkpoint(run_id, result(run_id, "DEV.GATES", gate_overrides=forged))


def test_not_applicable_status_is_rejected_for_other_gates(service: RunService) -> None:
    run_id = service.start("US-1", "feature/x", NA_SETTINGS).run_id
    walk_to(service, run_id, "DEV.GATES", NA_EVIDENCE)
    overrides = {**NA_EVIDENCE, "build": {"status": "not_applicable"}}
    with pytest.raises(TransitionError, match="'build' no admite"):
        service.checkpoint(run_id, result(run_id, "DEV.GATES", gate_overrides=overrides))


def test_other_gates_stay_mandatory_under_not_applicable(service: RunService) -> None:
    run_id = service.start("US-1", "feature/x", NA_SETTINGS).run_id
    walk_to(service, run_id, "DEV.GATES", NA_EVIDENCE)
    for missing in ("build", "static_analysis", "secrets_scan", "clean_code", "architecture"):
        gates = [g for g in machine.DEFAULT_REQUIREMENTS["DEV.GATES"] if g != missing]
        with pytest.raises(TransitionError, match=missing):
            service.checkpoint(run_id, result(run_id, "DEV.GATES", gates=gates, gate_overrides=NA_EVIDENCE))
    with pytest.raises(TransitionError, match="falló"):
        service.checkpoint(run_id, result(run_id, "DEV.GATES", gate_overrides={
            **NA_EVIDENCE, "build": {"status": "failed"}}))


def test_unit_tests_evidence_is_still_required_under_not_applicable(service: RunService) -> None:
    run_id = service.start("US-1", "feature/x", NA_SETTINGS).run_id
    walk_to(service, run_id, "DEV.GATES", NA_EVIDENCE)
    gates = [g for g in machine.DEFAULT_REQUIREMENTS["DEV.GATES"] if g != "unit_tests"]
    with pytest.raises(TransitionError, match="unit_tests"):
        service.checkpoint(run_id, result(run_id, "DEV.GATES", gates=gates))


def test_real_unit_failure_blocks_under_required(service: RunService, settings: ProjectSettings) -> None:
    run_id = service.start("US-1", "feature/x", settings).run_id
    walk_to(service, run_id, "DEV.GATES")
    with pytest.raises(TransitionError, match="falló"):
        service.checkpoint(run_id, result(run_id, "DEV.GATES", gate_overrides={"unit_tests": {"status": "failed"}}))


def test_not_applicable_is_a_valid_evidence_status() -> None:
    problems: list[str] = []
    Evidence.parse(evidence("unit_tests", "not_applicable"), "evidence", problems)
    assert problems == []
    Evidence.parse(evidence("unit_tests", "skipped"), "evidence", problems)
    assert problems


# -- adopción y rework ------------------------------------------------------------------------

@pytest.mark.parametrize("area, first", [("INT", "INT.COMMIT"), ("QA", "QA.PLAN")])
def test_adoption_resolves_the_same_policy(service: RunService, area: str, first: str) -> None:
    required = machine.ADOPTION_REQUIREMENTS[area]
    assert "unit_tests" in required
    state = service.start("US-9", "feature/us-9", NA_SETTINGS, area=area, adopt=True, reason="previo a mano")
    assert state.current_state == first and state.unit_tests_policy["policy"] == "not_applicable"
    gates = list(dict.fromkeys([*required, *machine.DEFAULT_REQUIREMENTS.get(first, ())]))
    with pytest.raises(TransitionError, match="no passed"):
        service.checkpoint(state.run_id, result(state.run_id, first, gates=gates))
    done = service.checkpoint(state.run_id, result(state.run_id, first, gates=gates, gate_overrides=NA_EVIDENCE))
    assert done.gates["unit_tests"]["status"] == "not_applicable"


def test_adoption_under_required_rejects_not_applicable(service: RunService, settings: ProjectSettings) -> None:
    state = service.start("US-9", "feature/us-9", settings, area="QA", adopt=True, reason="previo a mano")
    gates = list(dict.fromkeys([*machine.ADOPTION_REQUIREMENTS["QA"], "qa_plan"]))
    with pytest.raises(TransitionError, match="no está autorizado"):
        service.checkpoint(state.run_id, result(state.run_id, "QA.PLAN", gates=gates, gate_overrides={
            "unit_tests": {"status": "not_applicable"}}))


def test_rework_invalidates_and_reaccepts_not_applicable(service: RunService) -> None:
    run_id = service.start("US-1", "feature/x", NA_SETTINGS).run_id
    walk_to(service, run_id, "QA.READY", NA_EVIDENCE)
    state = service.checkpoint(run_id, result(run_id, "QA.READY", status="failed", summary="bug en login"))
    assert state.current_state == "DEV.IMPLEMENT" and "unit_tests" in state.stale_gates
    walk_to(service, run_id, "DEV.READY", NA_EVIDENCE)
    state = service.get(run_id)
    assert "unit_tests" not in state.stale_gates
    assert state.gates["unit_tests"]["status"] == "not_applicable" and state.unit_tests_policy["policy"] == "not_applicable"


def test_rework_under_not_applicable_still_rejects_passed(service: RunService) -> None:
    run_id = service.start("US-1", "feature/x", NA_SETTINGS).run_id
    walk_to(service, run_id, "QA.READY", NA_EVIDENCE)
    service.checkpoint(run_id, result(run_id, "QA.READY", status="failed", summary="bug"))
    walk_to(service, run_id, "DEV.GATES", NA_EVIDENCE)
    with pytest.raises(TransitionError, match="no passed"):
        service.checkpoint(run_id, result(run_id, "DEV.GATES"))


# -- migración de runs existentes --------------------------------------------------------------

def _legacy_run(service: RunService, store: FileStateStore, state_to: str = "DEV.GATES") -> str:
    run_id = service.start("US-1", "feature/x", ProjectSettings()).run_id
    walk_to(service, run_id, state_to)
    state = store.load(run_id)
    state.unit_tests_policy = None  # run anterior a la política
    store.save(state, state.version)
    return run_id


def test_legacy_run_without_snapshot_is_required(service: RunService, store: FileStateStore) -> None:
    run_id = _legacy_run(service, store)
    assert service.status(run_id)["unit_tests_policy"]["policy"] == "required"
    assert service.status(run_id)["unit_tests_policy"]["source"] == "legacy"
    with pytest.raises(TransitionError, match="no está autorizado"):
        service.checkpoint(run_id, result(run_id, "DEV.GATES", gate_overrides=NA_EVIDENCE))


def test_apply_policy_requires_a_granted_approval(service: RunService, store: FileStateStore) -> None:
    run_id = _legacy_run(service, store)
    with pytest.raises(PolicyViolation, match="aprobación"):
        service.apply_unit_tests_policy(run_id, NA_SETTINGS)
    pending = service.request_unit_tests_policy_approval(run_id, NA_SETTINGS)
    assert pending["action"] == unitpolicy.MIGRATION_ACTION and pending["status"] == "pending"
    with pytest.raises(PolicyViolation, match="aprobación"):
        service.apply_unit_tests_policy(run_id, NA_SETTINGS)


def test_apply_policy_preserves_history_and_unblocks_the_gate(service: RunService, store: FileStateStore) -> None:
    run_id = _legacy_run(service, store)
    before = store.load(run_id)
    events_before = store.read_events(run_id)
    approval = service.request_unit_tests_policy_approval(run_id, NA_SETTINGS)
    service.decide_approval(run_id, approval["id"], True, {"user": "tester", "interactive": True})
    after = service.apply_unit_tests_policy(run_id, NA_SETTINGS)

    assert after.unit_tests_policy["policy"] == "not_applicable"
    assert after.unit_tests_policy["source"] == "migration" and after.unit_tests_policy["approval_id"] == approval["id"]
    assert after.completed_steps == before.completed_steps and after.gates == before.gates
    assert after.current_state == before.current_state and after.status == before.status
    events = store.read_events(run_id)
    assert events[: len(events_before)] == events_before
    assert [e["type"] for e in events if e["type"] == "unit_tests_policy_applied"] == ["unit_tests_policy_applied"]
    applied = after.unit_tests_policy
    done = service.checkpoint(run_id, result(run_id, "DEV.GATES", gate_overrides={
        "unit_tests": {"status": "not_applicable", "inputs_hash": applied["policy_hash"]}}))
    assert done.current_state == "DEV.READY"


def test_apply_policy_is_rejected_when_not_applicable_or_already_frozen(service: RunService,
                                                                         store: FileStateStore) -> None:
    run_id = _legacy_run(service, store)
    with pytest.raises(ValidationError, match="no hay nada que aplicar"):
        service.request_unit_tests_policy_approval(run_id, ProjectSettings())
    frozen = service.start("US-2", "feature/y", NA_SETTINGS).run_id
    with pytest.raises(TransitionError, match="ya tiene una política"):
        service.request_unit_tests_policy_approval(frozen, NA_SETTINGS)


def test_apply_policy_rejects_run_with_passed_unit_evidence(service: RunService, store: FileStateStore) -> None:
    run_id = _legacy_run(service, store, "DEV.READY")
    assert store.load(run_id).gates["unit_tests"]["status"] == "passed"
    with pytest.raises(TransitionError, match="evidencia unit_tests passed"):
        service.request_unit_tests_policy_approval(run_id, NA_SETTINGS)


def test_approval_is_bound_to_the_proposed_policy(service: RunService, store: FileStateStore) -> None:
    run_id = _legacy_run(service, store)
    approve(service, run_id, unitpolicy.MIGRATION_ACTION)  # parámetros genéricos, no los de esta política
    with pytest.raises(PolicyViolation, match="aprobación"):
        service.apply_unit_tests_policy(run_id, NA_SETTINGS)


# -- CLI: gate run, QA y migración ------------------------------------------------------------------

def _cli(root: Path, *args: str):
    return CliRunner().invoke(main, [*args, "--project-dir", str(root)])


def _run_cli(root: Path, *args: str):
    return CliRunner().invoke(main, ["run", "--project-dir", str(root), *args])


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "feature/us-1"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i"],
                   cwd=tmp_path, check=True)
    return tmp_path


def _start(repo: Path, settings: ProjectSettings) -> str:
    service = RunService(FileStateStore(repo / ".devkit" / "runs"), git=GitPort(repo))
    return service.start("US-1", "feature/us-1", settings).run_id


def test_gate_run_records_not_applicable_without_executing_anything(repo: Path, monkeypatch) -> None:
    run_id = _start(repo, NA_SETTINGS)
    from devtools.commands import dev_cmd

    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("no debe ejecutarse ningún comando")

    monkeypatch.setattr(dev_cmd, "run_gate", boom, raising=False)
    monkeypatch.setattr(subprocess, "run", boom)
    out = _cli(repo, "gate", "run", run_id, "unit_tests", "--evidence")
    assert out.exit_code == 0, out.output
    problems: list[str] = []
    parsed = Evidence.parse(json.loads(out.output), "evidence", problems)
    assert problems == [] and parsed.status == "not_applicable" and parsed.inputs_hash == NA_HASH
    artifact = repo / ".devkit/runs" / run_id / "artifacts/gates/unit_tests.json"
    report = json.loads(artifact.read_text())
    assert report["status"] == "not_applicable" and report["reason"] == REASON
    assert report["report_artifacts"] == [] and not list(artifact.parent.glob("unit_tests-reports*"))


def test_gate_run_still_executes_when_required(repo: Path) -> None:
    run_id = _start(repo, ProjectSettings())
    out = _cli(repo, "gate", "run", run_id, "unit_tests", "--evidence")
    assert out.exit_code != 0 and "not_applicable" not in out.output


def test_qa_plan_accepts_only_authorized_not_applicable(repo: Path) -> None:
    acceptance = repo / "ac.json"
    acceptance.write_text(json.dumps([{"id": "AC-1", "text": "El usuario ve el saldo en la pantalla"}]))
    fw = ("--framework", "integration=rest-assured", "--framework", "e2e=espresso")

    def plan(run_id: str):
        return _cli(repo, "qa", "plan", run_id, "--acceptance", str(acceptance), "--build-sha", "a" * 40, *fw)

    na_run = _start(repo, NA_SETTINGS)
    assert plan(na_run).exit_code != 0  # sin registro DEV no hay evidencia
    assert _cli(repo, "gate", "run", na_run, "unit_tests", "--evidence").exit_code == 0
    assert plan(na_run).exit_code != 0  # el run aún no aceptó el estado en DEV.GATES
    store = FileStateStore(repo / ".devkit" / "runs")
    accepted = store.load(na_run)
    accepted.gates["unit_tests"] = {"status": "not_applicable", "inputs_hash": NA_HASH, "state": "DEV.GATES"}
    store.save(accepted, accepted.version)
    ok = plan(na_run)
    assert ok.exit_code == 0, ok.output

    # un registro manual con status passed o sin hash de política no sirve
    gate = repo / ".devkit/runs" / na_run / "artifacts/gates/unit_tests.json"
    stored = json.loads(gate.read_text())
    gate.write_text(json.dumps({**stored, "status": "passed"}))
    assert plan(na_run).exit_code != 0
    gate.write_text(json.dumps({**stored, "policy_hash": "sha256:" + "0" * 64}))
    assert plan(na_run).exit_code != 0

    # con política required el registro not_applicable tampoco sirve
    req_run = _start(repo, ProjectSettings())
    (repo / ".devkit/runs" / req_run / "artifacts/gates").mkdir(parents=True)
    (repo / ".devkit/runs" / req_run / "artifacts/gates/unit_tests.json").write_text(json.dumps(stored))
    refused = plan(req_run)
    assert refused.exit_code != 0 and "no está en estado passed" in refused.output


def test_cli_apply_unit_tests_policy_flow(repo: Path) -> None:
    run_id = _start(repo, ProjectSettings())
    store = FileStateStore(repo / ".devkit" / "runs")
    state = store.load(run_id)
    state.unit_tests_policy = None
    store.save(state, state.version)

    _write_config(repo, _unit_yaml("not_applicable", REASON))
    assert _run_cli(repo, "apply-unit-tests-policy", run_id).exit_code != 0  # sin aprobación
    requested = _run_cli(repo, "apply-unit-tests-policy", run_id, "--request", "--json")
    assert requested.exit_code == 0, requested.output
    approval_id = json.loads(requested.output)["id"]
    granted = _run_cli(repo, "grant", run_id, approval_id, "--user-message", "sí, aplica not_applicable")
    assert granted.exit_code == 0, granted.output
    applied = _run_cli(repo, "apply-unit-tests-policy", run_id, "--json")
    assert applied.exit_code == 0, applied.output
    assert json.loads(applied.output)["unit_tests_policy"]["source"] == "migration"
    status = _run_cli(repo, "status", run_id)
    assert "NO APLICA" in status.output and REASON in status.output
    again = _run_cli(repo, "apply-unit-tests-policy", run_id)
    assert again.exit_code != 0 and "congelada" in again.output
