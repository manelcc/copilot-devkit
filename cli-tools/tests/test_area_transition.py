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
from devtools.runtime.units import UnitStore

from .helpers import HASH, approve, result, walk_to


@pytest.fixture
def svc(store: FileStateStore) -> RunService:
    return RunService(store)


@pytest.fixture
def at_init_ready(svc: RunService) -> str:
    run_id = svc.start("US-1", "feature/x", ProjectSettings()).run_id
    walk_to(svc, run_id, "INIT.READY")
    return run_id


def _ready(run_id: str, params: str | None):
    extra = {} if params is None else {"approval_params": {"area_transition": params}}
    return result(run_id, "INIT.READY", **extra)


def test_leaving_an_area_requires_explicit_approval(svc, at_init_ready):
    svc.set_execution_mode(at_init_ready, "auto")
    with pytest.raises(TransitionError, match="area_transition"):
        svc.checkpoint(at_init_ready, _ready(at_init_ready, None))


def test_init_cannot_transition_to_dev_without_choosing_mode(svc, store):
    run_id = svc.start("US-1", "feature/x", ProjectSettings()).run_id
    walk_to(svc, run_id, "INIT.READY")
    with pytest.raises(TransitionError, match="selecciona el modo"):
        svc.checkpoint(run_id, _ready(run_id, None))


def test_mode_cannot_change_after_transition_approval_was_requested(svc, at_init_ready):
    svc.set_execution_mode(at_init_ready, "auto")
    params = machine.area_transition_hash(at_init_ready, "INIT.READY", execution_mode="auto")
    svc.request_approval(at_init_ready, "area_transition", params)
    with pytest.raises(TransitionError, match="resuelve la aprobación"):
        svc.set_execution_mode(at_init_ready, "manual")


def test_a_pending_approval_is_not_enough(svc, at_init_ready):
    svc.set_execution_mode(at_init_ready, "auto")
    params = machine.area_transition_hash(at_init_ready, "INIT.READY", execution_mode="auto")
    svc.request_approval(at_init_ready, "area_transition", params)
    with pytest.raises(TransitionError):
        svc.checkpoint(at_init_ready, _ready(at_init_ready, params))


def test_approval_bound_to_another_transition_is_rejected(svc, at_init_ready):
    approve(svc, at_init_ready, "area_transition", HASH)
    with pytest.raises(TransitionError, match="no corresponde"):
        svc.checkpoint(at_init_ready, _ready(at_init_ready, HASH))


def test_granted_approval_moves_to_dev_and_is_consumed(svc, at_init_ready):
    svc.set_execution_mode(at_init_ready, "auto")
    params = machine.area_transition_hash(at_init_ready, "INIT.READY", execution_mode="auto")
    approve(svc, at_init_ready, "area_transition", params)
    state = svc.checkpoint(at_init_ready, _ready(at_init_ready, params))
    assert state.current_state == "DEV.PREPARE"
    assert [a["status"] for a in state.approvals if a["action"] == "area_transition"] == ["consumed"]


def test_manual_to_agent_handoff_is_persisted_and_resumable(svc, store, at_init_ready):
    svc.set_execution_mode(at_init_ready, "manual")
    params = machine.area_transition_hash(at_init_ready, "INIT.READY", execution_mode="manual")
    approve(svc, at_init_ready, "area_transition", params)
    svc.checkpoint(at_init_ready, _ready(at_init_ready, params))
    svc.set_execution_mode(at_init_ready, "auto")
    state = svc.get(at_init_ready)
    assert state.current_state == "DEV.PREPARE" and state.execution_mode == "auto"
    events = [event["type"] for event in store.read_events(at_init_ready)]
    assert "dev_manual_to_agent_handoff" in events


