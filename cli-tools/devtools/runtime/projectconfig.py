from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlparse

import yaml

from .conventions import parse_ui_conventions
from .errors import ValidationError

DEFAULT_PROTECTED_BRANCHES = ("develop", "main", "master", "release/*")
DATA_POLICIES = ("standard", "restricted")
APPROVAL_CHANNELS = ("chat", "terminal")
LIFECYCLE_MODES = ("legacy", "shadow", "runtime")
DOCUMENTATION_SOURCES = ("repository", "wiki")
UNIT_TESTS_POLICIES = ("required", "not_applicable")


@dataclass(frozen=True)
class AgentSettings:
    enabled: bool = True
    data_policy: str = "standard"
    approval_channel: str = "chat"


@dataclass(frozen=True)
class DocumentationSettings:
    source: str
    location: str
    index: str
    required: bool = True


@dataclass(frozen=True)
class UnitTestsSettings:
    policy: str = "required"
    reason: str = ""


@dataclass(frozen=True)
class ProjectSettings:
    agent: AgentSettings = AgentSettings()
    protected_branches: tuple[str, ...] = DEFAULT_PROTECTED_BRANCHES
    lifecycle_mode: str = "runtime"
    retention_days: int = 30
    documentation: DocumentationSettings | None = None
    ui_conventions_gate: bool = False
    unit_tests: UnitTestsSettings = UnitTestsSettings()
    config_hash: str | None = None

def config_path(project_dir: Path) -> Path:
    return Path(project_dir) / ".devkit" / "project.yaml"


def _parse_unit_tests(data: dict[str, Any], problems: list[str]) -> UnitTestsSettings:
    testing = data.get("testing")
    if testing is None:
        return UnitTestsSettings()
    if not isinstance(testing, dict):
        problems.append("testing: debe ser un mapa")
        return UnitTestsSettings()
    raw = testing.get("unit_tests")
    if raw is None:
        return UnitTestsSettings()
    if not isinstance(raw, dict):
        problems.append("testing.unit_tests: debe ser un mapa")
        return UnitTestsSettings()
    policy = raw.get("policy", "required")
    reason = raw.get("reason", "")
    if policy not in UNIT_TESTS_POLICIES:
        problems.append(f"testing.unit_tests.policy: debe ser uno de {list(UNIT_TESTS_POLICIES)}")
        return UnitTestsSettings()
    if not isinstance(reason, str):
        problems.append("testing.unit_tests.reason: debe ser una cadena")
        return UnitTestsSettings()
    if policy == "not_applicable" and not reason.strip():
        problems.append("testing.unit_tests.reason: obligatorio y no vacío con policy: not_applicable")
        return UnitTestsSettings()
    return UnitTestsSettings(policy, " ".join(reason.split()))


def load_settings(project_dir: Path) -> ProjectSettings:
    """Lee solo lo que el runtime necesita de `.devkit/project.yaml` (validación completa: WP-03.1)."""
    path = config_path(project_dir)
    if not path.exists():
        return ProjectSettings()
    raw_text = path.read_text(encoding="utf-8")
    try:
        data: Any = yaml.safe_load(raw_text) or {}
    except yaml.YAMLError as exc:
        raise ValidationError([f"{path} no es YAML válido: {exc}"]) from exc
    if not isinstance(data, dict):
        raise ValidationError([f"{path}: debe ser un mapa"])

    problems: list[str] = []
    agent_raw = data.get("agent", {})
    enabled, policy, channel = True, "standard", "chat"
    if not isinstance(agent_raw, dict):
        problems.append("agent: debe ser un mapa")
    else:
        enabled = agent_raw.get("enabled", True)
        policy = agent_raw.get("data_policy", "standard")
        channel = agent_raw.get("approval_channel", "chat")
        if channel not in APPROVAL_CHANNELS:
            problems.append(f"agent.approval_channel: debe ser uno de {list(APPROVAL_CHANNELS)}")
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

    documentation: DocumentationSettings | None = None
    documentation_raw = data.get("documentation")
    if documentation_raw is not None:
        if not isinstance(documentation_raw, dict):
            problems.append("documentation: debe ser un mapa")
        else:
            source = documentation_raw.get("source")
            location = documentation_raw.get("location")
            default_index = "README.md" if source == "repository" else "Home"
            index = documentation_raw.get("index", default_index)
            required = documentation_raw.get("required", True)
            wiki_url_valid = False
            if source not in DOCUMENTATION_SOURCES:
                problems.append(f"documentation.source: debe ser uno de {list(DOCUMENTATION_SOURCES)}")
            if not isinstance(location, str) or not location.strip():
                problems.append("documentation.location: ruta de repositorio o URL de wiki no vacía")
            elif source == "repository" and PurePosixPath(location).is_absolute():
                problems.append("documentation.location: la ruta del repositorio debe ser relativa al workspace")
            elif source == "wiki":
                parsed = urlparse(location)
                wiki_url_valid = (
                    parsed.scheme in ("http", "https")
                    and bool(parsed.netloc)
                    and parsed.username is None
                    and parsed.password is None
                )
                if not wiki_url_valid:
                    problems.append(
                        "documentation.location: wiki debe usar URL HTTP(S) absoluta sin credenciales embebidas"
                    )
            if not isinstance(index, str) or not index.strip():
                problems.append("documentation.index: debe ser una ruta o página no vacía")
            if not isinstance(required, bool):
                problems.append("documentation.required: debe ser true o false")
            valid_location = (
                isinstance(location, str) and bool(location.strip())
                and (source != "repository" or not PurePosixPath(location).is_absolute())
                and (source != "wiki" or wiki_url_valid)
            )
            if (source in DOCUMENTATION_SOURCES and valid_location
                    and isinstance(index, str) and bool(index.strip()) and isinstance(required, bool)):
                documentation = DocumentationSettings(source, location.strip(), index.strip(), required)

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
    unit_tests = _parse_unit_tests(data, problems)
    if problems:
        raise ValidationError(problems)
    ui_gate = parse_ui_conventions(data) is not None
    config_hash = "sha256:" + hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    return ProjectSettings(AgentSettings(enabled, policy, channel), branches, mode, days, documentation, ui_gate,
                           unit_tests, config_hash)
