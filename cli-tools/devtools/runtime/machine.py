from __future__ import annotations

import hashlib

AREA_ORDER = ("INIT", "DEV", "INT", "QA")

AREA_STEPS: dict[str, tuple[str, ...]] = {
    "INIT": (
        "DISCOVER", "STACK_DETECT", "CONFIG", "CAPABILITIES",
        "WORK_ITEM", "BASELINE", "CONTEXT", "PLAN", "READY",
    ),
    "DEV": ("PREPARE", "IMPLEMENT", "GATES", "READY"),
    "INT": ("COMMIT", "PUSH", "MR", "CI_MONITOR", "CI_REPAIR", "MERGE", "READY"),
    "QA": ("PLAN", "GENERATE", "EXECUTE", "REGRESSION", "READY"),
}

COMPLETED = "COMPLETED"
FIRST_STATE = "INIT.DISCOVER"

ALL_STATES = frozenset(
    f"{area}.{step}" for area, steps in AREA_STEPS.items() for step in steps
) | {COMPLETED}

# Transiciones que no siguen el orden lineal de la tabla anterior.
_OVERRIDES: dict[str, dict[str, tuple[str, ...]]] = {
    "INT.CI_MONITOR": {"passed": ("INT.MERGE",), "failed": ("INT.CI_REPAIR",)},
    "INT.CI_REPAIR": {"passed": ("INT.CI_MONITOR",)},
}

# Evidencias (gate_id) que debe aportar un step para darse por superado.
DEFAULT_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "INIT.DISCOVER": ("project_inventory",),
    "INIT.STACK_DETECT": ("stack_detection",),
    "INIT.CONFIG": ("config_valid",),
    "INIT.CAPABILITIES": ("capability_manifest",),
    "INIT.WORK_ITEM": ("work_item_resolved", "backlog_in_progress"),
    "INIT.BASELINE": ("baseline_report",),
    "INIT.CONTEXT": ("project_context", "documentation_context"),
    "INIT.PLAN": ("plan_traceability",),
    "DEV.PREPARE": ("plan_current",),
    "DEV.IMPLEMENT": ("scope", "no_quality_relaxation"),
    "DEV.GATES": (
        "build", "static_analysis", "unit_tests", "secrets_scan",
        "clean_code", "architecture",
    ),
    "INT.COMMIT": ("commit_recorded",),
    "INT.PUSH": ("push_recorded",),
    "INT.MR": ("mr_recorded",),
    "INT.CI_MONITOR": ("ci_green",),
    "INT.CI_REPAIR": ("repair_verified",),
    "INT.MERGE": ("merge_verified",),
    "QA.PLAN": ("qa_plan",),
    "QA.GENERATE": ("qa_cases",),
    "QA.EXECUTE": ("qa_execution",),
    "QA.REGRESSION": ("regression_proposal",),
}


def is_state(state: str) -> bool:
    return state in ALL_STATES


def area_of(state: str) -> str | None:
    return state.split(".", 1)[0] if "." in state else None


def step_of(state: str) -> str:
    return state.split(".", 1)[1] if "." in state else state


def _linear_next(state: str) -> str | None:
    area = area_of(state)
    if area is None:
        return None
    steps = AREA_STEPS[area]
    index = steps.index(step_of(state))
    if index + 1 < len(steps):
        return f"{area}.{steps[index + 1]}"
    area_index = AREA_ORDER.index(area)
    if area_index + 1 < len(AREA_ORDER):
        return f"{AREA_ORDER[area_index + 1]}.{AREA_STEPS[AREA_ORDER[area_index + 1]][0]}"
    return COMPLETED


def allowed_next(state: str, outcome: str) -> tuple[str, ...]:
    """Estados a los que se puede pasar desde `state` según el resultado del step."""
    if state not in ALL_STATES or state == COMPLETED:
        return ()
    override = _OVERRIDES.get(state, {})
    if outcome in override:
        return override[outcome]
    if outcome != "passed":
        return ()
    following = _linear_next(state)
    return (following,) if following else ()


def default_requirements() -> dict[str, list[str]]:
    return {state: list(gates) for state, gates in DEFAULT_REQUIREMENTS.items()}


def required_gates(state: str, configured: dict[str, list[str]]) -> tuple[str, ...]:
    """Combina los gates contractuales con requisitos persistidos en el run."""
    return tuple(dict.fromkeys((*DEFAULT_REQUIREMENTS.get(state, ()), *configured.get(state, ()))))


# Acciones que requieren una aprobación humana vigente y ligada a parámetros exactos (R3).
APPROVAL_REQUIRED: dict[str, tuple[str, ...]] = {
    "INIT.PLAN": ("plan_approval",),
    "INIT.READY": ("area_transition",),
    "DEV.READY": ("area_transition",),
    "INT.READY": ("area_transition",),
}


def area_transition_hash(run_id: str, state: str) -> str:
    """Hash que liga la aprobación al run y al salto de área exacto (p. ej. INIT.READY -> DEV)."""
    area = area_of(state)
    following = _linear_next(state)
    target = area_of(following) if following else None
    digest = hashlib.sha256(f"{run_id}:{area}->{target}".encode()).hexdigest()
    return f"sha256:{digest}"


def approvals_required(state: str, configured: dict[str, list[str]]) -> tuple[str, ...]:
    """Combina las aprobaciones contractuales con las persistidas (los runs antiguos no tienen las nuevas)."""
    return tuple(dict.fromkeys((*APPROVAL_REQUIRED.get(state, ()), *configured.get(state, ()))))


def default_approval_requirements() -> dict[str, list[str]]:
    return {state: list(actions) for state, actions in APPROVAL_REQUIRED.items()}


# Evidencias extra que exige el primer step de un área cuando se entra por adopción.
# Detección de stack y capacidades se repiten siempre: sin ellas no se sabe qué cargar (04 §3.1).
_ADOPTION_BASE = ("stack_detection", "capability_manifest")
ADOPTION_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "DEV": (*_ADOPTION_BASE, "work_item_resolved", "plan_current"),
    "INT": (
        *_ADOPTION_BASE, "build", "static_analysis", "unit_tests", "secrets_scan",
        "clean_code", "architecture",
    ),
    "QA": (
        *_ADOPTION_BASE, "mr_recorded", "ci_green", "clean_code", "architecture",
    ),
}

AREA_ALIASES = {
    "initialization": "INIT", "init": "INIT",
    "development": "DEV", "dev": "DEV",
    "integration": "INT", "int": "INT",
    "qa": "QA",
}


def first_state_of(area: str) -> str:
    return f"{area}.{AREA_STEPS[area][0]}"


def states_before(target: str) -> list[str]:
    """Steps que se dan por hechos al entrar directamente en `target` (cadena de pasos superados)."""
    chain: list[str] = []
    current = FIRST_STATE
    while current != target:
        chain.append(current)
        options = allowed_next(current, "passed")
        if not options:
            raise ValueError(f"estado inalcanzable: {target}")
        current = options[0]
    return chain
