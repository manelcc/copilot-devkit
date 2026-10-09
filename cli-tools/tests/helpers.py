from __future__ import annotations

from typing import Any

from devtools.runtime import machine

HASH = "sha256:" + "a" * 64


def evidence(gate_id: str, status: str = "passed", **overrides: Any) -> dict[str, Any]:
    data = {
        "gate_id": gate_id,
        "status": status,
        "tool": "pytest",
        "inputs_hash": HASH,
        "started_at": "2026-10-09T10:00:00+00:00",
        "finished_at": "2026-10-09T10:00:05+00:00",
        "summary": f"{gate_id} {status}",
    }
    data.update(overrides)
    return data


def approve(service: Any, run_id: str, action: str, params_hash: str = HASH) -> dict[str, Any]:
    """Solicita y concede una aprobación como lo haría una persona (los tests saltan el terminal interactivo)."""
    pending = service.request_approval(run_id, action, params_hash, "test")
    return service.decide_approval(run_id, pending["id"], True, {"user": "tester", "interactive": True})


def walk_to(service: Any, run_id: str, target: str) -> None:
    """Supera steps con evidencia válida y las aprobaciones que haga falta hasta llegar a `target`."""
    while service.get(run_id).current_state != target:
        state = service.get(run_id)
        extra: dict[str, Any] = {}
        for action in state.approval_requirements.get(state.current_state, []):
            approve(service, run_id, action)
            extra["approval_params"] = {action: HASH}
        service.checkpoint(run_id, result(run_id, state.current_state, **extra))


def result(run_id: str, state: str, status: str = "passed", gates: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    gate_ids = machine.DEFAULT_REQUIREMENTS.get(state, ()) if gates is None else gates
    payload: dict[str, Any] = {
        "run_id": run_id,
        "state": state,
        "status": status,
        "summary": f"{state} {status}",
        "evidence": [evidence(g) for g in gate_ids],
    }
    payload.update(extra)
    return payload
