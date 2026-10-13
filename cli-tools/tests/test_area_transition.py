from __future__ import annotations

import pytest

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
def at_init_ready(svc: RunService) -> str:
    run_id = svc.start("US-1", "feature/x", ProjectSettings()).run_id
    walk_to(svc, run_id, "INIT.READY")
    return run_id


def _ready(run_id: str, params: str | None):
    extra = {} if params is None else {"approval_params": {"area_transition": params}}
    return result(run_id, "INIT.READY", **extra)


def test_leaving_an_area_requires_explicit_approval(svc, at_init_ready):
    with pytest.raises(TransitionError, match="area_transition"):
        svc.checkpoint(at_init_ready, _ready(at_init_ready, None))


def test_a_pending_approval_is_not_enough(svc, at_init_ready):
    params = machine.area_transition_hash(at_init_ready, "INIT.READY")
    svc.request_approval(at_init_ready, "area_transition", params)
    with pytest.raises(TransitionError):
        svc.checkpoint(at_init_ready, _ready(at_init_ready, params))


def test_approval_bound_to_another_transition_is_rejected(svc, at_init_ready):
    approve(svc, at_init_ready, "area_transition", HASH)
    with pytest.raises(TransitionError, match="no corresponde"):
        svc.checkpoint(at_init_ready, _ready(at_init_ready, HASH))


def test_granted_approval_moves_to_dev_and_is_consumed(svc, at_init_ready):
    params = machine.area_transition_hash(at_init_ready, "INIT.READY")
    approve(svc, at_init_ready, "area_transition", params)
    state = svc.checkpoint(at_init_ready, _ready(at_init_ready, params))
    assert state.current_state == "DEV.PREPARE"
    assert [a["status"] for a in state.approvals if a["action"] == "area_transition"] == ["consumed"]


def test_hash_differs_per_run_and_per_transition():
    assert machine.area_transition_hash("a", "INIT.READY") != machine.area_transition_hash("b", "INIT.READY")
    assert machine.area_transition_hash("a", "INIT.READY") != machine.area_transition_hash("a", "DEV.READY")
