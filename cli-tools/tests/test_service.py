from __future__ import annotations

import pytest

from devtools.runtime import machine
from devtools.runtime.errors import NotFound, PolicyViolation, TransitionError, ValidationError
from devtools.runtime.projectconfig import AgentSettings, ProjectSettings
from devtools.runtime.service import RunService, is_protected_branch

from .helpers import evidence, result, walk_to


def _start(service: RunService, settings: ProjectSettings) -> str:
    return service.start("US-123", "feature/us-123", settings).run_id


_walk_to = walk_to


# -- inicio -----------------------------------------------------------------

@pytest.mark.parametrize("branch", ["develop", "main", "master", "release/1.2"])
def test_start_refuses_protected_branches(service, settings, branch):
    with pytest.raises(PolicyViolation, match="protegida"):
        service.start("US-1", branch, settings)


def test_start_honours_project_protected_branches(service):
    custom = ProjectSettings(protected_branches=("develop", "integration"))
    with pytest.raises(PolicyViolation):
        service.start("US-1", "integration", custom)


def test_start_refuses_when_agent_is_disabled(service):
    off = ProjectSettings(agent=AgentSettings(enabled=False))
    with pytest.raises(PolicyViolation, match="desactivado"):
        service.start("US-1", "feature/x", off)


def test_start_validates_inputs(service, settings):
    with pytest.raises(ValidationError):
        service.start("  ", "feature/x", settings)
    with pytest.raises(ValidationError):
        service.start("US-1", "", settings)


def test_start_creates_run_in_first_state_with_event(service, settings, store):
    state = service.start("US-123", "feature/us-123", settings)
    assert state.current_state == machine.FIRST_STATE and state.status == "active"
    assert state.run_id.startswith("us-123-20261009-")
    assert store.read_events(state.run_id)[0]["type"] == "run_started"


def test_is_protected_branch_patterns():
    assert is_protected_branch("release/2", ("release/*",))
    assert not is_protected_branch("feature/release", ("release/*",))


# -- gates -----------------------------------------------------------------

def test_passing_step_advances_and_records_everything(service, settings):
    run_id = _start(service, settings)
    state = service.checkpoint(run_id, result(run_id, "INIT.DISCOVER", artifacts=["artifact://inv.json"],
                                              pending_items=["revisar módulos"], resume_hint="continuar en CONFIG"))
    assert state.current_state == "INIT.STACK_DETECT"
    assert state.completed_steps[0]["id"] == "INIT.DISCOVER"
    assert state.gates["project_inventory"]["status"] == "passed"
    assert state.artifacts[0]["uri"] == "artifact://inv.json"
    assert state.pending_items == ["revisar módulos"]
    assert state.recovery == {"last_safe_checkpoint": "cp-0001", "resume_hint": "continuar en CONFIG"}


def test_missing_evidence_is_rejected_and_logged(service, settings, store):
    run_id = _start(service, settings)
    with pytest.raises(TransitionError, match="project_inventory"):
        service.checkpoint(run_id, result(run_id, "INIT.DISCOVER", gates=[]))
    assert service.get(run_id).current_state == "INIT.DISCOVER"
    assert store.read_events(run_id)[-1]["type"] == "checkpoint_rejected"


def test_failed_evidence_cannot_pass_a_step(service, settings):
    run_id = _start(service, settings)
    payload = result(run_id, "INIT.DISCOVER", gates=[])
    payload["evidence"] = [evidence("project_inventory", "failed")]
    with pytest.raises(TransitionError, match="no está superado"):
        service.checkpoint(run_id, payload)


def test_result_for_another_step_or_run_is_rejected(service, settings):
    run_id = _start(service, settings)
    with pytest.raises(TransitionError, match="step"):
        service.checkpoint(run_id, result(run_id, "INIT.CONFIG"))
    with pytest.raises(TransitionError, match="run"):
        service.checkpoint(run_id, result("otro-run-1", "INIT.DISCOVER"))


def test_cannot_skip_steps(service, settings):
    run_id = _start(service, settings)
    with pytest.raises(TransitionError, match="no permitida"):
        service.checkpoint(run_id, result(run_id, "INIT.DISCOVER", next_state="DEV.PREPARE"))


def test_pending_approval_blocks_passing(service, settings, store):
    run_id = _start(service, settings)
    state = store.load(run_id)
    state.approvals.append({"id": "a1", "status": "pending"})
    store.save(state, state.version)
    with pytest.raises(TransitionError, match="aprobación"):
        service.checkpoint(run_id, result(run_id, "INIT.DISCOVER"))


def test_project_can_tighten_requirements(service, settings, store):
    run_id = _start(service, settings)
    state = store.load(run_id)
    state.requirements["INIT.DISCOVER"].append("extra_gate")
    store.save(state, state.version)
    with pytest.raises(TransitionError, match="extra_gate"):
        service.checkpoint(run_id, result(run_id, "INIT.DISCOVER"))


# -- fallos, bloqueos y límites ----------------------------------------------------