@pytest.mark.parametrize(("initial", "target"), [("manual", "auto"), ("auto", "manual")])
def test_dev_mode_command_allows_handoff_during_gates(svc, store, at_init_ready, initial, target):
    svc.set_execution_mode(at_init_ready, initial)
    params = machine.area_transition_hash(at_init_ready, "INIT.READY", execution_mode=initial)
    approve(svc, at_init_ready, "area_transition", params)
    svc.checkpoint(at_init_ready, _ready(at_init_ready, params))
    walk_to(svc, at_init_ready, "DEV.GATES")
    units = UnitStore(store.root / at_init_ready)
    units.save([{
        "id": "P1", "change_id": "C1", "title": "Añadir estado", "ac_refs": ["AC-1"],
        "files": ["src/a.kt"], "tests": ["T1"], "status": "done", "owner": "human", "diff_hash": HASH,
    }])

    command = CliRunner().invoke(main, [
        "dev", "mode", "set", at_init_ready, target, "--project-dir", str(store.root.parent.parent),
    ])

    assert command.exit_code == 0, command.output
    state = svc.get(at_init_ready)
    assert state.current_state == "DEV.GATES" and state.execution_mode == target
    assert units.load()[0]["owner"] == "human"
    expected_event = "dev_manual_to_agent_handoff" if target == "auto" else "dev_execution_mode_changed"
    assert expected_event in [event["type"] for event in store.read_events(at_init_ready)]


def test_dev_mode_cannot_change_in_qa(svc, at_init_ready):
    walk_to(svc, at_init_ready, "QA.PLAN")
    with pytest.raises(TransitionError, match="solo cambia durante DEV"):
        svc.set_execution_mode(at_init_ready, "manual")


def test_dev_mode_command_reassigns_open_units_and_reports_resume_point(svc, store, at_init_ready):
    project_dir = store.root.parent.parent
    selected = CliRunner().invoke(main, [
        "dev", "mode", "set", at_init_ready, "manual", "--project-dir", str(project_dir),
    ])
    assert selected.exit_code == 0, selected.output
    requested = CliRunner().invoke(main, [
        "run", "--project-dir", str(project_dir), "request-area-approval", at_init_ready, "--json",
    ])
    assert requested.exit_code == 0, requested.output
    params = json.loads(requested.output)["approval_params"]["area_transition"]
    assert params == machine.area_transition_hash(at_init_ready, "INIT.READY", execution_mode="manual")
    approve(svc, at_init_ready, "area_transition", params)
    svc.checkpoint(at_init_ready, _ready(at_init_ready, params))
    plan = {
        "changes": [{"id": "C1", "acceptance_criteria": ["AC-1"], "files": ["src/a.kt"], "tests": ["T1"]}],
        "implementation_steps": [
            {"id": "P1", "change_id": "C1", "title": "Añadir estado", "file": "src/a.kt", "test_refs": ["T1"]},
        ],
    }
    units = UnitStore(store.root / at_init_ready)
    plan_file = project_dir / "plan.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    initialized = CliRunner().invoke(main, [
        "unit", "init", at_init_ready, "--plan", str(plan_file), "--project-dir", str(project_dir),
    ])
    assert initialized.exit_code == 0, initialized.output
    assert units.load()[0]["owner"] == "human"

    result = CliRunner().invoke(main, [
        "dev", "mode", "set", at_init_ready, "auto", "--project-dir", str(project_dir),
    ])

    assert result.exit_code == 0, result.output
    assert '"execution_mode": "auto"' in result.output
    assert '"unit": "P1"' in result.output and '"owner": "agent"' in result.output
    assert units.load()[0]["owner"] == "agent"


def test_hash_differs_per_run_and_per_transition():
    assert machine.area_transition_hash("a", "INIT.READY") != machine.area_transition_hash("b", "INIT.READY")
    assert machine.area_transition_hash("a", "INIT.READY") != machine.area_transition_hash("a", "DEV.READY")
    assert machine.area_transition_hash("a", "INIT.READY", execution_mode="manual") != (
        machine.area_transition_hash("a", "INIT.READY", execution_mode="auto")
    )
