"""Observabilidad local del runtime (plan 08 §2): esquema de eventos, métricas y trazas desde `events.jsonl`."""
from __future__ import annotations

import itertools
from collections import Counter
from datetime import datetime
from typing import Any

EVENT_TYPES = ("transition", "tool_call", "model_call", "gate", "policy", "approval", "external_action",
               "handoff", "error")
# Eventos emitidos por el servicio -> tipo del esquema común.
CATEGORY = {
    "run_started": "transition", "run_adopted": "transition", "run_paused": "transition",
    "run_resumed": "transition", "run_aborted": "transition", "checkpoint_accepted": "transition",
    "branch_rebound": "transition", "backlog_transition_verified": "transition",
    "backlog_transition_user_confirmed": "transition", "merge_verified": "transition",
    "checkpoint_rejected": "error", "resume_rejected": "error", "unit_tests_policy_applied": "policy",
    "approval_requested": "approval", "approval_granted": "approval", "approval_denied": "approval",
    "approval_expired": "approval", "action_recorded": "external_action",
    "qa_policy_set": "policy",
    "dev_execution_mode_selected": "policy", "dev_execution_mode_changed": "policy",
    "dev_manual_to_agent_handoff": "handoff",
    "manual_attestation_recorded": "gate",
}
# Tipos que los agentes/CLI pueden registrar a mano con `run event`.
RECORDABLE = ("tool_call", "model_call", "gate", "policy", "handoff", "error")


def normalize(event: dict[str, Any]) -> dict[str, Any]:
    """Añade `area`, `step`, `category` y `correlation_id` sin alterar el evento original."""
    kind = str(event.get("type", ""))
    area, _, step = str(event.get("state", "")).partition(".")
    category = CATEGORY.get(kind, kind if kind in EVENT_TYPES else "error")
    return {**event, "area": area or None, "step": step or None, "category": category,
            "correlation_id": event.get("correlation_id") or event.get("run_id")}


def validate_events(events: list[dict[str, Any]]) -> list[str]:
    """Problemas de esquema: campos obligatorios, tipos desconocidos y marcas temporales no monótonas."""
    problems: list[str] = []
    last: datetime | None = None
    for index, event in enumerate(events, 1):
        for field in ("ts", "run_id", "type", "payload"):
            if field not in event:
                problems.append(f"evento {index}: falta {field}")
        if event.get("type") not in CATEGORY and event.get("type") not in EVENT_TYPES:
            problems.append(f"evento {index}: tipo desconocido {event.get('type')!r}")
        try:
            ts = datetime.fromisoformat(str(event.get("ts")))
        except ValueError:
            problems.append(f"evento {index}: ts inválido")
            continue
        if last and ts < last:
            problems.append(f"evento {index}: ts retrocede")
        last = ts
    return problems


def _seconds(start: str, end: str) -> float:
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def compute_metrics(events: list[dict[str, Any]], run_status: str | None = None) -> dict[str, Any]:
    """Métricas reproducibles: misma entrada, mismo resultado (plan 08 §2.3)."""
    events = [normalize(e) for e in events]
    by_type = Counter(e["type"] for e in events)
    per_area: dict[str, float] = {}
    paused_at: str | None = None
    blocked = 0.0
    for prev, cur in itertools.pairwise(events):
        if prev["area"]:
            per_area[prev["area"]] = per_area.get(prev["area"], 0.0) + _seconds(prev["ts"], cur["ts"])
    for event in events:
        if event["type"] == "run_paused":
            paused_at = event["ts"]
        elif event["type"] in ("run_resumed", "run_aborted") and paused_at:
            blocked += _seconds(paused_at, event["ts"])
            paused_at = None
    if paused_at and events:
        blocked += _seconds(paused_at, events[-1]["ts"])
    approvals = Counter(e["type"] for e in events if e["category"] == "approval")
    rejected = [e for e in events if e["type"] == "checkpoint_rejected"]
    policy = [e for e in events if e["category"] == "policy"]
    denied = [e for e in policy if e["payload"].get("decision") == "deny"]
    models = [e for e in events if e["type"] == "model_call"]
    total_seconds = _seconds(events[0]["ts"], events[-1]["ts"]) if events else 0.0
    return {
        "run_id": events[0]["run_id"] if events else None,
        "run_status": run_status,
        "events": len(events),
        "by_type": dict(sorted(by_type.items())),
        "total_seconds": total_seconds,
        "seconds_by_area": {k: round(v, 3) for k, v in sorted(per_area.items())},
        "blocked_seconds": blocked,
        "checkpoints_accepted": by_type.get("checkpoint_accepted", 0),
        "checkpoints_rejected": len(rejected),
        "resumes": by_type.get("run_resumed", 0),
        "approvals": dict(sorted(approvals.items())),
        "unattended": approvals.get("approval_requested", 0) == 0 and run_status == "completed",
        "policy_decisions": len(policy),
        "policy_denied": len(denied),
        "tokens": {
            "input": sum(int(e["payload"].get("input_tokens", 0)) for e in models),
            "output": sum(int(e["payload"].get("output_tokens", 0)) for e in models),
            "calls": len(models),
            "latency_ms": sum(int(e["payload"].get("latency_ms", 0)) for e in models),
        },
    }


def build_trace(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Jerarquía run → área → step → eventos (plan 08 §2.2). Formato propio; el estándar de trazas queda por decidir."""
    events = [normalize(e) for e in events]
    root: dict[str, Any] = {"run_id": events[0]["run_id"] if events else None, "areas": []}
    areas: dict[str, dict[str, Any]] = {}
    for event in events:
        area = areas.setdefault(event["area"] or "-", {"area": event["area"] or "-", "steps": {}})
        step = area["steps"].setdefault(event["step"] or "-", {"step": event["step"] or "-", "events": []})
        step["events"].append({"ts": event["ts"], "type": event["type"], "category": event["category"],
                               "payload": event["payload"]})
    for area in areas.values():
        area["steps"] = list(area["steps"].values())
        root["areas"].append(area)
    return root
