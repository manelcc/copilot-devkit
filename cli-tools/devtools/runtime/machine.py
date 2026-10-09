from __future__ import annotations

AREA_ORDER = ("INIT", "DEV", "INT", "QA")

AREA_STEPS: dict[str, tuple[str, ...]] = {
    "INIT": (
        "DISCOVER", "STACK_DETECT", "CONFIG", "CAPABILITIES",
        "WORK_ITEM", "BASELINE", "CONTEXT", "PLAN", "READY",
    ),
    "DEV": ("PREPARE", "IMPLEMENT", "GATES", "READY"),
    "INT": ("COMMIT", "PUSH", "MR", "CI_MONITOR", "CI_REPAIR", "READY"),
    "QA": ("PLAN", "GENERATE", "EXECUTE", "REGRESSION", "READY"),
}

COMPLETED = "COMPLETED"
FIRST_STATE = "INIT.DISCOVER"

ALL_STATES = frozenset(
    f"{area}.{step}" for area, steps in AREA_STEPS.items() for step in steps
) | {COMPLETED}

# Transiciones que no siguen el orden lineal de la tabla anterior.
_OVERRIDES: dict[str, dict[str, tuple[str, ...]]] = {
    "INT.CI_MONITOR": {"passed": ("INT.READY",), "failed": ("INT.CI_REPAIR",)},
    "INT.CI_REPAIR": {"passed": ("INT.CI_MONITOR",)},
}

# Evidencias (gate_id) que debe aportar un step para darse por superado.
DEFAULT_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "INIT.DISCOVER": ("project_inventory",),
    "INIT.STACK_DETECT": ("stack_detection",),
    "INIT.CONFIG": ("config_valid",),
    "INIT.CAPABILITIES": ("capability_manifest",),
    "INIT.WORK_ITEM": ("work_item_resolved",),
    "INIT.BASELINE": ("baseline_report",),
    "INIT.CONTEXT": ("project_context",),
    "INIT.PLAN": ("plan_traceability",),
    "DEV.PREPARE": ("plan_current",),
    "DEV.IMPLEMENT": ("scope",),
    "DEV.GATES": ("build", "static_analysis", "unit_tests", "secrets_scan"),
    "INT.COMMIT": ("commit_recorded",),
    "INT.PUSH": ("push_recorded",),
    "INT.MR": ("mr_recorded",),
    "INT.CI_MONITOR": ("ci_green",),
    "INT.CI_REPAIR": ("repair_verified",),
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
