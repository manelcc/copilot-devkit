"""Backlog del proyecto: candidatas y movimiento de la US a "en progreso" (GitLab; GitHub pendiente)."""
from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from devtools.runtime.errors import DevkitRuntimeError, ValidationError
from devtools.runtime.gitlab_api import HttpTransport, _Client
from devtools.runtime.projectconfig import config_path
from devtools.runtime.workitem import WorkItemUnavailable, load_gitlab_config

DEFAULT_LABELS = {"backlog": "BACKLOG", "in_progress": "IN-PROGRESS", "testing": "TESTING"}
DEFAULT_CANDIDATES = 4
MAX_CANDIDATES = 10
DEFAULT_CANDIDATE_ORDER = "in_progress_first"
CANDIDATE_ORDERS = (DEFAULT_CANDIDATE_ORDER, "priority")
ISSUES_PER_PAGE = 100
_PRIORITY_RE = re.compile(r"^priority/p(\d+)$", re.IGNORECASE)
_PRIORITY_PREFIX = "priority/"
_REPO_PREFIX = "repo/"
_GATE_LABEL = "kind/gate"
_RANK_RE = re.compile(r"\*{0,2}Rank:\*{0,2}\s*P(?P<priority>\d+)\.(?P<rank>\d+)", re.IGNORECASE)


@dataclass(frozen=True)
class BacklogConfig:
    provider: str = "gitlab"
    env: str = "default"
    labels: tuple[tuple[str, str], ...] = tuple(DEFAULT_LABELS.items())
    candidates: int = DEFAULT_CANDIDATES
    repositories: tuple[tuple[str, str], ...] = ()
    candidate_order: str = DEFAULT_CANDIDATE_ORDER
    exclude_gates: bool = False

    def label(self, key: str) -> str:
        return dict(self.labels)[key]


def _read(project_dir: Path) -> dict[str, Any]:
    path = config_path(project_dir)
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ValidationError([f"{path.name} no es YAML válido: {exc}"]) from exc
    if not isinstance(data, dict):
        raise ValidationError([f"{path.name}: debe ser un mapa"])
    return data


