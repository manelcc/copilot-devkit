from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .errors import ValidationError

DEFAULT_PROTECTED_BRANCHES = ("develop", "main", "master", "release/*")
DATA_POLICIES = ("standard", "restricted")
LIFECYCLE_MODES = ("legacy", "shadow", "runtime")


@dataclass(frozen=True)
class AgentSettings:
    enabled: bool = True
    data_policy: str = "standard"


@dataclass(frozen=True)
class ProjectSettings:
    agent: AgentSettings = AgentSettings()
    protected_branches: tuple[str, ...] = DEFAULT_PROTECTED_BRANCHES
    lifecycle_mode: str = "runtime"
    retention_days: int = 30


def config_path(project_dir: Path) -> Path:
    return Path(project_dir) / ".devkit" / "project.yaml"


def load_settings(project_dir: Path) -> ProjectSettings:
    """Lee solo lo que el runtime necesita de `.devkit/project.yaml` (validación completa: WP-03.1)."""
    path = config_path(project_dir)
    if not path.exists():
        return ProjectSettings()
    try:
        data: Any = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ValidationError([f"{path} no es YAML válido: {exc}"]) from exc
    if not isinstance(data, dict):
        raise ValidationError([f"{path}: debe ser un mapa"])

    problems: list[str] = []
    agent_raw = data.get("agent", {})
    enabled, policy = True, "standard"
    if not isinstance(agent_raw, dict):
        problems.append("agent: debe ser un mapa")
    else:
        enabled = agent_raw.get("enabled", True)
        policy = agent_raw.get("data_policy", "standard")
        if not isinstance(enabled, bool):
            problems.append("agent.enabled: debe ser true o false")
        if policy not in DATA_POLICIES:
            problems.append(f"agent.data_policy: debe ser uno de {list(DATA_POLICIES)}")

    branches = DEFAULT_PROTECTED_BRANCHES
    repo_raw = data.get("repository", {})
    if isinstance(repo_raw, dict) and "protected_branches" in repo_raw:
        extra = repo_raw["protected_branches"]
        if not isinstance(extra, list) or not all(isinstance(b, str) for b in extra):
            problems.append("repository.protected_branches: debe ser una lista de cadenas")
        else:
            branches = tuple(dict.fromkeys((*DEFAULT_PROTECTED_BRANCHES, *extra)))
    mode = "runtime"
    lifecycle_raw = data.get("lifecycle", {})
    if not isinstance(lifecycle_raw, dict):
        problems.append("lifecycle: debe ser un mapa")
    else:
        mode = lifecycle_raw.get("mode", "runtime")
        if mode not in LIFECYCLE_MODES:
            problems.append(f"lifecycle.mode: debe ser uno de {list(LIFECYCLE_MODES)}")
    days = 30
    retention_raw = data.get("retention", {})
    if not isinstance(retention_raw, dict):
        problems.append("retention: debe ser un mapa")
    else:
        days = retention_raw.get("days", 30)
        if isinstance(days, bool) or not isinstance(days, int) or days < 1:
            problems.append("retention.days: debe ser un entero >= 1")
    if problems:
        raise ValidationError(problems)
    return ProjectSettings(AgentSettings(enabled, policy), branches, mode, days)
