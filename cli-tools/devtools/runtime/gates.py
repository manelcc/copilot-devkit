from __future__ import annotations

from . import machine
from .models import RUN_ACTIVE, RunState, StepResult


def evaluate(state: RunState, result: StepResult) -> list[str]:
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

    pending = [a for a in state.approvals if a.get("status") == "pending"]
    if result.status == "passed" and pending:
        problems.append(f"hay {len(pending)} aprobación(es) pendiente(s)")

    if result.status == "passed":
        problems.extend(_check_passed(state, result))
    elif result.status == "failed":
        problems.extend(_check_next_state(state, result, "failed", required=False))
    elif result.next_state:
        problems.append(f"con status={result.status} no se admite next_state")
    return problems


def _check_passed(state: RunState, result: StepResult) -> list[str]:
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
    problems.extend(_check_next_state(state, result, "passed", required=True))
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
