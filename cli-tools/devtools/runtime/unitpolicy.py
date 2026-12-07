"""Política de aplicabilidad del gate `unit_tests`, congelada por run.

`required` (por defecto) exige ejecución real, resultado válido e informe nativo. `not_applicable` solo viene de
`testing.unit_tests` en `.devkit/project.yaml` (revisado y versionado) y se registra como `not_applicable`, nunca
como `passed`. El run guarda una instantánea: cambiar la configuración después no altera un run iniciado.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .models import EVIDENCE_NOT_APPLICABLE, Evidence, RunState
from .projectconfig import UnitTestsSettings

GATE_ID = "unit_tests"
REQUIRED = "required"
NOT_APPLICABLE = "not_applicable"
SNAPSHOT_VERSION = 1
SOURCE_DEFAULT = "default"
SOURCE_PROJECT = "project.yaml"
SOURCE_MIGRATION = "migration"


def policy_hash(policy: str, reason: str) -> str:
    payload = json.dumps({"version": SNAPSHOT_VERSION, "policy": policy, "reason": reason}, sort_keys=True)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_snapshot(settings: UnitTestsSettings, config_hash: str | None, frozen_at: str,
                   source: str | None = None) -> dict[str, Any]:
    reason = settings.reason if settings.policy == NOT_APPLICABLE else ""
    return {
        "version": SNAPSHOT_VERSION,
        "policy": settings.policy,
        "reason": reason,
        "policy_hash": policy_hash(settings.policy, reason),
        "config_hash": config_hash,
        "source": source or (SOURCE_PROJECT if config_hash else SOURCE_DEFAULT),
        "frozen_at": frozen_at,
    }


MIGRATION_ACTION = "unit_tests_policy"


def migration_hash(run_id: str, snapshot: dict[str, Any]) -> str:
    """Parámetros exactos de la aprobación: run, política propuesta y configuración que la declara."""
    payload = json.dumps(
        {"run_id": run_id, "policy_hash": snapshot["policy_hash"], "config_hash": snapshot["config_hash"]},
        sort_keys=True,
    )
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def effective(state: RunState) -> dict[str, Any]:
    """Política efectiva del run; un run sin instantánea (anterior a esta política) es `required`."""
    snapshot = state.unit_tests_policy
    if isinstance(snapshot, dict) and snapshot.get("policy") in (REQUIRED, NOT_APPLICABLE):
        return snapshot
    return {"version": SNAPSHOT_VERSION, "policy": REQUIRED, "reason": "", "policy_hash": policy_hash(REQUIRED, ""),
            "config_hash": None, "source": "legacy", "frozen_at": None}


def is_not_applicable(state: RunState) -> bool:
    return effective(state)["policy"] == NOT_APPLICABLE


def not_applicable_problems(state: RunState, evidence: tuple[Evidence, ...]) -> list[str]:
    """`not_applicable` solo se acepta para unit_tests y ligado a la política congelada del run."""
    problems: list[str] = []
    snapshot = effective(state)
    for item in evidence:
        if item.status != EVIDENCE_NOT_APPLICABLE:
            continue
        if item.gate_id != GATE_ID:
            problems.append(f"el gate '{item.gate_id}' no admite el estado not_applicable")
        elif snapshot["policy"] != NOT_APPLICABLE:
            problems.append(
                "unit_tests not_applicable no está autorizado: la política del run es 'required' "
                "(declara testing.unit_tests en project.yaml antes de iniciar el run o aplica la política con aprobación)"
            )
        elif item.inputs_hash != snapshot["policy_hash"]:
            problems.append("la evidencia unit_tests not_applicable no corresponde a la política congelada del run")
    return problems


def status_problems(state: RunState, evidence: Evidence) -> list[str]:
    """Reglas de estado del gate unit_tests exigido (los fallos los rechaza el motor de gates)."""
    if evidence.status == "passed" and is_not_applicable(state):
        return [("unit_tests: la política del run es not_applicable; registra `devtools gate run <run> unit_tests` "
                "(estado not_applicable), no passed")]
    return []
