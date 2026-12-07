"""Acciones de integración reanudables, identificadas por repositorio."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from . import gates, machine, multirepo, multirepo_gates, scm_git
from .errors import PolicyViolation, ValidationError
from .github_api import GitHubScm
from .gitlab_api import GitLabScm
from .models import RUN_ACTIVE, RunState
from .ports import CiPort, ScmPort
from .redact import redact
from .store import FileStateStore
from .units import UnitStore
from .workspace import run_git, run_git_paths_z


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _sha(data: Any) -> str:
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _save(store: FileStateStore, state: RunState, kind: str, payload: dict[str, Any]) -> None:
    expected = state.version
    state.updated_at = _now()
    store.save(state, expected)
    store.append_event(state.run_id, {
        "ts": state.updated_at, "run_id": state.run_id, "type": kind,
        "state": state.current_state, "payload": payload,
    })


def _action(store: FileStateStore, state: RunState, repo_id: str, kind: str, key: str,
            ref: str, details: str = "") -> None:
    existing = next((item for item in store.read_actions(state.run_id) if item.get("key") == key), None)
    if existing is not None:
        if existing.get("ref") != ref or existing.get("type") != kind or existing.get("repo_id") != repo_id:
            raise PolicyViolation(f"la acción {key!r} ya está asociada a otro resultado")
        return
    store.append_action(state.run_id, {
        "key": key, "type": kind, "repo_id": repo_id, "ref": ref, "details": redact(details)[0],
        "state": state.current_state, "recorded_at": _now(),
    })


def _head(checkout: Path) -> str:
    return run_git(checkout, "rev-parse", "--verify", "HEAD").strip()


def _provider_identity(checkout: Path, remote: str, scm: ScmPort, provider: str) -> dict[str, str]:
    url = run_git(checkout, "remote", "get-url", remote).strip()
    if "://" not in url and re.match(r"^(?:[^/@:]+@)?[^/:]+:", url):
        authority, path = url.split(":", 1)
        url = f"ssh://{authority}/{path}"
    parsed = urlsplit(url)
    if parsed.scheme not in ("https", "ssh", "git") or not parsed.hostname:
        raise PolicyViolation("el remoto debe identificar el servidor y proyecto SCM mediante HTTPS o SSH")
    host = parsed.hostname.lower()
    project = unquote(parsed.path).strip("/").removesuffix(".git")
    if provider == "github" and isinstance(scm, GitHubScm):
        api_host = (urlsplit(scm.config.api_url).hostname or "").lower()
        expected_host = "github.com" if api_host == "api.github.com" else api_host
        expected_project = scm.config.repo
    elif provider == "gitlab" and isinstance(scm, GitLabScm):
        base = urlsplit(scm.config.base_url)
        expected_host = (base.hostname or "").lower()
        expected_project = scm.config.project
        if expected_project.isdigit():
            status, body = scm.call("GET", "")
            if status != 200 or not isinstance(body, dict) or not isinstance(body.get("path_with_namespace"), str):
                raise PolicyViolation("no se pudo verificar el proyecto GitLab configurado contra el remoto")
            expected_project = body["path_with_namespace"]
        expected_project = "/".join(part for part in (base.path.strip("/"), expected_project) if part)
    else:
        raise PolicyViolation("el adaptador SCM no coincide con el proveedor declarado")
    if host != expected_host or project != expected_project:
        raise PolicyViolation("el proyecto SCM configurado no coincide con el remoto Git de este repositorio")
    return {"host": host, "project": project}


def _ready(store: FileStateStore, state: RunState, step: str) -> None:
    if state.status != RUN_ACTIVE or state.current_state != step:
        raise PolicyViolation(f"esta acción solo se admite en un run activo en {step}")
    multirepo_gates._integrity(store, state)
    problems = multirepo.unit_problems(store, state, require_done=True)
    problems.extend(multirepo.qa_problems(store, state))
    if problems:
        raise PolicyViolation("; ".join(problems))
    contexts = multirepo_gates._contexts(store, state)
    for gate in dict.fromkeys((*machine.required_gates("DEV.IMPLEMENT", state.requirements),
                              *machine.required_gates("DEV.GATES", state.requirements))):
        multirepo_gates.aggregate(store, state, gate, _integrity_checked=True, _cached_contexts=contexts)


def _commit_message(run_id: str, repo_id: str, group: dict[str, Any]) -> str:
    title = " ".join(str(group.get("title") or group["unit"]).split())
    title, count = redact(title)
    if count:
        raise ValidationError(["el título de la unidad contiene información sensible"])
    acs = ", ".join(str(item) for item in group.get("ac_refs", []))
    return (f"feat({group['unit']}): {title}\n\nAC: {acs}\n"
            f"Devkit-Run: {run_id}\nDevkit-Repository: {repo_id}\nDevkit-Unit: {group['unit']}\n\n"
            "Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>")


def _recover_commit(checkout: Path, repo_id: str, base_sha: str, intent: dict[str, Any]) -> str:
    head = _head(checkout)
    if multirepo.tree_hash(checkout, repo_id, base_sha) != intent["tree_hash"]:
        raise PolicyViolation(f"{repo_id}: el árbol cambió durante un commit pendiente; revisa antes de reanudar")
    if head == intent["parent"]:
        return scm_git.commit_group(checkout, intent["group"], intent["message"])["sha"]
    try:
        parent = run_git(checkout, "rev-parse", f"{head}^").strip()
        message = run_git(checkout, "show", "-s", "--format=%B", head).rstrip("\n")
        files = run_git_paths_z(checkout, "diff", "--name-only", "-z", "--no-renames", intent["parent"], head)
    except PolicyViolation as exc:
        raise PolicyViolation(f"{repo_id}: no se puede reconciliar el commit pendiente: {exc}") from exc
    if (parent != intent["parent"] or message != intent["message"] or set(files) != set(intent["group"]["files"])):
        raise PolicyViolation(f"{repo_id}: HEAD no coincide con el commit pendiente; no se repite automáticamente")
    return head


def commit(store: FileStateStore, run_id: str, repo_id: str) -> dict[str, Any]:
    with store.lock(run_id):
        state = store.load(run_id)
        _ready(store, state, "INT.COMMIT")
        repo = multirepo.repository(state, repo_id)
        checkout = Path(repo["checkout"])
        integration = repo.setdefault("integration", {})
        records = integration.setdefault("commits", {})
        for unit_id, record in records.items():
            if record["status"] == "creating":
                sha = _recover_commit(checkout, repo_id, repo["base_sha"], record)
                record.update({"status": "done", "sha": sha, "finished_at": _now()})
                integration["last_commit_sha"] = sha
                _save(store, state, "repository_commit_recovered", {"repo_id": repo_id, "unit": unit_id, "sha": sha})
            _action(store, state, repo_id, "commit", f"commit:{repo_id}:{unit_id}", record["sha"], unit_id)
        expected_head = integration.get("last_commit_sha", repo["base_sha"])
        if _head(checkout) != expected_head:
            raise PolicyViolation(f"{repo_id}: hay commits no registrados; reconcilia antes de continuar")
        units = [u for u in UnitStore(store._dir(run_id)).load() if u.get("repo_id") == repo_id]
        plan = scm_git.plan_commits(checkout, [{**unit, "tests": []} for unit in units])
        known_units = {unit["id"] for unit in units}
        unexpected = [*plan["unexpected"], *[f for g in plan["groups"] if g["unit"] not in known_units
                                               for f in g["files"]]]
        if unexpected:
            raise PolicyViolation(f"{repo_id}: cambios fuera de las unidades aprobadas: {unexpected!r}")
        for group in plan["groups"]:
            unit_id = group["unit"]
            if unit_id in records:
                raise PolicyViolation(f"{repo_id}: la unidad {unit_id} ya tiene un commit y ha vuelto a cambiar")
            intent = {
                "status": "creating", "parent": _head(checkout), "group": group,
                "tree_hash": multirepo.tree_hash(checkout, repo_id, repo["base_sha"]),
                "message": _commit_message(run_id, repo_id, group), "started_at": _now(),
            }
            records[unit_id] = intent
            _save(store, state, "repository_commit_started", {"repo_id": repo_id, "unit": unit_id,
                                                               "parent": intent["parent"]})
            sha = _recover_commit(checkout, repo_id, repo["base_sha"], intent)
            intent.update({"status": "done", "sha": sha, "finished_at": _now()})
            integration["last_commit_sha"] = sha
            _save(store, state, "repository_commit_recorded", {"repo_id": repo_id, "unit": unit_id, "sha": sha})
            _action(store, state, repo_id, "commit", f"commit:{repo_id}:{unit_id}", sha, unit_id)
        if not records:
            raise PolicyViolation(f"{repo_id}: no hay cambios que confirmar para las unidades del plan")
        result = {"status": "done", "sha": _head(checkout), "units": list(records), "finished_at": _now()}
        integration["commit"] = result
        _save(store, state, "repository_commits_complete", {"repo_id": repo_id, **result})
        return {"repo_id": repo_id, **result}


def push(store: FileStateStore, run_id: str, repo_id: str, remote: str, expected_remote: str | None) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}", remote):
        raise ValidationError(["remote: usa el nombre de un remoto Git, no una URL"])
    if expected_remote is not None and not re.fullmatch(r"[0-9a-f]{40,64}", expected_remote):
        raise ValidationError(["expected-remote-head debe ser un SHA completo"])
    with store.lock(run_id):
        state = store.load(run_id)
        _ready(store, state, "INT.PUSH")
        repo = multirepo.repository(state, repo_id)
        checkout, branch = Path(repo["checkout"]), repo["branch"]
        head = _head(checkout)
        integration = repo.setdefault("integration", {})
        if (integration.get("commit") or {}).get("sha") != head:
            raise PolicyViolation(f"{repo_id}: HEAD no coincide con los commits registrados")
        old = integration.get("push")
        params = {"remote": remote, "branch": branch, "sha": head, "expected_remote_head": expected_remote}
        if old is not None and any(old.get(key) != value for key, value in params.items()):
            raise PolicyViolation(f"{repo_id}: el push pendiente tiene otros parámetros; reconcilia antes de cambiarlo")
        if old is None:
            current = scm_git.remote_head(checkout, remote, branch)
            if current not in (expected_remote, head):
                raise PolicyViolation(f"{repo_id}: el remoto cambió; no se sobrescribe")
            old = {"status": "creating", **params, "started_at": _now()}
            integration["push"] = old
            _save(store, state, "repository_push_started", {"repo_id": repo_id, **old})
        current = scm_git.remote_head(checkout, remote, branch)
        if current != head:
            if current != expected_remote:
                raise PolicyViolation(f"{repo_id}: el remoto cambió; no se sobrescribe")
            scm_git.push(checkout, remote, branch, expected_remote)
        if scm_git.remote_head(checkout, remote, branch) != head:
            raise PolicyViolation(f"{repo_id}: no se pudo verificar el SHA publicado")
        old.update({"status": "done", "finished_at": _now()})
        _save(store, state, "repository_push_recorded", {"repo_id": repo_id, **old})
        _action(store, state, repo_id, "push", f"push:{repo_id}:{head}", head, f"{remote}/{branch}")
        return {"repo_id": repo_id, **old}


def change_request(
    store: FileStateStore, run_id: str, repo_id: str, scm: ScmPort, provider: str, env: str,
    title: str, description: str, target: str | None,
) -> dict[str, Any]:
    for name, value in (("título", title), ("descripción", description)):
        if not value.strip() or redact(value)[1]:
            raise ValidationError([f"{name}: obligatorio y sin secretos"])
    with store.lock(run_id):
        state = store.load(run_id)
        _ready(store, state, "INT.MR")
        repo = multirepo.repository(state, repo_id)
        checkout, branch = Path(repo["checkout"]), repo["branch"]
        head = _head(checkout)
        target = target or repo["base_branch"]
        if (target == branch or subprocess.run(
            ["git", "check-ref-format", "--branch", target], cwd=checkout, capture_output=True, check=False,
        ).returncode != 0):
            raise ValidationError([f"{repo_id}: la rama destino no es válida"])
        integration = repo.setdefault("integration", {})
        if (integration.get("push") or {}).get("status") != "done" or integration["push"]["sha"] != head:
            raise PolicyViolation(f"{repo_id}: falta publicar el SHA actual antes de crear la MR/PR")
        identity = _provider_identity(checkout, integration["push"]["remote"], scm, provider)
        params = {"branch": branch, "target": target, "sha": head, "provider": provider, "env": env,
                  "title": title, "description_hash": _sha(description), "scm_identity": identity}
        old = integration.get("mr")
        if old is not None and any(old.get(key) != value for key, value in params.items()):
            raise PolicyViolation(f"{repo_id}: la MR pendiente tiene otros parámetros; reconcilia antes de cambiarlos")
        if scm.remote_head(branch) != head:
            raise PolicyViolation(f"{repo_id}: el proveedor no confirma la rama publicada con este SHA")
        if old is None:
            old = {"status": "creating", **params, "started_at": _now()}
            integration["mr"] = old
            _save(store, state, "repository_mr_started", {"repo_id": repo_id, **old})
        mr = scm.create_change_request(branch, target, title, description, draft=True)
        if (not mr.id or not mr.url or mr.source_branch != branch or mr.target_branch != target
                or mr.head_sha != head or (old["status"] == "creating" and not mr.draft)):
            raise PolicyViolation(f"{repo_id}: la MR/PR no coincide con la rama, destino o SHA registrado")
        if redact(mr.url)[1]:
            raise PolicyViolation(f"{repo_id}: la URL de la MR contiene credenciales")
        old.update({"status": "done", "id": mr.id, "url": mr.url, "draft": mr.draft, "finished_at": _now()})
        _save(store, state, "repository_mr_recorded", {"repo_id": repo_id, **old})
        _action(store, state, repo_id, "mr", f"mr:{repo_id}:{branch}", mr.id, mr.url)
        return {"repo_id": repo_id, **old}


def check_ci(
    store: FileStateStore, run_id: str, repo_id: str, scm: ScmPort, ci: CiPort, provider: str, env: str,
) -> dict[str, Any]:
    with store.lock(run_id):
        state = store.load(run_id)
        _ready(store, state, "INT.CI_MONITOR")
        repo = multirepo.repository(state, repo_id)
        head = _head(Path(repo["checkout"]))
        integration = repo.setdefault("integration", {})
        if (integration.get("mr") or {}).get("status") != "done" or integration["mr"]["sha"] != head:
            raise PolicyViolation(f"{repo_id}: falta una MR/PR registrada para este SHA")
        mr = integration["mr"]
        identity = _provider_identity(Path(repo["checkout"]), integration["push"]["remote"], scm, provider)
        if provider != mr["provider"] or env != mr["env"] or identity != mr["scm_identity"]:
            raise PolicyViolation(f"{repo_id}: CI no corresponde al proveedor de la MR/PR registrada")
        pipeline = ci.pipeline_for_sha(repo["branch"], head)
        if pipeline is None or pipeline.sha != head:
            raise PolicyViolation(f"{repo_id}: no existe pipeline para {head}")
        record = {"status": "done" if pipeline.status == "success" else "failed", "sha": head,
                  "pipeline_id": pipeline.id, "pipeline_status": pipeline.status, "url": pipeline.url,
                  "finished_at": _now()}
        integration["ci"] = record
        _save(store, state, "repository_ci_recorded", {"repo_id": repo_id, **record})
        return {"repo_id": repo_id, **record}


def merge_params(state: RunState, repo_id: str) -> dict[str, Any]:
    repo = multirepo.repository(state, repo_id)
    integration = repo.get("integration") or {}
    mr, ci = integration.get("mr") or {}, integration.get("ci") or {}
    head = _head(Path(repo["checkout"]))
    if (mr.get("status") != "done" or mr.get("sha") != head
            or ci.get("status") != "done" or ci.get("sha") != head):
        raise PolicyViolation(f"{repo_id}: la MR/PR y CI deben estar verificadas para el SHA actual")
    return {
        "run_id": state.run_id, "repo_id": repo_id, "root": repo["root"],
        "git_common_dir": repo["git_common_dir"], "branch": repo["branch"], "target": mr["target"],
        "sha": head, "provider": mr["provider"], "env": mr["env"], "mr_id": mr["id"],
    }


def request_merge(store: FileStateStore, run_id: str, repo_id: str) -> dict[str, Any]:
    from .service import RunService

    state = store.load(run_id)
    _ready(store, state, "INT.MERGE")
    params = merge_params(state, repo_id)
    service = RunService(store)
    return service.request_approval(
        run_id, "repository_merge", _sha(params),
        f"Fusionar {repo_id}: {params['branch']} -> {params['target']} al SHA {params['sha']}",
    )


def merge(
    store: FileStateStore, run_id: str, repo_id: str, scm: ScmPort, ci: CiPort,
    provider: str, env: str, approval_id: str,
) -> dict[str, Any]:
    with store.lock(run_id):
        state = store.load(run_id)
        _ready(store, state, "INT.MERGE")
        repo = multirepo.repository(state, repo_id)
        params = merge_params(state, repo_id)
        if provider != params["provider"] or env != params["env"]:
            raise PolicyViolation(f"{repo_id}: el proveedor no coincide con la MR/PR registrada")
        integration = repo.setdefault("integration", {})
        identity = _provider_identity(Path(repo["checkout"]), integration["push"]["remote"], scm, provider)
        if identity != integration["mr"]["scm_identity"]:
            raise PolicyViolation(f"{repo_id}: el proveedor no corresponde a la MR/PR registrada")
        current = scm.get_change_request(params["mr_id"])
        if (current.id != params["mr_id"] or current.source_branch != params["branch"] or current.target_branch != params["target"]
                or current.head_sha != params["sha"]):
            raise PolicyViolation(f"{repo_id}: la MR/PR cambió desde la aprobación")
        pipeline = ci.pipeline_for_sha(params["branch"], params["sha"])
        if pipeline is None or pipeline.sha != params["sha"] or pipeline.status != "success":
            raise PolicyViolation(f"{repo_id}: CI no está verde para el SHA aprobado")
        intent = integration.get("merge")
        if intent is not None and intent.get("params_hash") != _sha(params):
            raise PolicyViolation(f"{repo_id}: la fusión pendiente tiene otros parámetros")
        if intent is None:
            approval = next((item for item in state.approvals if item.get("id") == approval_id), None)
            valid = gates.find_approval(state, "repository_merge", _sha(params), datetime.now(UTC))
            if approval is None or valid is None or valid["id"] != approval_id:
                raise PolicyViolation(f"{repo_id}: falta aprobación vigente para esta fusión exacta")
            approval["status"] = gates.APPROVAL_CONSUMED
            approval["consumed_at"] = _now()
            intent = {"status": "creating", "params_hash": _sha(params), "approval_id": approval_id,
                      "sha": params["sha"], "started_at": _now()}
            integration["merge"] = intent
            _save(store, state, "repository_merge_started", {"repo_id": repo_id, **intent})
        elif intent.get("approval_id") != approval_id:
            raise PolicyViolation(f"{repo_id}: la fusión pendiente pertenece a otra aprobación")
        elif current.state != "merged":
            approval = next((item for item in state.approvals if item.get("id") == approval_id), None)
            if approval is None or gates.is_expired(approval, datetime.now(UTC)):
                raise PolicyViolation(f"{repo_id}: la autorización de fusión pendiente ha caducado")
        if current.state != "merged":
            current = scm.merge_change_request(params["mr_id"], params["sha"])
        if (current.id != params["mr_id"] or current.state != "merged" or current.source_branch != params["branch"]
                or current.target_branch != params["target"] or current.head_sha != params["sha"]):
            raise PolicyViolation(f"{repo_id}: el proveedor no confirmó la fusión del SHA aprobado")
        intent.update({"status": "done", "mr_id": current.id, "url": current.url, "user_approved": True,
                       "finished_at": _now()})
        if all((item.get("integration") or {}).get("merge", {}).get("status") == "done"
               for item in (state.repositories or {}).values()):
            state.merge_result = {"provider": "multirepo", "state": "merged", "verified": True,
                                  "user_approved": True, "source_branch": state.branch, "verified_at": _now()}
        _save(store, state, "repository_merge_recorded", {"repo_id": repo_id, **intent})
        _action(store, state, repo_id, "merge", f"merge:{repo_id}:{params['sha']}", params["sha"], current.url)
        return {"repo_id": repo_id, **intent}


_ACTION_KEYS = {
    "commit_recorded": "commit", "push_recorded": "push", "mr_recorded": "mr",
    "ci_green": "ci", "merge_verified": "merge",
}


def aggregate(store: FileStateStore, state: RunState, gate: str) -> dict[str, Any]:
    if state.repositories is None or gate not in _ACTION_KEYS:
        raise ValidationError([f"acción multirrepositorio no soportada: {gate}"])
    multirepo_gates._integrity(store, state)
    records: dict[str, dict[str, Any]] = {}
    problems = []
    for repo_id, repo in sorted(state.repositories.items()):
        record = (repo.get("integration") or {}).get(_ACTION_KEYS[gate])
        if not isinstance(record, dict) or record.get("status") != "done":
            problems.append(f"{repo_id}: falta {gate}")
            continue
        if record.get("sha") != _head(Path(repo["checkout"])):
            problems.append(f"{repo_id}: {gate} corresponde a otro SHA")
            continue
        records[repo_id] = record
    if problems:
        raise ValidationError(problems)
    finished = max(record["finished_at"] for record in records.values())
    return {"gate_id": gate, "status": "passed", "tool": "devtools multirepo aggregate",
            "inputs_hash": _sha(records), "started_at": finished, "finished_at": finished,
            "summary": "; ".join(f"{repo_id}: {record['sha'][:12]}" for repo_id, record in records.items())}


def checkpoint_problems(store: FileStateStore, state: RunState, evidence: tuple[Any, ...]) -> list[str]:
    if state.repositories is None:
        return []
    if state.current_state == "INT.CI_REPAIR":
        return ["INT.CI_REPAIR multirrepositorio no está soportado; pausa y escala"]
    required = machine.required_gates(state.current_state, state.requirements)
    supplied = {item.gate_id: item for item in evidence}
    problems = []
    for gate in required:
        if gate not in _ACTION_KEYS:
            continue
        try:
            expected = aggregate(store, state, gate)
        except (ValidationError, PolicyViolation) as exc:
            problems.append(str(exc))
            continue
        if gate not in supplied or supplied[gate].inputs_hash != expected["inputs_hash"]:
            problems.append(f"{gate}: falta la evidencia agregada de los repositorios")
    return problems
