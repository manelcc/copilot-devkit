from __future__ import annotations

import pytest

from devtools.runtime import machine
from devtools.runtime.errors import TransitionError
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore

from .helpers import approve, result, walk_to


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