def load_backlog_config(project_dir: Path) -> BacklogConfig:
    raw = _read(project_dir).get("backlog")
    if raw is None:
        return BacklogConfig()
    if not isinstance(raw, dict):
        raise ValidationError(["backlog: debe ser un mapa"])
    problems: list[str] = []
    provider = raw.get("provider", "gitlab")
    if provider not in ("gitlab", "github"):
        problems.append("backlog.provider: gitlab o github")
    env = raw.get("env", "default")
    if not isinstance(env, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", env):
        problems.append("backlog.env: nombre de entorno no válido")
    labels = dict(DEFAULT_LABELS)
    raw_labels = raw.get("labels", {})
    if not isinstance(raw_labels, dict) or not all(
            k in DEFAULT_LABELS and isinstance(v, str) and v.strip() for k, v in raw_labels.items()):
        problems.append(f"backlog.labels: mapa con claves {list(DEFAULT_LABELS)} y etiquetas no vacías")
    else:
        labels.update({k: v.strip() for k, v in raw_labels.items()})
    count = raw.get("candidates", DEFAULT_CANDIDATES)
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_CANDIDATES:
        problems.append(f"backlog.candidates: entero entre 1 y {MAX_CANDIDATES}")
    candidate_order = raw.get("candidate_order", DEFAULT_CANDIDATE_ORDER)
    if not isinstance(candidate_order, str) or candidate_order not in CANDIDATE_ORDERS:
        problems.append(f"backlog.candidate_order: debe ser uno de {list(CANDIDATE_ORDERS)}")
    exclude_gates = raw.get("exclude_gates", False)
    if not isinstance(exclude_gates, bool):
        problems.append("backlog.exclude_gates: debe ser true o false")
    if problems:
        raise ValidationError(problems)
    return BacklogConfig(provider, env, tuple(labels.items()), count, _repositories(project_dir),
                         candidate_order, exclude_gates)


def _repositories(project_dir: Path) -> tuple[tuple[str, str], ...]:
    raw = _read(project_dir).get("repository", {})
    repos = raw.get("repos", {}) if isinstance(raw, dict) else {}
    if repos is None:
        return ()
    if not isinstance(repos, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in repos.items()):
        raise ValidationError(["repository.repos: mapa repo lógico → ruta relativa"])
    result = []
    for name, path in repos.items():
        target = (project_dir / path).resolve()
        if not target.is_dir() or not (target / ".git").exists():
            raise ValidationError([f"repository.repos.{name}: no es un repositorio Git: {path}"])
        result.append((name, str(target)))
    return tuple(sorted(result))


def load_stack_resolutions(project_dir: Path) -> dict[str, str]:
    """Decisiones de perfil por módulo guardadas en `stack.resolutions` (evita redetectar o repreguntar)."""
    raw = _read(project_dir).get("stack")
    if raw is None:
        return {}
    res = raw.get("resolutions") if isinstance(raw, dict) else None
    if not isinstance(res, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in res.items()):
        raise ValidationError(["stack.resolutions: mapa módulo → perfil"])
    return dict(res)


def save_stack(project_dir: Path, resolutions: dict[str, str], markers_hash: str) -> None:
    """Persiste el stack en `.devkit/project.yaml` conservando el resto de claves."""
    data = _read(project_dir)
    data["stack"] = {"resolutions": dict(sorted(resolutions.items())), "markers_hash": markers_hash}
    target = config_path(project_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _priority(labels: list[str]) -> int:
    ranks = [int(m.group(1)) for label in labels if (m := _PRIORITY_RE.match(label))]
    return min(ranks) if ranks else 99


def _rank(description: str) -> int:
    match = _RANK_RE.search(description)
    return int(match.group("rank")) if match else 9999


def _candidate(body: dict[str, Any], state: str) -> dict[str, Any]:
    labels = [str(label) for label in body.get("labels") or []]
    repo = next((label[len(_REPO_PREFIX):] for label in labels if label.startswith(_REPO_PREFIX)), "")
    return {"id": str(body.get("iid", "")), "title": str(body.get("title") or ""), "state": state,
            "priority": _priority(labels), "rank": _rank(str(body.get("description") or "")), "repo": repo, "url": str(body.get("web_url") or ""), "labels": labels}


def _priority_order_key(entry: tuple[dict[str, Any], dict[str, Any]]) -> tuple[bool, int, bool, int, int]:
    body, candidate = entry
    has_priority = any(_PRIORITY_RE.match(label) for label in candidate["labels"])
    has_rank = _RANK_RE.search(str(body.get("description") or "")) is not None
    return (not has_priority, candidate["priority"], not has_rank, candidate["rank"], int(candidate["id"] or 0))


def _is_gate(body: dict[str, Any]) -> bool:
    return any(str(label).casefold() == _GATE_LABEL for label in body.get("labels") or [])


def _numeric_iid(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        try:
            number = int(value)
        except ValueError:
            return None
        return number if number > 0 else None
    return None


def _page_iids(body: list[Any], page: int) -> list[int]:
    ids = []
    for index, item in enumerate(body, 1):
        if not isinstance(item, dict):
            raise WorkItemUnavailable(
                f"elemento no válido en página {page}, posición {index}: se esperaba un objeto de issue"
            )
        iid = _numeric_iid(item.get("iid"))
        if iid is None:
            raise WorkItemUnavailable(
                f"elemento no válido en página {page}, posición {index}: IID numérico positivo obligatorio"
            )
        ids.append(iid)
    return ids


def _validate_priority_metadata(body: dict[str, Any], candidate: dict[str, Any]) -> None:
    labels = [label for label in candidate["labels"] if label.casefold().startswith(_PRIORITY_PREFIX)]
    if len(labels) > 1:
        raise WorkItemUnavailable(f"la issue #{candidate['id']} tiene varias labels de prioridad: {', '.join(labels)}")
    priority = _PRIORITY_RE.match(labels[0]) if labels else None
    rank = _RANK_RE.search(str(body.get("description") or ""))
    if priority and rank and int(priority.group(1)) != int(rank.group("priority")):
        raise WorkItemUnavailable(
            f"la issue #{candidate['id']} tiene {labels[0]} y "
            f"Rank P{rank.group('priority')}.{rank.group('rank')} incompatibles"
        )


def _validate_distinct_states(active: list[dict[str, Any]], waiting: list[dict[str, Any]]) -> None:
    active_ids = {int(item["iid"]) for item in active}
    for item in waiting:
        iid = int(item["iid"])
        if iid in active_ids:
            raise WorkItemUnavailable(
                f"la issue #{iid} aparece en IN-PROGRESS y BACKLOG; repite la consulta o revisa sus labels"
            )


class GitLabBacklog(_Client):
    """Lee las US por etiqueta de workflow y cambia BACKLOG → IN-PROGRESS, verificando el resultado."""

    def __init__(self, project_dir: Path, config: BacklogConfig, environ: dict[str, str],
                 transport: HttpTransport | None = None) -> None:
        super().__init__(load_gitlab_config(project_dir, config.env), environ, transport)
        self.backlog = config
        self.project_dir = project_dir
        self.repositories = dict(_repositories(project_dir))

    def _issues(self, label: str, limit: int) -> list[dict[str, Any]]:
        paginate = self.backlog.candidate_order == "priority" or self.backlog.exclude_gates
        issues: list[dict[str, Any]] = []
        seen_pages: set[tuple[int, ...]] = set()
        seen_ids: set[int] = set()
        page = 1
        while True:
            params = {"state": "opened", "labels": label, "per_page": ISSUES_PER_PAGE,
                      "order_by": "created_at", "sort": "asc"}
            if page > 1:
                params["page"] = page
            query = urllib.parse.urlencode(params)
            status, body = self.call("GET", f"/issues?{query}")
            if status != 200 or not isinstance(body, list):
                raise WorkItemUnavailable(
                    f"respuesta inesperada de GitLab al listar el backlog, página {page} (HTTP {status})"
                )
            if not body:
                break
            if paginate:
                page_ids = _page_iids(body, page)
                signature = tuple(page_ids)
                if signature in seen_pages:
                    raise WorkItemUnavailable(f"GitLab devolvió una página de backlog repetida ({page})")
                if len(page_ids) != len(set(page_ids)) or seen_ids.intersection(page_ids):
                    raise WorkItemUnavailable(f"GitLab devolvió issues duplicadas al paginar (página {page})")
                seen_pages.add(signature)
                seen_ids.update(page_ids)
            issues.extend(item for item in body if isinstance(item, dict))
            if not paginate or (limit and len(issues) >= limit):
                break
            page += 1
        return issues[:limit if limit else None]

    def candidates(self, limit: int) -> list[dict[str, Any]]:
        """Lista candidatas según la política configurada, sin verificar dependencias."""
        active_issues = self._issues(self.backlog.label("in_progress"), 0)
        active = [(b, _candidate(b, "IN-PROGRESS")) for b in active_issues
                  if not self.backlog.exclude_gates or not _is_gate(b)]
        waiting_issues = self._issues(self.backlog.label("backlog"), 0)
        waiting = [(b, _candidate(b, "BACKLOG")) for b in waiting_issues
                   if not self.backlog.exclude_gates or not _is_gate(b)]
        if self.backlog.candidate_order == "priority":
            _validate_distinct_states(active_issues, waiting_issues)
            entries = active + waiting
            for body, candidate in entries:
                _validate_priority_metadata(body, candidate)
            ordered = sorted(entries, key=_priority_order_key)
        else:
            waiting.sort(key=lambda entry: (entry[1]["priority"], entry[1]["rank"], int(entry[1]["id"] or 0)))
            ordered = active + waiting
        result = [candidate for _, candidate in ordered[:limit]]
        for item in result:
            item["target_path"] = self.repositories.get(item["repo"])
        return result

    def start(self, issue_id: str) -> dict[str, Any]:
        iid = int(issue_id)
        todo, doing = self.backlog.label("backlog"), self.backlog.label("in_progress")
        status, body = self.call("GET", f"/issues/{iid}")
        if status == 404:
            raise WorkItemUnavailable(f"la US {iid} no existe o no hay acceso")
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"respuesta inesperada de GitLab (HTTP {status})")
        labels = [str(x) for x in body.get("labels") or []]
        if doing in labels and todo not in labels:
            return {**_candidate(body, "IN-PROGRESS"), "moved": False,
                    "target_path": self.repositories.get(_candidate(body, "IN-PROGRESS")["repo"])}
        if todo not in labels:
            raise ValidationError([f"la US {iid} no está en {todo} (etiquetas: {', '.join(labels) or 'ninguna'})"])
        status, updated = self.call("PUT", f"/issues/{iid}", {"remove_labels": todo, "add_labels": doing})
        new_labels = [str(x) for x in (updated or {}).get("labels", [])] if isinstance(updated, dict) else []
        if status != 200 or doing not in new_labels or todo in new_labels:
            raise DevkitRuntimeError(f"GitLab no confirmó el cambio de etiquetas de la US {iid} (HTTP {status})")
        candidate = _candidate(updated, "IN-PROGRESS")
        return {**candidate, "moved": True, "target_path": self.repositories.get(candidate["repo"])}

    def finish(self, issue_id: str) -> dict[str, Any]:
        """Tras la integración mueve la US de IN-PROGRESS a TESTING y verifica la respuesta. Idempotente."""
        iid = int(issue_id)
        doing, testing = self.backlog.label("in_progress"), self.backlog.label("testing")
        status, body = self.call("GET", f"/issues/{iid}")
        if status == 404:
            raise WorkItemUnavailable(f"la US {iid} no existe o no hay acceso")
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"respuesta inesperada de GitLab (HTTP {status})")
        labels = [str(x) for x in body.get("labels") or []]
        if testing in labels and doing not in labels:
            return {**_candidate(body, "TESTING"), "moved": False}
        if doing not in labels:
            raise ValidationError([f"la US {iid} no está en {doing} (etiquetas: {', '.join(labels) or 'ninguna'})"])
        status, updated = self.call("PUT", f"/issues/{iid}", {"remove_labels": doing, "add_labels": testing})
        new_labels = [str(x) for x in (updated or {}).get("labels", [])] if isinstance(updated, dict) else []
        if status != 200 or testing not in new_labels or doing in new_labels:
            raise DevkitRuntimeError(f"GitLab no confirmó el cambio de etiquetas de la US {iid} (HTTP {status})")
        return {**_candidate(updated, "TESTING"), "moved": True}