def test_repeated_failures_block_the_run_and_resume_resets(service, settings):
    run_id = _start(service, settings)
    for expected in (1, 2):
        state = service.checkpoint(run_id, result(run_id, "INIT.DISCOVER", "failed", gates=[]))
        assert state.attempt == expected and state.status == "active"
    state = service.checkpoint(run_id, result(run_id, "INIT.DISCOVER", "failed", gates=[]))
    assert state.status == "blocked"
    assert state.blockers[-1]["code"] == "max_attempts_exceeded"
    resumed = service.resume(run_id, note="causa corregida")
    assert resumed.status == "active" and resumed.attempt == 0
    assert "resolved_at" in resumed.blockers[-1]
    assert service.status(run_id)["open_blockers"] == []


def test_explicit_block_and_actionable_status(service, settings):
    run_id = _start(service, settings)
    state = service.checkpoint(
        run_id,
        result(run_id, "INIT.DISCOVER", "blocked", gates=[], blocker={"code": "us_ambigua", "description": "AC contradictorios"}),
    )
    assert state.status == "blocked"
    with pytest.raises(TransitionError, match="activo"):
        service.checkpoint(run_id, result(run_id, "INIT.DISCOVER"))
    assert service.status(run_id)["open_blockers"][0]["code"] == "us_ambigua"


def test_pause_and_resume(service, settings):
    run_id = _start(service, settings)
    assert service.pause(run_id, "fin de jornada").status == "paused"
    with pytest.raises(TransitionError):
        service.pause(run_id)
    assert service.resume(run_id).status == "active"
    with pytest.raises(TransitionError):
        service.resume(run_id)


def test_abort_is_terminal(service, settings):
    run_id = _start(service, settings)
    assert service.abort(run_id, "cancelado").status == "aborted"
    with pytest.raises(TransitionError):
        service.abort(run_id, "otra vez")
    with pytest.raises(TransitionError):
        service.resume(run_id)


def test_ci_repair_loop_is_bounded(service, settings):
    run_id = _start(service, settings)
    _walk_to(service, run_id, "INT.CI_MONITOR")
    for cycle in range(4):
        state = service.checkpoint(run_id, result(run_id, "INT.CI_MONITOR", "failed", gates=[]))
        assert state.current_state == "INT.CI_REPAIR" and state.loops["INT.CI_REPAIR"] == cycle + 1
        state = service.checkpoint(run_id, result(run_id, "INT.CI_REPAIR"))
        assert state.current_state == "INT.CI_MONITOR"
    state = service.checkpoint(run_id, result(run_id, "INT.CI_MONITOR", "failed", gates=[]))
    assert state.status == "blocked" and state.blockers[-1]["code"] == "max_repair_cycles_exceeded"
    assert state.current_state == "INT.CI_MONITOR"


def test_int_ready_requires_verified_merge(service, settings):
    run_id = _start(service, settings)
    walk_to(service, run_id, "INT.MERGE")

    with pytest.raises(TransitionError, match="falta evidencia"):
        service.checkpoint(run_id, result(run_id, "INT.MERGE"))

    service.record_merge_result(
        run_id, "gitlab", "17", "https://gitlab.example/merge_requests/17", "feature/us-123",
        "develop", "a" * 40, True,
    )
    with pytest.raises(TransitionError, match="TESTING"):
        service.checkpoint(run_id, result(run_id, "INT.MERGE"))

    service.record_backlog_testing(run_id, "US-123", ["TESTING"], "IN-PROGRESS", "TESTING")
    state = service.checkpoint(run_id, result(run_id, "INT.MERGE"))

    assert state.current_state == "INT.READY"


# -- flujo completo y consulta -----------------------------------------------------------

def test_full_workflow_completes_and_status_reflects_it(service, settings, store):
    run_id = _start(service, settings)
    _walk_to(service, run_id, machine.COMPLETED)
    info = service.status(run_id)
    assert info["status"] == "completed" and info["current_state"] == machine.COMPLETED
    # sin COMPLETED, CI_REPAIR ni los steps de LEARN (opt-in)
    assert info["completed_steps"] == len(machine.ALL_STATES) - 2 - len(machine.AREA_STEPS["LEARN"])
    kinds = {e["type"] for e in store.read_events(run_id)}
    assert {"run_started", "checkpoint_accepted"} <= kinds


def test_next_info_describes_the_contract(service, settings):
    run_id = _start(service, settings)
    info = service.next_info(run_id)
    assert info["required_gates"] == ["project_inventory"]
    assert info["allowed_next"] == {"passed": ["INIT.STACK_DETECT"], "failed": []}


def test_list_and_latest_open_run(service, settings):
    first = _start(service, settings)
    second = service.start("US-124", "feature/us-124", settings).run_id
    service.abort(first, "x")
    assert service.latest_open_run() == second
    assert {r["run_id"] for r in service.list_runs()} == {first, second}
    service.abort(second, "x")
    with pytest.raises(NotFound):
        service.latest_open_run()


def test_repeated_identical_blocker_is_not_duplicated(service, settings):
    run_id = _start(service, settings)
    blocked = result(run_id, "INIT.DISCOVER", "blocked", gates=[],
                     blocker={"code": "faltan_datos", "description": "sitio, idioma, limpieza"})
    service.checkpoint(run_id, blocked)
    service.resume(run_id)
    state = service.checkpoint(run_id, blocked)
    assert len(state.blockers) == 1 and state.blockers[0]["repeats"] == 1
    status = service.status(run_id)
    assert "reintentado 1 veces" in status["blocker_digest"]
    service.resume(run_id, note="sitio: Casanova planta 2")
    state = service.checkpoint(run_id, blocked)
    assert len(state.blockers) == 2
