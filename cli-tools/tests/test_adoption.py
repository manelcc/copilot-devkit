from __future__ import annotations

import pytest

from devtools.runtime import machine
from devtools.runtime.errors import PolicyViolation, TransitionError, ValidationError
from devtools.runtime.projectconfig import ProjectSettings

from .helpers import result


def _adopt(service, settings, area, **kw):
    return service.start("US-9", "feature/us-9", settings, area=area, adopt=True,
                         reason=kw.pop("reason", "desarrollo previo hecho a mano"), **kw)


def test_entering_another_area_requires_adopt(service, settings):
    with pytest.raises(ValidationError, match="--adopt"):
        service.start("US-9", "feature/x", settings, area="DEV")


def test_init_context_cannot_pass_without_documentation_evidence(service, settings):
    run_id = service.start("US-9", "feature/us-9", settings).run_id
    from .helpers import walk_to

    walk_to(service, run_id, "INIT.CONTEXT")
    with pytest.raises(TransitionError, match="documentation_context"):
        service.checkpoint(run_id, result(run_id, "INIT.CONTEXT", gates=["project_context"]))
    state = service.checkpoint(run_id, result(run_id, "INIT.CONTEXT"))
    assert state.current_state == "INIT.PLAN"


def test_work_item_checkpoint_requires_confirmed_gitlab_backlog_transition(service, settings):
    run_id = service.start("22", "feature/us-05-cardioscoring", settings).run_id
    from .helpers import walk_to

    walk_to(service, run_id, "INIT.WORK_ITEM")
    with pytest.raises(TransitionError) as caught:
        service.checkpoint(run_id, result(run_id, "INIT.WORK_ITEM", gates=["work_item_resolved"]))
    assert "IN-PROGRESS" in str(caught.value)
    assert "backlog_in_progress" in str(caught.value)

    service.record_backlog_transition(
        run_id, "22", "gitlab", "IN-PROGRESS", ["IN-PROGRESS"], "IN-PROGRESS", "BACKLOG",
    )
    state = service.checkpoint(run_id, result(run_id, "INIT.WORK_ITEM"))
    assert state.current_state == "INIT.BASELINE"


def test_work_item_checkpoint_accepts_explicit_user_confirmation(service, settings):
    run_id = service.start("22", "feature/us-05-cardioscoring", settings).run_id
    from .helpers import walk_to

    walk_to(service, run_id, "INIT.WORK_ITEM")
    service.record_backlog_user_confirmation(run_id, "22")

    state = service.checkpoint(run_id, result(run_id, "INIT.WORK_ITEM"))

    assert state.current_state == "INIT.BASELINE"
    assert state.backlog_transition["verification"] == "user_confirmed"
    assert state.backlog_transition["confirmed"] is True


@pytest.mark.parametrize(
    "kwargs, fragment",
    [
        ({"area": "INIT", "adopt": True, "reason": "x"}, "INIT"),
        ({"area": "DEV", "adopt": True, "reason": " "}, "motivo"),
        ({"area": "DEV", "adopt": True, "reason": "x", "mr": "!12"}, "--mr"),
        ({"area": "OPS", "adopt": True, "reason": "x"}, "desconocida"),
    ],
)
def test_adoption_inputs_are_validated(service, settings, kwargs, fragment):
    with pytest.raises(ValidationError, match=fragment):
        service.start("US-9", "feature/x", settings, **kwargs)


def test_adoption_still_refuses_protected_branches(service, settings):
    with pytest.raises(PolicyViolation):
        service.start("US-9", "develop", settings, area="DEV", adopt=True, reason="x")


def test_adopting_dev_marks_previous_steps_as_unverified(service, settings):
    state = _adopt(service, settings, "DEV")
    assert state.current_state == "DEV.PREPARE"
    init_steps = [s for s in machine.ALL_STATES if s.startswith("INIT.")]
    assert {s["id"] for s in state.completed_steps} == set(init_steps)
    assert all(s["adopted"] and s["checkpoint"] is None for s in state.completed_steps)
    assert state.adoption["unverified_steps"] == [s["id"] for s in state.completed_steps]
    assert state.adoption["reason"] == "desarrollo previo hecho a mano"


