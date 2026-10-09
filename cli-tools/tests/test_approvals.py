from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from devtools.runtime.errors import NotFound, TransitionError, ValidationError
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore

from .helpers import HASH, approve, result, walk_to

OTHER_HASH = "sha256:" + "b" * 64


class MutableClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 10, 9, 10, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, hours: float) -> None:
        self.now += timedelta(hours=hours)


@pytest.fixture
def clock() -> MutableClock:
    return MutableClock()


@pytest.fixture
def svc(store: FileStateStore, clock: MutableClock) -> RunService:
    return RunService(store, clock=clock)


@pytest.fixture
def at_plan(svc: RunService) -> str:
    run_id = svc.start("US-1", "feature/x", ProjectSettings()).run_id
    walk_to(svc, run_id, "INIT.PLAN")
    return run_id


def _plan_result(run_id: str, params_hash: str | None = HASH):
    extra = {} if params_hash is None else {"approval_params": {"plan_approval": params_hash}}
    return result(run_id, "INIT.PLAN", **extra)


def test_plan_step_needs_approval_params(svc, at_plan):
    with pytest.raises(TransitionError, match="approval_params"):
        svc.checkpoint(at_plan, _plan_result(at_plan, None))


def test_plan_step_cannot_pass_without_a_granted_approval(svc, at_plan):
    with pytest.raises(TransitionError, match="aprobación concedida"):
        svc.checkpoint(at_plan, _plan_result(at_plan))


def test_pending_approval_blocks_the_step(svc, at_plan):
    svc.request_approval(at_plan, "plan_approval", HASH)
    with pytest.raises(TransitionError, match="pendiente"):
        svc.checkpoint(at_plan, _plan_result(at_plan))


def test_approval_is_bound_to_exact_parameters(svc, at_plan):
    approve(svc, at_plan, "plan_approval", HASH)
    with pytest.raises(TransitionError, match="con esos parámetros"):
        svc.checkpoint(at_plan, _plan_result(at_plan, OTHER_HASH))


def test_granted_approval_lets_the_step_pass_and_is_consumed(svc, at_plan):
    granted = approve(svc, at_plan, "plan_approval")
    state = svc.checkpoint(at_plan, _plan_result(at_plan))
    assert state.current_state == "INIT.READY"
    assert state.approvals[0]["status"] == "consumed"
    assert state.completed_steps[-1]["approvals"] == [granted["id"]]


def test_a_consumed_approval_cannot_be_reused_for_the_same_action(svc, at_plan):
    approve(svc, at_plan, "plan_approval")
    svc.checkpoint(at_plan, _plan_result(at_plan))
    state = svc.get(at_plan)
    state.current_state = "INIT.PLAN"  # simula volver al step
    svc.store.save(state, state.version)
    with pytest.raises(TransitionError, match="aprobación concedida"):
        svc.checkpoint(at_plan, _plan_result(at_plan))


def test_a_failed_attempt_does_not_consume_the_approval(svc, at_plan):
    approve(svc, at_plan, "plan_approval")
    svc.checkpoint(at_plan, result(at_plan, "INIT.PLAN", "failed", gates=[]))
    assert svc.get(at_plan).approvals[0]["status"] == "granted"
    assert svc.checkpoint(at_plan, _plan_result(at_plan)).current_state == "INIT.READY"


def test_denied_approval_is_never_usable_and_does_not_block(svc, at_plan):
    pending = svc.request_approval(at_plan, "plan_approval", HASH)
    svc.decide_approval(at_plan, pending["id"], False, {"user": "t"}, "no")
    with pytest.raises(TransitionError, match="aprobación concedida"):
        svc.checkpoint(at_plan, _plan_result(at_plan))


def test_expired_approval_is_rejected_when_deciding(svc, clock, at_plan):
    pending = svc.request_approval(at_plan, "plan_approval", HASH, ttl_hours=1)
    clock.advance(2)
    with pytest.raises(TransitionError, match="caducó"):
        svc.decide_approval(at_plan, pending["id"], True, {"user": "t"})
    assert svc.list_approvals(at_plan)[0]["status"] == "expired"


def test_granted_approval_that_expires_before_use_is_rejected(svc, clock, at_plan):
    pending = svc.request_approval(at_plan, "plan_approval", HASH, ttl_hours=1)
    svc.decide_approval(at_plan, pending["id"], True, {"user": "t"})
    clock.advance(2)
    with pytest.raises(TransitionError, match="aprobación concedida"):
        svc.checkpoint(at_plan, _plan_result(at_plan))


def test_requesting_twice_is_idempotent(svc, at_plan):
    first = svc.request_approval(at_plan, "plan_approval", HASH)
    second = svc.request_approval(at_plan, "plan_approval", HASH)
    assert first["id"] == second["id"] and len(svc.list_approvals(at_plan)) == 1


def test_decisions_are_audited(svc, store, at_plan):
    approve(svc, at_plan, "plan_approval")
    kinds = [e["type"] for e in store.read_events(at_plan)]
    assert "approval_requested" in kinds and "approval_granted" in kinds
    granted = next(e for e in store.read_events(at_plan) if e["type"] == "approval_granted")
    assert granted["payload"]["approval"]["decided_by"] == {"user": "tester", "interactive": True}


def test_cannot_decide_twice_or_unknown(svc, at_plan):
    granted = approve(svc, at_plan, "plan_approval")
    with pytest.raises(TransitionError, match="ya está"):
        svc.decide_approval(at_plan, granted["id"], True, {"user": "t"})
    with pytest.raises(NotFound):
        svc.decide_approval(at_plan, "ap-9999", True, {"user": "t"})


@pytest.mark.parametrize(
    "action, params_hash, ttl",
    [("Plan Approval", HASH, 24), ("plan_approval", "abc", 24), ("plan_approval", HASH, 0), ("plan_approval", HASH, 500)],
)
def test_request_validates_inputs(svc, at_plan, action, params_hash, ttl):
    with pytest.raises(ValidationError):
        svc.request_approval(at_plan, action, params_hash, ttl_hours=ttl)


def test_terminal_run_accepts_no_new_requests(svc, at_plan):
    svc.abort(at_plan, "x")
    with pytest.raises(TransitionError):
        svc.request_approval(at_plan, "plan_approval", HASH)
