from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from .errors import ValidationError

SCHEMA_VERSION = 1
MULTI_REPOSITORY_SCHEMA_VERSION = 2

RUN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,80}$")
HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")

RUN_ACTIVE = "active"
RUN_PAUSED = "paused"
RUN_BLOCKED = "blocked"
RUN_COMPLETED = "completed"
RUN_ABORTED = "aborted"
RUN_STATUSES = frozenset({RUN_ACTIVE, RUN_PAUSED, RUN_BLOCKED, RUN_COMPLETED, RUN_ABORTED})
TERMINAL_RUN_STATUSES = frozenset({RUN_COMPLETED, RUN_ABORTED})

STEP_STATUSES = frozenset({"passed", "failed", "blocked", "paused"})
EVIDENCE_NOT_APPLICABLE = "not_applicable"
EVIDENCE_STATUSES = frozenset({"passed", "failed", EVIDENCE_NOT_APPLICABLE})


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _str_list(data: dict[str, Any], key: str, problems: list[str]) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        problems.append(f"'{key}' debe ser una lista de cadenas")
        return []
    return list(value)


@dataclass(frozen=True)
class Evidence:
    gate_id: str
    status: str
    tool: str
    inputs_hash: str
    started_at: str
    finished_at: str
    summary: str
    tool_version: str | None = None
    exit_code: int | None = None
    artifact_uri: str | None = None

    @classmethod
    def parse(cls, data: Any, where: str, problems: list[str]) -> Evidence | None:
        if not isinstance(data, dict):
            problems.append(f"{where}: debe ser un objeto")
            return None
        before = len(problems)
        for key in ("gate_id", "tool", "summary"):
            if not isinstance(data.get(key), str) or not data[key].strip():
                problems.append(f"{where}.{key}: obligatorio y no vacío")
        if data.get("status") not in EVIDENCE_STATUSES:
            problems.append(f"{where}.status: debe ser uno de {sorted(EVIDENCE_STATUSES)}")
        if not isinstance(data.get("inputs_hash"), str) or not HASH_RE.match(data["inputs_hash"]):
            problems.append(f"{where}.inputs_hash: formato 'sha256:<64 hex>'")
        started = _parse_ts(data.get("started_at"))
        finished = _parse_ts(data.get("finished_at"))
        if started is None:
            problems.append(f"{where}.started_at: fecha ISO 8601 obligatoria")
        if finished is None:
            problems.append(f"{where}.finished_at: fecha ISO 8601 obligatoria")
        if started and finished and (started.tzinfo is None) == (finished.tzinfo is None) and finished < started:
            problems.append(f"{where}.finished_at: anterior a started_at")
        exit_code = data.get("exit_code")
        if exit_code is not None and (isinstance(exit_code, bool) or not isinstance(exit_code, int)):
            problems.append(f"{where}.exit_code: debe ser entero")
        if len(problems) > before:
            return None
        return cls(
            gate_id=data["gate_id"],
            status=data["status"],
            tool=data["tool"],
            inputs_hash=data["inputs_hash"],
            started_at=data["started_at"],
            finished_at=data["finished_at"],
            summary=data["summary"],
            tool_version=data.get("tool_version"),
            exit_code=exit_code,
            artifact_uri=data.get("artifact_uri"),
        )


@dataclass(frozen=True)
class StepResult:
    run_id: str
    state: str
    status: str
    summary: str
    evidence: tuple[Evidence, ...] = ()
    artifacts: tuple[str, ...] = ()
    decisions: tuple[str, ...] = ()
    pending_items: tuple[str, ...] = ()
    next_state: str | None = None
    resume_hint: str | None = None
    blocker: dict[str, str] | None = None
    approval_params: dict[str, str] | None = None

    @classmethod
    def parse(cls, data: Any) -> StepResult:
        problems: list[str] = []
        if not isinstance(data, dict):
            raise ValidationError(["el resultado debe ser un objeto JSON"])
        for key in ("run_id", "state", "summary"):
            if not isinstance(data.get(key), str) or not data[key].strip():
                problems.append(f"'{key}' obligatorio y no vacío")
        if data.get("status") not in STEP_STATUSES:
            problems.append(f"'status' debe ser uno de {sorted(STEP_STATUSES)}")
        raw_evidence = data.get("evidence", [])
        evidence: list[Evidence] = []
        if not isinstance(raw_evidence, list):
            problems.append("'evidence' debe ser una lista")
        else:
            for i, item in enumerate(raw_evidence):
                parsed = Evidence.parse(item, f"evidence[{i}]", problems)
                if parsed:
                    evidence.append(parsed)
        artifacts = _str_list(data, "artifacts", problems)
        decisions = _str_list(data, "decisions", problems)
        pending = _str_list(data, "pending_items", problems)
        blocker = data.get("blocker")
        if data.get("status") == "blocked":
            if not (
                isinstance(blocker, dict)
                and isinstance(blocker.get("code"), str)
                and isinstance(blocker.get("description"), str)
                and blocker["code"].strip()
                and blocker["description"].strip()
            ):
                problems.append("'blocker' con 'code' y 'description' es obligatorio si status=blocked")
        elif blocker is not None:
            problems.append("'blocker' solo se admite con status=blocked")
        for key in ("next_state", "resume_hint"):
            if data.get(key) is not None and not isinstance(data[key], str):
                problems.append(f"'{key}' debe ser una cadena")
        approval_params = data.get("approval_params")
        if approval_params is not None:
            if not isinstance(approval_params, dict) or not all(
                isinstance(k, str) and isinstance(v, str) and HASH_RE.match(v)
                for k, v in approval_params.items()
            ):
                problems.append("'approval_params' debe mapear acción -> 'sha256:<64 hex>'")
        if problems:
            raise ValidationError(problems)
        return cls(
            run_id=data["run_id"],
            state=data["state"],
            status=data["status"],
            summary=data["summary"],
            evidence=tuple(evidence),
            artifacts=tuple(artifacts),
            decisions=tuple(decisions),
            pending_items=tuple(pending),
            next_state=data.get("next_state"),
            resume_hint=data.get("resume_hint"),
            blocker=dict(blocker) if isinstance(blocker, dict) else None,
            approval_params=dict(approval_params) if isinstance(approval_params, dict) else None,
        )