def test_adopted_area_demands_extra_evidence_before_moving_on(service, settings):
    run_id = _adopt(service, settings, "DEV").run_id
    service.set_execution_mode(run_id, "auto")
    with pytest.raises(TransitionError) as caught:
        service.checkpoint(run_id, result(run_id, "DEV.PREPARE"))
    text = str(caught.value)
    for gate in ("stack_detection", "capability_manifest", "work_item_resolved"):
        assert gate in text
    state = service.checkpoint(run_id, result(run_id, "DEV.PREPARE", gates=machine.ADOPTION_REQUIREMENTS["DEV"]))
    assert state.current_state == "DEV.IMPLEMENT"


def test_dev_gates_block_without_both_quality_audits_even_for_older_runs(service, settings):
    run_id = _adopt(service, settings, "DEV").run_id
    service.set_execution_mode(run_id, "auto")
    service.checkpoint(
        run_id, result(run_id, "DEV.PREPARE", gates=machine.ADOPTION_REQUIREMENTS["DEV"])
    )
    service.checkpoint(run_id, result(run_id, "DEV.IMPLEMENT"))

    # Emulate a run persisted by an older CLI version before these gates were contractual.
    state = service.store.load(run_id)
    state.requirements["DEV.GATES"] = [
        gate for gate in state.requirements["DEV.GATES"] if gate not in ("clean_code", "architecture")
    ]
    service.store.save(state, state.version)

    missing_audits = [gate for gate in machine.DEFAULT_REQUIREMENTS["DEV.GATES"]
                      if gate not in ("clean_code", "architecture")]
    with pytest.raises(TransitionError) as caught:
        service.checkpoint(run_id, result(run_id, "DEV.GATES", gates=missing_audits))
    assert "clean_code" in str(caught.value)
    assert "architecture" in str(caught.value)
    assert {"clean_code", "architecture"} <= set(service.next_info(run_id)["required_gates"])

    state = service.checkpoint(run_id, result(run_id, "DEV.GATES"))
    assert state.current_state == "DEV.READY"


def test_adopting_integration_reruns_local_gates_before_committing(service, settings):
    state = _adopt(service, settings, "INT")
    assert state.current_state == "INT.COMMIT"
    required = state.requirements["INT.COMMIT"]
    assert {
        "build", "static_analysis", "unit_tests", "secrets_scan",
        "clean_code", "architecture", "commit_recorded",
    } <= set(required)
    assert "INT.CI_REPAIR" not in {s["id"] for s in state.completed_steps}
    assert {s["id"] for s in state.completed_steps} >= {"DEV.GATES", "DEV.READY"}


def test_adopting_qa_precedes_integration_and_needs_local_evidence(service, settings):
    state = _adopt(service, settings, "QA", mr="!77")
    assert state.current_state == "QA.PLAN" and state.adoption["mr"] == "!77"
    assert {"build", "unit_tests", "qa_plan"} <= set(state.requirements["QA.PLAN"])
    assert not {"mr_recorded", "ci_green"} & set(state.requirements["QA.PLAN"])
    assert "DEV.READY" in {s["id"] for s in state.completed_steps}
    assert not any(s["id"].startswith("INT.") for s in state.completed_steps)


def test_status_and_events_expose_the_adoption(service, settings, store):
    state = _adopt(service, settings, "DEV")
    info = service.status(state.run_id)
    assert info["adoption"]["area"] == "DEV" and len(info["adoption"]["unverified_steps"]) == 9
    assert store.read_events(state.run_id)[0]["type"] == "run_adopted"


def test_adopted_run_can_complete_the_rest_of_the_workflow(service, settings):
    from .helpers import walk_to

    run_id = _adopt(service, settings, "QA", mr="!1").run_id
    # el primer step exige la evidencia extra de la adopción
    service.checkpoint(run_id, result(run_id, "QA.PLAN", gates=machine.ADOPTION_REQUIREMENTS["QA"] + ("qa_plan",)))
    walk_to(service, run_id, machine.COMPLETED)
    assert service.get(run_id).status == "completed"


def test_machine_helpers_for_adoption():
    assert machine.first_state_of("INT") == "INT.COMMIT"
    assert machine.states_before("INIT.DISCOVER") == []
    assert "INT.CI_REPAIR" not in machine.states_before("QA.PLAN")
    assert machine.AREA_ALIASES["development"] == "DEV"
    assert ProjectSettings().agent.enabled
