from __future__ import annotations

from datetime import datetime
from typing import Any

from . import machine, unitpolicy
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
    problems.extend(unitpolicy.not_applicable_problems(state, result.evidence))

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
    allowed = machine.allowed_next(state.current_state, "passed")
    target = result.next_state or (allowed[0] if len(allowed) == 1 else None)
    if state.current_state == "INIT.READY" and target == "DEV.PREPARE" and state.execution_mode not in {"manual", "auto"}:
        problems.append("selecciona el modo de DEV (`manual` o `auto`) antes de autorizar la transición")
    if state.current_state == "DEV.PREPARE" and state.execution_mode not in {"manual", "auto"}:
        problems.append("falta seleccionar el modo de implementación para DEV")
    if state.current_state == "INIT.WORK_ITEM":
        transition = state.backlog_transition or {}
        expected_id = state.work_item_id.removeprefix("US-").lstrip("#")
        provider_verified = (
            transition.get("provider") == "gitlab"
            and transition.get("work_item_id") == expected_id
            and transition.get("state") == "IN-PROGRESS"
            and transition.get("verified") is True
        )
        user_confirmed = (
            transition.get("provider") == "gitlab"
            and transition.get("work_item_id") == expected_id
            and transition.get("state") == "IN-PROGRESS"
            and transition.get("verification") == "user_confirmed"
            and transition.get("confirmed") is True
        )
        local_verified = (
            transition.get("provider") == "local"
            and transition.get("work_item_id") == expected_id
            and transition.get("state") == "IN-PROGRESS"
            and transition.get("verification") == "local_file"
            and transition.get("verified") is True
            and bool(transition.get("source_file"))
            and bool(transition.get("validated_by"))
            and bool(transition.get("content_hash"))
        )
        if not (provider_verified or user_confirmed or local_verified):
            problems.append(
                "falta confirmación válida de que esta US está en IN-PROGRESS; "
                "verifica el estado en el proveedor configurado o registra la evidencia del backlog local"
            )
    if state.current_state == "INT.MERGE":
        merge = state.merge_result or {}
        if (
            merge.get("verified") is not True
            or merge.get("user_approved") is not True
            or merge.get("state") != "merged"
            or merge.get("source_branch") != state.branch
        ):
            problems.append(
                "falta evidencia remota de que la MR/PR de esta rama quedó fusionada tras aprobación del usuario"
            )
        transition = state.backlog_transition or {}
        if (transition.get("provider") == "gitlab" and transition.get("verified") is True
                and (state.backlog_testing or {}).get("verified") is not True):
            problems.append(
                "la MR/PR está fusionada pero la US sigue en IN-PROGRESS en GitLab: "
                "ejecuta `devtools backlog testing <US> --run-id <run>` para moverla a TESTING"
            )
    by_gate = {e.gate_id: e for e in result.evidence}
    for gate_id in machine.required_gates(state.current_state, state.requirements):
        evidence = by_gate.get(gate_id)
        if evidence is None:
            problems.append(f"falta la evidencia del gate '{gate_id}'")
        elif gate_id == unitpolicy.GATE_ID and state.repositories is None:
            problems.extend(unitpolicy.status_problems(state, evidence))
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
    actions = list(machine.approvals_required(state.current_state, state.approval_requirements))
    skipping_qa = machine.is_qa_skip(state.current_state, result.next_state)
    if skipping_qa and (state.qa_policy or {}).get("required"):
        actions.append(machine.QA_WAIVER_ACTION)
    for action in actions:
        wanted = supplied.get(action)
        expected = machine.area_transition_hash(
            state.run_id, state.current_state, result.next_state,
            state.execution_mode if state.current_state == "INIT.READY" else None,
        )
        if action == "area_transition" and wanted is not None and wanted != expected:
            problems.append("la aprobación area_transition no corresponde a este run y salto de área")
        elif action == machine.QA_WAIVER_ACTION and wanted is not None and wanted != expected:
            problems.append("la aprobación qa_waiver no corresponde a este run y salto DEV -> INT")
        elif wanted is None:
            problems.append(f"falta approval_params para la acción '{action}'")
        elif find_approval(state, action, wanted, now) is None:
            problems.append(
                f"falta una aprobación concedida y vigente para '{action}' con esos parámetros "
                "(solicítala con `run request-approval`)"
            )
    return problems


def _check_next_state(state: RunState, result: StepResult, outcome: str, required: bool) -> list[str]:
    allowed = machine.allowed_next(
        state.current_state, outcome, multirepo=state.repositories is not None and result.next_state is not None,
    )
    if result.next_state is None:
        if required and len(allowed) != 1 and state.current_state not in machine.DEFAULT_NEXT:
            return [f"next_state obligatorio: opciones {list(allowed)}"]
        return []
    if result.next_state not in allowed:
        return [f"transición no permitida {state.current_state} -> {result.next_state} (permitidas: {list(allowed)})"]
    return []
