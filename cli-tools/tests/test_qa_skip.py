from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime import machine
from devtools.runtime.errors import TransitionError
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore

from .helpers import HASH, approve, result, walk_to


@pytest.fixture
def svc(store: FileStateStore) -> RunService:
    return RunService(store)


@pytest.fixture
def at_dev_ready(svc: RunService) -> str:
    run_id = svc.start("US-1", "feature/x", ProjectSettings()).run_id
    walk_to(svc, run_id, "DEV.READY")
    return run_id


def _skip(run_id: str, **approvals: str):
    params = machine.area_transition_hash(run_id, "DEV.READY", machine.QA_SKIP_TARGET)
    return result(run_id, "DEV.READY", next_state="LEARN.HARVEST",
                  approval_params={"area_transition": params, **{k: params for k in approvals}}), params


def test_dev_ready_requires_an_explicit_next_state(svc, at_dev_ready):
    with pytest.raises(TransitionError, match="next_state"):
        svc.checkpoint(at_dev_ready, result(at_dev_ready, "DEV.READY"))


def test_normal_path_goes_through_qa_then_int(svc, at_dev_ready):
    params = machine.area_transition_hash(at_dev_ready, "DEV.READY")
    approve(svc, at_dev_ready, "area_transition", params)
    state = svc.checkpoint(at_dev_ready, result(
        at_dev_ready, "DEV.READY", next_state="QA.PLAN", approval_params={"area_transition": params}))
    assert state.current_state == "QA.PLAN"
    walk_to(svc, at_dev_ready, "QA.READY")
    walk_to(svc, at_dev_ready, "LEARN.HARVEST")
    assert svc.get(at_dev_ready).current_state == "LEARN.HARVEST"


def test_deferring_qa_needs_its_own_approval(svc, at_dev_ready):
    payload, params = _skip(at_dev_ready)
    with pytest.raises(TransitionError, match="area_transition"):
        svc.checkpoint(at_dev_ready, payload)
    approve(svc, at_dev_ready, "area_transition", params)
    assert svc.checkpoint(at_dev_ready, payload).current_state == "LEARN.HARVEST"


def test_normal_transition_approval_cannot_be_reused_to_skip_qa(svc, at_dev_ready):
    normal = machine.area_transition_hash(at_dev_ready, "DEV.READY")
    approve(svc, at_dev_ready, "area_transition", normal)
    payload, _ = _skip(at_dev_ready)
    payload["approval_params"]["area_transition"] = normal
    with pytest.raises(TransitionError, match="no corresponde"):
        svc.checkpoint(at_dev_ready, payload)


def test_automatable_plan_makes_skipping_qa_need_a_waiver(svc, at_dev_ready):
    svc.set_qa_policy(at_dev_ready, {"required": True, "full": 2})
    payload, params = _skip(at_dev_ready, qa_waiver="x")
    approve(svc, at_dev_ready, "area_transition", params)
    with pytest.raises(TransitionError, match="qa_waiver"):
        svc.checkpoint(at_dev_ready, payload)
    approve(svc, at_dev_ready, "qa_waiver", params)
    state = svc.checkpoint(at_dev_ready, payload)
    assert state.current_state == "LEARN.HARVEST"
    assert {a["status"] for a in state.approvals if a["action"] == "qa_waiver"} == {"consumed"}


def test_waiver_is_not_needed_when_plan_has_no_automatable_cards(svc, at_dev_ready):
    svc.set_qa_policy(at_dev_ready, {"required": False, "full": 0})
    payload, params = _skip(at_dev_ready)
    approve(svc, at_dev_ready, "area_transition", params)
    assert svc.checkpoint(at_dev_ready, payload).current_state == "LEARN.HARVEST"


@pytest.fixture
def at_qa_execute(svc: RunService) -> str:
    run_id = svc.start("US-2", "feature/x", ProjectSettings()).run_id
    walk_to(svc, run_id, "QA.EXECUTE")
    return run_id


def test_started_qa_deferral_requires_both_approvals_and_preserves_pending(svc, at_qa_execute):
    params = machine.area_transition_hash(at_qa_execute, "QA.EXECUTE", machine.QA_SKIP_TARGET)
    with pytest.raises(TransitionError, match="area_transition y qa_waiver"):
        svc.defer_qa(at_qa_execute)
    approve(svc, at_qa_execute, "area_transition", params)
    with pytest.raises(TransitionError, match="area_transition y qa_waiver"):
        svc.defer_qa(at_qa_execute)
    approve(svc, at_qa_execute, "qa_waiver", params)
    before = svc.get(at_qa_execute)
    state = svc.defer_qa(at_qa_execute)
    assert state.current_state == "LEARN.HARVEST"
    assert state.checkpoints[-1]["status"] == "deferred"
    assert state.pending_items == before.pending_items
    assert state.gates == before.gates
    assert not any(step["id"] == "QA.EXECUTE" for step in state.completed_steps)
    assert {a["status"] for a in state.approvals if a["state"] == "QA.EXECUTE"} == {"consumed"}


def test_started_qa_deferral_refuses_unclassified_failure(svc, store, at_qa_execute):
    params = machine.area_transition_hash(at_qa_execute, "QA.EXECUTE", machine.QA_SKIP_TARGET)
    approve(svc, at_qa_execute, "area_transition", params)
    approve(svc, at_qa_execute, "qa_waiver", params)
    qdir = store.root / at_qa_execute / "qa"
    qdir.mkdir()
    (qdir / "raw-report.json").write_text(json.dumps({"cases": [{"status": "failed"}]}))
    with pytest.raises(TransitionError, match="triage"):
        svc.defer_qa(at_qa_execute)
    assert svc.get(at_qa_execute).current_state == "QA.EXECUTE"


def test_started_qa_deferral_cannot_reuse_wrong_target_approval(svc, at_qa_execute):
    correct = machine.area_transition_hash(at_qa_execute, "QA.EXECUTE", machine.QA_SKIP_TARGET)
    approve(svc, at_qa_execute, "area_transition", correct)
    approve(svc, at_qa_execute, "qa_waiver", HASH)
    with pytest.raises(TransitionError, match="qa_waiver"):
        svc.defer_qa(at_qa_execute)


def test_started_qa_deferral_does_not_skip_other_required_gates(svc, store, at_qa_execute):
    state = svc.get(at_qa_execute)
    state.requirements["QA.EXECUTE"] = ["qa_execution", "security_review"]
    store.save(state, state.version)
    with pytest.raises(TransitionError, match="security_review"):
        svc.defer_qa(at_qa_execute)


def test_cli_requests_both_approvals_for_started_qa(svc, store, at_qa_execute):
    project_dir = store.root.parent.parent
    runner = CliRunner()
    response = runner.invoke(main, [
        "run", "--project-dir", str(project_dir), "request-area-approval", at_qa_execute,
        "--skip-qa", "--reason", "diferir QA", "--json",
    ])
    assert response.exit_code == 0, response.output
    request = json.loads(response.output)
    assert request["qa_waiver"]["action"] == "qa_waiver"
    assert set(request["approval_params"]) == {"area_transition", "qa_waiver"}
    for approval in (request, request["qa_waiver"]):
        svc.decide_approval(at_qa_execute, approval["id"], True, {"user": "tester"})
    response = runner.invoke(main, ["run", "--project-dir", str(project_dir), "defer-qa", at_qa_execute, "--json"])
    assert response.exit_code == 0, response.output
    assert json.loads(response.output)["qa"] == "deferred"
