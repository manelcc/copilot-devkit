from __future__ import annotations

from datetime import datetime
from typing import Any

from . import machine
from .models import RUN_ACTIVE, RunState, StepResult

APPROVAL_PENDING = "pending"
APPROVAL_GRANTED = "granted"
APPROVAL_DENIED = "denied"
APPROVAL_CONSUMED = "consumed"
APPROVAL_EXPIRED = "expired"


def is_expired(approval: dict[str, Any], now: datetime) -> bool:
    try:
        return now > datetime.fromisoformat(approval["expires_at"])
    except (KeyError, ValueError, TypeError):
        return True


def find_approval(state: RunState, action: str, params_hash: str, now: datetime) -> dict[str, Any] | None:
    """Aprobación concedida, vigente, sin consumir y ligada al step y a los parámetros exactos."""
    for approval in state.approvals:
        if (
            approval.get("action") == action
            and approval.get("status") == APPROVAL_GRANTED
            and approval.get("params_hash") == params_hash
            and approval.get("state") == state.current_state
            and not is_expired(approval, now)
        ):
            return approval
    return None


def evaluate(state: RunState, result: StepResult, now: datetime) -> list[str]:
    """Devuelve los motivos por los que el resultado no puede aceptarse (vacío = aceptado)."""
    problems: list[str] = []

    if result.run_id != state.run_id:
        problems.append(f"el resultado es del run {result.run_id!r}, no de {state.run_id!r}")
    if state.status != RUN_ACTIVE:
        problems.append(f"el run está en estado '{state.status}'; solo se aceptan resultados con run activo")
    if result.state != state.current_state:
        problems.append(
            f"el resultado es del step {result.state!r} pero el run está en {state.current_state!r}"
        )
    if problems:
        return problems

    pending = [a for a in state.approvals if a.get("status") == APPROVAL_PENDING]
    if result.status == "passed" and pending:
        problems.append(f"hay {len(pending)} aprobación(es) pendiente(s)")

    if result.status == "passed":
        problems.extend(_check_passed(state, result, now))
    elif result.status == "failed":
        problems.extend(_check_next_state(state, result, "failed", required=False))
    elif result.next_state:
        problems.append(f"con status={result.status} no se admite next_state")
    return problems


def _check_passed(state: RunState, result: StepResult, now: datetime) -> list[str]:
    problems: list[str] = []
    by_gate = {e.gate_id: e for e in result.evidence}
    for gate_id in state.requirements.get(state.current_state, []):
        evidence = by_gate.get(gate_id)
        if evidence is None:
            problems.append(f"falta la evidencia del gate '{gate_id}'")
        elif evidence.status != "passed":
            problems.append(f"el gate '{gate_id}' no está superado")
    for evidence in result.evidence:
        if evidence.status == "failed":
            problems.append(f"el gate '{evidence.gate_id}' falló; el step no puede darse por superado")
    problems.extend(_check_approvals(state, result, now))
    problems.extend(_check_next_state(state, result, "passed", required=True))
    return problems


def _check_approvals(state: RunState, result: StepResult, now: datetime) -> list[str]:
    problems: list[str] = []
    supplied = result.approval_params or {}
    for action in state.approval_requirements.get(state.current_state, []):
        wanted = supplied.get(action)
        if wanted is None:
            problems.append(f"falta approval_params para la acción '{action}'")
        elif find_approval(state, action, wanted, now) is None:
            problems.append(
                f"falta una aprobación concedida y vigente para '{action}' con esos parámetros "
                "(solicítala con `run request-approval`)"
            )
    return problems


def _check_next_state(state: RunState, result: StepResult, outcome: str, required: bool) -> list[str]:
    allowed = machine.allowed_next(state.current_state, outcome)
    if result.next_state is None:
        if required and len(allowed) != 1:
            return [f"next_state obligatorio: opciones {list(allowed)}"]
        return []
    if result.next_state not in allowed:
        return [f"transición no permitida {state.current_state} -> {result.next_state} (permitidas: {list(allowed)})"]
    return []
