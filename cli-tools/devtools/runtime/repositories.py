"""Coordinación de repositorios y worktrees aislados para un run multirrepo."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import re
from contextlib import AbstractContextManager, nullcontext
from datetime import datetime
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from typing import Any

import yaml

from . import gates
from .errors import PolicyViolation, ValidationError
from .git import GitPort
from .humanapproval import require_approval
from .models import RUN_ACTIVE, RUN_ID_RE, RunState
from .projectconfig import DEFAULT_PROTECTED_BRANCHES, config_path
from .reconcile import BLOCKING, INFO, WARNING, Finding, Report
from .store import FileStateStore

_REPO_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,40}")
_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", re.IGNORECASE)
_URL = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_ACTION = "repository_branch"


class _UniqueSafeLoader(yaml.SafeLoader):
    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        self.flatten_mapping(node)
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                duplicate = key in seen
                seen.add(key)
            except TypeError as exc:
                raise yaml.constructor.ConstructorError(None, None, "clave YAML no válida", key_node.start_mark) from exc
            if duplicate:
                raise yaml.constructor.ConstructorError(None, None, "clave YAML duplicada", key_node.start_mark)
        return super().construct_mapping(node, deep=deep)


class _AlreadyLockedStore(FileStateStore):
    """Permite usar RunService mientras el coordinador conserva el lock de ese run."""

    def __init__(self, store: FileStateStore, run_id: str) -> None:
        super().__init__(store.root)
        self._locked_run = run_id

    def lock(self, run_id: str, wait_seconds: float = 5.0) -> AbstractContextManager[None]:
        if run_id != self._locked_run:
            raise PolicyViolation("el lock no corresponde al run")
        return nullcontext()


def _repository_config(project_dir: Path) -> dict[str, Any]:
    path = config_path(project_dir)
    if not path.exists():
        return {}
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueSafeLoader) or {}
    except (OSError, UnicodeError, yaml.YAMLError):
        raise ValidationError([f"{path.name}: configuración YAML ilegible o inválida"]) from None
    if not isinstance(data, dict):
        raise ValidationError([f"{path.name}: debe ser un mapa"])
    repository = data.get("repository", {})
    if not isinstance(repository, dict):
        raise ValidationError([f"{path.name}: repository debe ser un mapa"])
    return repository


def _check_repo_id(repo_id: Any) -> str:
    if (
        not isinstance(repo_id, str)
        or not _REPO_ID.fullmatch(repo_id)
        or repo_id.endswith(".")
        or _WINDOWS_DEVICE.fullmatch(repo_id)
    ):
        raise ValidationError(["identificador de repositorio no válido"])
    return repo_id


def _policy(repository: dict[str, Any]) -> list[str]:
    value = repository.get("protected_branches", [])
    if (
        not isinstance(value, list)
        or not all(
            isinstance(item, str) and item.strip() == item and item
            and "://" not in item and all(ord(char) >= 32 and ord(char) != 127 for char in item)
            for item in value
        )
    ):
        raise ValidationError(["repository.protected_branches debe ser una lista de patrones no vacíos"])
    return value


def _git_identity(path: Path) -> tuple[Path, Path, GitPort]:
    try:
        root = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise PolicyViolation("el directorio del repositorio no existe o no es accesible") from exc
    if not root.is_dir():
        raise PolicyViolation("la ruta configurada no es un directorio Git")
    git = GitPort(root)
    top = git._out("rev-parse", "--show-toplevel")
    common = git._out("rev-parse", "--git-common-dir")
    if not git.available() or not top or not common:
        raise PolicyViolation("la ruta configurada no es un worktree Git válido")
    try:
        actual_root = Path(top).resolve(strict=True)
        common_path = Path(common)
        common_dir = (common_path if common_path.is_absolute() else root / common_path).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise PolicyViolation("no se puede resolver la identidad del repositorio Git") from exc
    if actual_root != root or not common_dir.is_dir():
        raise PolicyViolation("la ruta configurada debe ser la raíz de un worktree Git")
    return root, common_dir, git


def _check_branch(git: GitPort, branch: Any) -> str:
    if (
        not isinstance(branch, str)
        or not branch
        or branch != branch.strip()
        or branch.startswith("-")
        or "\x00" in branch
        or "@{" in branch
    ):
        raise ValidationError(["nombre de rama no válido"])
    result = git._run("check-ref-format", "--branch", branch)
    if result is None or result.returncode != 0 or result.stdout.strip() != branch:
        raise ValidationError(["nombre de rama no válido"])
    return branch


def _branch_sha(git: GitPort, branch: str) -> str | None:
    result = git._run("rev-parse", "--verify", "-q", f"refs/heads/{branch}^{{commit}}")
    if result is None:
        raise PolicyViolation("no se puede ejecutar Git")
    if result.returncode == 1:
        return None
    sha = result.stdout.strip()
    if result.returncode != 0 or not _SHA.fullmatch(sha):
        raise PolicyViolation("no se puede verificar la referencia local de Git")
    return sha


def snapshot_repositories(
    project_dir: Path, names: tuple[str, ...], default_base: str
) -> dict[str, dict[str, Any]]:
    """Congela las ocho claves del snapshot y ``default_base``; no crea ramas ni worktrees."""
    project_dir = Path(project_dir).resolve()
    coordinator = _repository_config(project_dir)
    configured = coordinator.get("repos")
    if not isinstance(configured, dict) or not configured:
        raise ValidationError(["repository.repos debe ser un mapa no vacío de id a ruta relativa"])
    for repo_id, path in configured.items():
        _check_repo_id(repo_id)
        if (
            not isinstance(path, str)
            or not path.strip()
            or path != path.strip()
            or "\x00" in path
            or Path(path).is_absolute()
            or PureWindowsPath(path).is_absolute()
            or PureWindowsPath(path).drive
            or _URL.match(path)
        ):
            raise ValidationError([f"[{repo_id}] la ruta del repositorio debe ser relativa y local"])
    selected = tuple(_check_repo_id(name) for name in names) if names else tuple(sorted(configured))
    if len(set(selected)) != len(selected):
        raise ValidationError(["hay identificadores de repositorio duplicados"])
    unknown = [name for name in selected if name not in configured]
    if unknown:
        raise ValidationError([f"repositorio no configurado: {unknown[0]}"])
    coordinator_policy = _policy(coordinator)
    result: dict[str, dict[str, Any]] = {}
    identities: dict[Path, str] = {}
    for repo_id in selected:
        try:
            root, common_dir, git = _git_identity(project_dir / configured[repo_id])
            local = _repository_config(root)
            _check_branch(git, default_base)
            base = _check_branch(git, local.get("base_branch", default_base))
            sha = _branch_sha(git, base)
            if sha is None:
                raise PolicyViolation(f"la rama base local '{base}' no existe")
            patterns = sorted({*DEFAULT_PROTECTED_BRANCHES, *coordinator_policy, *_policy(local)})
        except (PolicyViolation, ValidationError) as exc:
            raise ValidationError([f"[{repo_id}] {exc}"]) from exc
        if common_dir in identities:
            raise ValidationError([
                f"[{repo_id}] comparte git common dir con [{identities[common_dir]}]"
            ])
        identities[common_dir] = repo_id
        result[repo_id] = {
            "root": str(root),
            "git_common_dir": str(common_dir),
            "base_branch": base,
            "base_sha": sha,
            "protected_branches": patterns,
            "branch": None,
            "checkout": None,
            "status": "pending",
            "default_base": default_base,
        }
    return result


def _params_hash(run_id: str, repo_id: str, repo: dict[str, Any], branch: str, checkout: Path) -> str:
    payload = {
        "action": _ACTION,
        "run_id": run_id,
        "repo_id": repo_id,
        "root": repo["root"],
        "git_common_dir": repo["git_common_dir"],
        "base_branch": repo["base_branch"],
        "base_sha": repo["base_sha"],
        "default_base": repo.get("default_base", repo["base_branch"]),
        "branch": branch,
        "checkout": str(checkout),
        "protected_branches": repo["protected_branches"],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _worktree_entries(git: GitPort) -> list[dict[str, str]]:
    result = git._run("worktree", "list", "--porcelain", "-z")
    if result is None or result.returncode != 0:
        raise PolicyViolation("no se pueden inspeccionar los worktrees Git")
    entries: list[dict[str, str]] = []
    entry: dict[str, str] = {}
    for field in result.stdout.split("\0"):
        if not field:
            if entry:
                entries.append(entry)
                entry = {}
        elif field.startswith("worktree "):
            entry["path"] = field[len("worktree "):]
        elif field.startswith("branch "):
            entry["branch"] = field[len("branch "):]
    if entry:
        entries.append(entry)
    return entries


class RepositoryCoordinator:
    """Autoriza, crea y reconcilia una rama/worktree por repositorio del run."""

    def __init__(self, project_dir: Path) -> None:
        from .service import RunService

        self.project_dir = Path(project_dir).resolve()
        self.store = FileStateStore(self.project_dir / ".devkit" / "runs")
        self._service = RunService(self.store)

    def _repo(self, state: RunState, repo_id: str) -> dict[str, Any]:
        _check_repo_id(repo_id)
        repositories = getattr(state, "repositories", None)
        if repositories is None:
            raise PolicyViolation("el run legacy no tiene repositorios multirrepo")
        if not isinstance(repositories, dict) or repo_id not in repositories:
            raise ValidationError([f"[{repo_id}] repositorio no incluido en el run"])
        repo = repositories[repo_id]
        if (
            not isinstance(repo, dict)
            or any(not isinstance(repo.get(k), str) or not repo[k] for k in (
                "root", "git_common_dir", "base_branch", "base_sha"
            ))
            or not Path(repo["root"]).is_absolute()
            or not Path(repo["git_common_dir"]).is_absolute()
            or not _SHA.fullmatch(repo["base_sha"])
            or not isinstance(repo.get("protected_branches"), list)
            or not all(isinstance(p, str) and p for p in repo["protected_branches"])
            or repo.get("status") not in ("pending", "creating", "ready")
            or ("default_base" in repo and (not isinstance(repo["default_base"], str) or not repo["default_base"]))
        ):
            raise ValidationError([f"[{repo_id}] snapshot del repositorio inválido"])
        attempts = repo.get("attempts", [])
        if (not isinstance(attempts, list) or not all(isinstance(item, dict) for item in attempts)
                or (repo["status"] == "pending" and attempts)):
            raise ValidationError([f"[{repo_id}] historial de intentos inválido"])
        return repo

    def _checkout(self, run_id: str, repo_id: str) -> Path:
        if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
            raise ValidationError(["run_id no válido"])
        _check_repo_id(repo_id)
        try:
            run_dir = self.store._dir(run_id).resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise PolicyViolation(f"[{repo_id}] no existe el directorio del run") from exc
        parent = run_dir / "worktrees"
        checkout = parent / repo_id
        if parent.is_symlink() or checkout.is_symlink() or (parent.exists() and not parent.is_dir()):
            raise PolicyViolation(f"[{repo_id}] ubicación del worktree no segura")
        return checkout

    def _drift(self, repo_id: str, repo: dict[str, Any]) -> list[tuple[str, str]]:
        try:
            current = snapshot_repositories(
                self.project_dir, (repo_id,), repo.get("default_base", repo["base_branch"])
            )[repo_id]
        except (PolicyViolation, ValidationError, OSError) as exc:
            return [("repository_unavailable", f"no se puede verificar el repositorio o su configuración: {exc}")]
        problems = []
        if any(current[key] != repo[key] for key in ("root", "git_common_dir")):
            problems.append(("repository_changed", "cambió la identidad o la ruta del repositorio"))
        if any(current[key] != repo[key] for key in ("base_branch", "base_sha")):
            problems.append(("base_changed", "la rama base ya no coincide con la base y SHA congelados"))
        if current["protected_branches"] != repo["protected_branches"]:
            problems.append(("policy_changed", "cambió la política de ramas protegidas"))
        return problems

    def _require_current(self, repo_id: str, repo: dict[str, Any]) -> None:
        problems = self._drift(repo_id, repo)
        if problems:
            raise PolicyViolation(f"[{repo_id}] " + "; ".join(message for _, message in problems))

    def _target(self, state: RunState, repo_id: str, repo: dict[str, Any], branch: str) -> tuple[Path, str]:
        self._require_current(repo_id, repo)
        git = GitPort(Path(repo["root"]))
        _check_branch(git, branch)
        if any(fnmatch.fnmatchcase(branch, pattern) for pattern in repo["protected_branches"]):
            raise PolicyViolation(f"[{repo_id}] la rama destino está protegida")
        checkout = self._checkout(state.run_id, repo_id)
        return checkout, _params_hash(state.run_id, repo_id, repo, branch, checkout)

    @staticmethod
    def _effect(repo_id: str, repo: dict[str, Any], branch: str, checkout: Path) -> str:
        git = GitPort(Path(repo["root"]))
        entries = _worktree_entries(git)
        try:
            matching = [entry for entry in entries if Path(entry.get("path", "")).resolve() == checkout]
        except (OSError, RuntimeError) as exc:
            raise PolicyViolation(f"[{repo_id}] no se puede resolver un worktree registrado") from exc
        present = checkout.exists() or checkout.is_symlink()
        branch_sha = _branch_sha(git, branch)
        if not present and not matching and branch_sha is None:
            return "absent"
        if (
            checkout.is_symlink()
            or not checkout.is_dir()
            or len(matching) != 1
            or matching[0].get("branch") != f"refs/heads/{branch}"
            or branch_sha is None
        ):
            raise PolicyViolation(f"[{repo_id}] conflicto: rama o worktree existente no corresponde al intento")
        try:
            root, common, worktree = _git_identity(checkout)
        except PolicyViolation as exc:
            raise PolicyViolation(f"[{repo_id}] conflicto: worktree no válido") from exc
        head = worktree.head()
        if (
            root != checkout
            or str(common) != repo["git_common_dir"]
            or worktree.branch() != branch
            or head != branch_sha
            or not head
            or not worktree.is_ancestor(repo["base_sha"], head)
        ):
            raise PolicyViolation(f"[{repo_id}] conflicto: identidad, rama o historia del worktree divergente")
        return "matched"

    def _attempt(
        self, state: RunState, repo_id: str, repo: dict[str, Any], branch: str, checkout: Path
    ) -> tuple[dict[str, Any], str]:
        if repo.get("branch") != branch or repo.get("checkout") != str(checkout):
            raise PolicyViolation(f"[{repo_id}] el intento corresponde a otra rama o checkout")
        attempts = repo.get("attempts")
        if not isinstance(attempts, list) or not attempts or not isinstance(attempts[-1], dict):
            raise PolicyViolation(f"[{repo_id}] falta el registro del intento de creación")
        attempt = attempts[-1]
        params_hash = _params_hash(state.run_id, repo_id, repo, branch, checkout)
        if attempt.get("params_hash") != params_hash or not isinstance(attempt.get("approval_id"), str):
            raise PolicyViolation(f"[{repo_id}] los parámetros del intento no coinciden")
        approval = next((a for a in state.approvals if a.get("id") == attempt["approval_id"]), None)
        if (
            not approval
            or approval.get("status") != gates.APPROVAL_CONSUMED
            or approval.get("consumed_at") != attempt.get("started_at")
            or not isinstance(attempt.get("state"), str)
        ):
            raise PolicyViolation(f"[{repo_id}] falta la aprobación consumida del intento")
        try:
            consumed = datetime.fromisoformat(attempt["started_at"])
            if consumed.tzinfo is None or consumed > self._service._clock():
                raise ValueError("fecha de consumo inválida")
            historical = SimpleNamespace(approvals=state.approvals, current_state=attempt["state"])
            require_approval(historical, attempt["approval_id"], _ACTION, params_hash, consumed, allow_consumed=True)
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise PolicyViolation(f"[{repo_id}] aprobación histórica del intento inválida") from exc
        return attempt, params_hash

    def _consume(
        self, state: RunState, repo_id: str, repo: dict[str, Any], branch: str, checkout: Path,
        params_hash: str, approval_id: str,
    ) -> None:
        moment = self._service._clock()
        approval = require_approval(state, approval_id, _ACTION, params_hash, moment)
        if gates.find_approval(state, _ACTION, params_hash, moment) is None:
            raise ValidationError([f"[{repo_id}] falta una aprobación concedida y vigente"])
        expected = state.version
        now = moment.isoformat(timespec="seconds")
        approval["status"] = gates.APPROVAL_CONSUMED
        approval["consumed_at"] = now
        repo.update(branch=branch, checkout=str(checkout), status="creating")
        repo.setdefault("attempts", []).append({
            "approval_id": approval_id, "params_hash": params_hash, "state": state.current_state, "started_at": now,
        })
        state.updated_at = now
        self.store.save(state, expected)
        self.store.append_event(state.run_id, self._service._event(
            state, "external_action", operation=_ACTION, phase="creating", repo_id=repo_id,
            branch=branch, checkout=str(checkout), base_sha=repo["base_sha"], approval_id=approval_id,
            params_hash=params_hash,
        ))

    def request_branch(self, run_id: str, repo_id: str, branch: str, ttl_hours: int = 24) -> dict[str, Any]:
        """Devuelve la aprobación de RunService y los parámetros que debe revisar la persona."""
        from .service import RunService

        if isinstance(ttl_hours, bool) or not isinstance(ttl_hours, int) or not 1 <= ttl_hours <= 168:
            raise ValidationError(["ttl_hours: entero entre 1 y 168"])
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            if state.status != RUN_ACTIVE:
                raise PolicyViolation("solo un run activo puede solicitar la creación de ramas")
            repo = self._repo(state, repo_id)
            checkout, params_hash = self._target(state, repo_id, repo, branch)
            if repo["status"] == "ready":
                raise PolicyViolation(f"[{repo_id}] el repositorio ya tiene una rama creada")
            if repo["status"] == "creating":
                self._attempt(state, repo_id, repo, branch, checkout)
            elif repo.get("branch") is not None or repo.get("checkout") is not None:
                raise PolicyViolation(f"[{repo_id}] el snapshot pendiente contiene rama o checkout")
            if self._effect(repo_id, repo, branch, checkout) != "absent":
                raise PolicyViolation(f"[{repo_id}] ya existe un worktree del intento; recupéralo con su aprobación")
            details = {
                key: repo[key] for key in ("root", "git_common_dir", "base_branch", "base_sha", "protected_branches")
            }
            details["default_base"] = repo.get("default_base", repo["base_branch"])
            service = RunService(_AlreadyLockedStore(self.store, run_id), clock=self._service._clock)
            approval = service.request_approval(
                run_id, _ACTION, params_hash,
                reason=f"Crear {branch} en {repo_id} desde {details['base_branch']} ({details['base_sha']}) en {checkout}",
                ttl_hours=ttl_hours,
            )
            events = self.store.read_events(run_id)
            if not any(
                event.get("type") == "policy"
                and event.get("payload", {}).get("operation") == _ACTION
                and event.get("payload", {}).get("approval_id") == approval["id"]
                for event in events
            ):
                self.store.append_event(run_id, service._event(
                    state, "policy", operation=_ACTION, decision="request_approval",
                    repo_id=repo_id, approval_id=approval["id"], params_hash=params_hash,
                    branch=branch, checkout=str(checkout),
                ))
        return {**approval, **details, "repo_id": repo_id, "branch": branch, "checkout": str(checkout)}

    def _record_action(
        self, state: RunState, repo_id: str, repo: dict[str, Any], branch: str, checkout: Path,
        attempt: dict[str, Any],
    ) -> None:
        key = f"repository-branch:{repo_id}"
        expected = {
            "key": key, "type": _ACTION, "repo_id": repo_id, "ref": branch,
            "checkout": str(checkout), "base_sha": repo["base_sha"],
            "approval_id": attempt["approval_id"], "params_hash": attempt["params_hash"],
        }
        try:
            actions = self.store.read_actions(state.run_id)
        except (OSError, ValueError):
            raise PolicyViolation(f"[{repo_id}] no se puede leer el diario de acciones") from None
        if not all(isinstance(item, dict) for item in actions):
            raise PolicyViolation(f"[{repo_id}] el diario de acciones contiene registros inválidos")
        matches = [item for item in actions if item.get("key") == key]
        if len(matches) > 1 or (matches and any(matches[0].get(k) != v for k, v in expected.items())):
            raise PolicyViolation(f"[{repo_id}] el diario contiene una acción de rama contradictoria")
        if not matches and repo["status"] == "ready":
            raise PolicyViolation(f"[{repo_id}] falta la acción de creación del worktree registrado")
        if not matches and GitPort(checkout).head() != repo["base_sha"]:
            raise PolicyViolation(f"[{repo_id}] conflicto: no consta que el worktree se creara desde el SHA aprobado")
        action = matches[0] if matches else {
            **expected, "state": attempt["state"], "recorded_at": self._service._now(),
        }
        if not matches:
            self.store.append_action(state.run_id, action)
        try:
            events = self.store.read_events(state.run_id)
        except (OSError, ValueError):
            raise PolicyViolation(f"[{repo_id}] no se puede leer el diario de eventos") from None
        if not any(
            event.get("type") == "action_recorded"
            and event.get("payload", {}).get("action", {}).get("key") == key
            for event in events
        ):
            self.store.append_event(state.run_id, self._service._event(state, "action_recorded", action=action))

    def create_branch(self, run_id: str, repo_id: str, branch: str, approval_id: str) -> dict[str, Any]:
        """Consume la aprobación antes de Git y recupera intentos exactamente coincidentes."""
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            repo = self._repo(state, repo_id)
            checkout, params_hash = self._target(state, repo_id, repo, branch)
            status = repo["status"]
            if status == "pending":
                if state.status != RUN_ACTIVE:
                    raise PolicyViolation("solo un run activo puede crear ramas")
                if repo.get("branch") is not None or repo.get("checkout") is not None:
                    raise PolicyViolation(f"[{repo_id}] el snapshot pendiente contiene rama o checkout")
                if self._effect(repo_id, repo, branch, checkout) != "absent":
                    raise PolicyViolation(f"[{repo_id}] la rama o el worktree ya existen")
                self._consume(state, repo_id, repo, branch, checkout, params_hash, approval_id)
                attempt, _ = self._attempt(state, repo_id, repo, branch, checkout)
                effect = "absent"
            else:
                attempt, _ = self._attempt(state, repo_id, repo, branch, checkout)
                effect = self._effect(repo_id, repo, branch, checkout)
                if status == "ready" and effect != "matched":
                    raise PolicyViolation(f"[{repo_id}] falta el worktree registrado")
                if effect == "matched" and approval_id != attempt["approval_id"]:
                    raise PolicyViolation(f"[{repo_id}] el worktree pertenece a otro intento aprobado")
                if effect == "absent":
                    if state.status != RUN_ACTIVE:
                        raise PolicyViolation("solo un run activo puede crear ramas")
                    if approval_id != attempt["approval_id"]:
                        self._consume(state, repo_id, repo, branch, checkout, params_hash, approval_id)
                        attempt, _ = self._attempt(state, repo_id, repo, branch, checkout)
                    else:
                        require_approval(
                            state, approval_id, _ACTION, params_hash, self._service._clock(), allow_consumed=True
                        )
            if effect == "absent":
                self._require_current(repo_id, repo)
                checkout.parent.mkdir(parents=True, exist_ok=True)
                if self._checkout(run_id, repo_id) != checkout or self._effect(repo_id, repo, branch, checkout) != "absent":
                    raise PolicyViolation(f"[{repo_id}] apareció un conflicto antes de crear el worktree")
                self._require_current(repo_id, repo)
                require_approval(
                    state, attempt["approval_id"], _ACTION, params_hash, self._service._clock(), allow_consumed=True
                )
                git = GitPort(Path(repo["root"]))
                done = git._run(
                    "-c", "core.hooksPath=/dev/null", "worktree", "add", "--quiet",
                    "-b", branch, "--", str(checkout), repo["base_sha"],
                )
                if done is None or done.returncode != 0:
                    raise PolicyViolation(f"[{repo_id}] Git no pudo crear el worktree; se conserva el intento")
                if self._effect(repo_id, repo, branch, checkout) != "matched":
                    raise PolicyViolation(f"[{repo_id}] Git no produjo el worktree esperado")
            self._require_current(repo_id, repo)
            self._record_action(state, repo_id, repo, branch, checkout, attempt)
            if self._effect(repo_id, repo, branch, checkout) != "matched":
                raise PolicyViolation(f"[{repo_id}] el worktree cambió durante la creación")
            if repo["status"] != "ready":
                expected = state.version
                repo["status"] = "ready"
                attempt["completed_at"] = self._service._now()
                state.updated_at = attempt["completed_at"]
                self.store.save(state, expected)
            return {"repo_id": repo_id, **repo}

    def reconcile(self, state: RunState) -> Report:
        """Inspecciona cada repositorio sin modificar estado, ramas ni cambios pendientes."""
        report = Report()
        repositories = getattr(state, "repositories", None)
        if repositories is None:
            return report
        if not isinstance(repositories, dict) or not repositories:
            report.findings.append(Finding("repositories_invalid", BLOCKING, "[repositories] snapshot vacío o inválido"))
            return report
        try:
            actions = self.store.read_actions(state.run_id)
            actions_error = not all(isinstance(item, dict) for item in actions)
        except (OSError, ValueError):
            actions, actions_error = [], True
        for action in actions:
            if not isinstance(action, dict):
                continue
            action_repo = action.get("repo_id")
            if action_repo is not None and (not isinstance(action_repo, str) or action_repo not in repositories):
                label = action_repo if isinstance(action_repo, str) and _REPO_ID.fullmatch(action_repo) else "id-invalido"
                report.findings.append(Finding(
                    "action_repository_unknown", BLOCKING,
                    f"[{label}] el diario contiene una acción de un repositorio no incluido en el run",
                ))
        seen: dict[str, str] = {}
        for repo_id in repositories:
            def add(code: str, severity: str, message: str, current_repo: str = repo_id) -> None:
                report.findings.append(Finding(code, severity, f"[{current_repo}] {message}"))

            try:
                repo = self._repo(state, repo_id)
                checkout = self._checkout(state.run_id, repo_id)
            except (PolicyViolation, ValidationError) as exc:
                add("repository_invalid", BLOCKING, str(exc))
                continue
            common = repo["git_common_dir"]
            if common in seen:
                add("repository_duplicate", BLOCKING, f"comparte identidad Git con [{seen[common]}]")
            seen[common] = repo_id
            for code, message in self._drift(repo_id, repo):
                add(code, BLOCKING, message)
            if actions_error:
                add("actions_unavailable", BLOCKING, "no se puede leer el diario de acciones")
            relevant = [a for a in actions if isinstance(a, dict) and a.get("repo_id") == repo_id]
            unscoped = [a for a in actions if isinstance(a, dict) and a.get("type") == "commit" and not a.get("repo_id")]
            if unscoped:
                add("unattributed_commit", BLOCKING, "hay commits registrados sin identificar su repositorio")
            if any(
                isinstance(a, dict) and a.get("type") in ("push", "mr", "merge") and not a.get("repo_id")
                for a in actions
            ):
                add("unattributed_action", BLOCKING, "hay acciones Git o de integración sin identificar su repositorio")
            if repo["status"] == "pending":
                if repo.get("branch") is not None or repo.get("checkout") is not None or relevant:
                    add("pending_inconsistent", BLOCKING, "el repositorio pendiente tiene rama, checkout o acciones")
                try:
                    entries = _worktree_entries(GitPort(Path(repo["root"])))
                    if checkout.exists() or checkout.is_symlink() or any(
                        Path(entry.get("path", "")).resolve() == checkout for entry in entries
                    ):
                        add("unexpected_worktree", BLOCKING, "la ubicación reservada ya está ocupada")
                except (PolicyViolation, OSError, RuntimeError) as exc:
                    add("git_unavailable", BLOCKING, str(exc))
                continue
            branch = repo.get("branch")
            try:
                _check_branch(GitPort(Path(repo["root"])), branch)
                if any(fnmatch.fnmatchcase(branch, pattern) for pattern in repo["protected_branches"]):
                    raise PolicyViolation("la rama destino está protegida")
                attempt, _ = self._attempt(state, repo_id, repo, branch, checkout)
                effect = self._effect(repo_id, repo, branch, checkout)
            except (PolicyViolation, ValidationError) as exc:
                add("worktree_conflict", BLOCKING, str(exc))
                continue
            if repo["status"] == "creating":
                add("creation_incomplete", BLOCKING, "el intento debe recuperarse antes de continuar")
            if effect == "absent":
                if repo["status"] == "ready":
                    add("worktree_missing", BLOCKING, "falta el worktree y la rama registrados")
                continue
            journal = [a for a in relevant if a.get("key") == f"repository-branch:{repo_id}"]
            expected_action = {
                "type": _ACTION, "repo_id": repo_id, "ref": branch, "checkout": str(checkout),
                "base_sha": repo["base_sha"], "approval_id": attempt["approval_id"],
                "params_hash": attempt["params_hash"],
            }
            if (any(a.get("type") == _ACTION and a.get("key") != f"repository-branch:{repo_id}" for a in relevant)
                    or len(journal) > 1
                    or (journal and any(journal[0].get(k) != v for k, v in expected_action.items()))):
                add("action_conflict", BLOCKING, "el diario de creación contradice el intento")
            elif not journal and repo["status"] == "ready":
                add("action_missing", BLOCKING, "falta la acción de creación en el diario")
            git = GitPort(checkout)
            head = git.head()
            if repo["status"] == "creating" and not journal and head != repo["base_sha"]:
                add("worktree_conflict", BLOCKING, "no consta que el worktree se creara desde el SHA aprobado")
            status = git._run("status", "--porcelain=v1", "--untracked-files=normal")
            if status is None or status.returncode != 0:
                add("git_unavailable", BLOCKING, "no se puede inspeccionar el estado del worktree")
            elif status.stdout:
                add("dirty_tree", WARNING, "hay cambios sin confirmar en el worktree; se conservan")
            recorded: set[str] = set()
            for action in relevant:
                if action.get("type") != "commit":
                    continue
                ref = action.get("ref")
                if not isinstance(ref, str) or not git.commit_exists(ref):
                    add("recorded_commit_missing", BLOCKING, "un commit registrado no existe en este repositorio")
                elif not head or not git.is_ancestor(ref, head):
                    add("recorded_commit_diverged", BLOCKING, "un commit registrado no pertenece a la rama del run")
                else:
                    full = git._out("rev-parse", "--verify", f"{ref}^{{commit}}")
                    if full:
                        recorded.add(full)
            if head and head != repo["base_sha"]:
                if head in recorded:
                    add("head_advanced_by_recorded_actions", INFO, "HEAD avanzó mediante un commit registrado")
                else:
                    commits = (repo.get("integration") or {}).get("commits", {})
                    parent = git._out("rev-parse", f"{head}^")
                    pending = isinstance(commits, dict) and any(
                        isinstance(intent, dict) and (
                            (intent.get("status") == "creating" and intent.get("parent") == parent)
                            or (intent.get("status") == "done" and intent.get("sha") == head)
                        )
                        for intent in commits.values()
                    )
                    if pending:
                        add("commit_completion_pending", WARNING, "hay un commit pendiente de reconciliar")
                    else:
                        add("unrecorded_commits", WARNING, "hay commits nuevos sin registrar en este repositorio")
            external = sorted({
                a["type"] for a in relevant if a.get("type") in ("push", "mr", "merge", "comment", "transition")
            })
            if external:
                add("external_unverifiable", INFO, f"acciones externas no verificables localmente: {', '.join(external)}")
        return report
