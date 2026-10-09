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