@dataclass
class RunState:
    run_id: str
    work_item_id: str
    branch: str
    status: str
    current_state: str
    created_at: str
    updated_at: str
    schema_version: int = SCHEMA_VERSION
    version: int = 0
    attempt: int = 0
    max_attempts: int = 3
    max_repair_cycles: int = 4
    loops: dict[str, int] = field(default_factory=dict)
    completed_steps: list[dict[str, Any]] = field(default_factory=list)
    checkpoints: list[dict[str, Any]] = field(default_factory=list)
    gates: dict[str, dict[str, Any]] = field(default_factory=dict)
    pending_items: list[str] = field(default_factory=list)
    blockers: list[dict[str, str]] = field(default_factory=list)
    approvals: list[dict[str, Any]] = field(default_factory=list)
    approval_requirements: dict[str, list[str]] = field(default_factory=dict)
    requirements: dict[str, list[str]] = field(default_factory=dict)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    recovery: dict[str, Any] = field(default_factory=dict)
    head_sha: str | None = None
    adoption: dict[str, Any] | None = None
    stale_gates: list[str] = field(default_factory=list)
    backlog_transition: dict[str, Any] | None = None
    merge_result: dict[str, Any] | None = None
    backlog_testing: dict[str, Any] | None = None
    qa_policy: dict[str, Any] | None = None
    unit_tests_policy: dict[str, Any] | None = None
    execution_mode: str | None = None
    repositories: dict[str, dict[str, Any]] | None = None
    multirepo_plan_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.schema_version == SCHEMA_VERSION:
            data.pop("repositories")
            data.pop("multirepo_plan_hash")
        return data

    @classmethod
    def from_dict(cls, data: Any) -> RunState:
        if not isinstance(data, dict):
            raise ValidationError(["el estado debe ser un objeto JSON"])
        version = data.get("schema_version")
        if version not in (SCHEMA_VERSION, MULTI_REPOSITORY_SCHEMA_VERSION):
            raise ValidationError(
                [f"schema_version {version!r} no soportada; requiere migración explícita"]
            )
        problems: list[str] = []
        run_id = data.get("run_id")
        if not isinstance(run_id, str) or not RUN_ID_RE.match(run_id):
            problems.append("run_id inválido")
        if data.get("status") not in RUN_STATUSES:
            problems.append(f"status inválido: {data.get('status')!r}")
        for key in ("work_item_id", "branch", "current_state", "created_at", "updated_at"):
            if not isinstance(data.get(key), str):
                problems.append(f"'{key}' obligatorio")
        repositories = data.get("repositories")
        if version == SCHEMA_VERSION and repositories is not None:
            problems.append("un run de esquema 1 no puede incorporar repositorios sin migración")
        if version == MULTI_REPOSITORY_SCHEMA_VERSION:
            if data.get("multirepo_plan_hash") is not None and not HASH_RE.fullmatch(
                str(data["multirepo_plan_hash"])
            ):
                problems.append("'multirepo_plan_hash' no tiene formato sha256")
            if not isinstance(repositories, dict) or not repositories:
                problems.append("'repositories' debe ser un mapa no vacío")
            else:
                for repo_id, repo in repositories.items():
                    if not isinstance(repo_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,40}", repo_id):
                        problems.append(f"identificador de repositorio inválido: {repo_id!r}")
                        continue
                    if not isinstance(repo, dict):
                        problems.append(f"repositories.{repo_id}: debe ser un objeto")
                        continue
                    for key in ("root", "git_common_dir", "base_branch", "base_sha"):
                        if not isinstance(repo.get(key), str) or not repo[key]:
                            problems.append(f"repositories.{repo_id}.{key}: obligatorio")
                    if repo.get("status") not in ("pending", "creating", "ready"):
                        problems.append(f"repositories.{repo_id}.status: inválido")
                    if (not isinstance(repo.get("protected_branches"), list)
                            or not all(isinstance(item, str) and item for item in repo["protected_branches"])):
                        problems.append(f"repositories.{repo_id}.protected_branches: lista de patrones obligatoria")
                    if repo.get("status") in ("creating", "ready"):
                        for key in ("branch", "checkout"):
                            if not isinstance(repo.get(key), str) or not repo[key]:
                                problems.append(f"repositories.{repo_id}.{key}: obligatorio")
        if problems:
            raise ValidationError(problems)
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})
