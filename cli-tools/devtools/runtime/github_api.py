"""Adaptadores GitHub de SCM y CI (PR y GitHub Actions) sobre los mismos puertos que GitLab.

El token solo viaja en la cabecera y nunca se imprime. Se ha verificado solo con transportes simulados.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from devtools.runtime.errors import ValidationError
from devtools.runtime.gitlab_api import MAX_LOG_CHARS, HttpTransport, RateLimited
from devtools.runtime.ports import ChangeRequest, CiJob, Pipeline
from devtools.runtime.redact import find_secrets, redact
from devtools.runtime.workitem import WorkItemUnavailable

DEFAULT_API_URL = "https://api.github.com"
_TOKEN_REF_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
_REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
_STATUS_MAP = {"queued": "pending", "waiting": "pending", "requested": "pending", "pending": "pending",
               "in_progress": "running"}
_CONCLUSION_MAP = {"success": "success", "failure": "failed", "timed_out": "failed", "startup_failure": "failed",
                   "cancelled": "canceled", "skipped": "skipped", "neutral": "success", "action_required": "failed"}


@dataclass(frozen=True)
class GitHubConfig:
    repo: str
    token_ref: str
    api_url: str = DEFAULT_API_URL


def load_github_config(project_dir: Path, env: str) -> GitHubConfig:
    """Lee `.devkit/environments/<env>.yaml` con provider github; el token solo se referencia por nombre."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", env):
        raise ValidationError([f"entorno no válido: {env!r}"])
    path = Path(project_dir) / ".devkit" / "environments" / f"{env}.yaml"
    if not path.is_file():
        raise WorkItemUnavailable(f"falta {path.name}: crea el fichero con provider: github y github.repo, "
                                  "github.token_ref")
    text = path.read_text(encoding="utf-8")
    if find_secrets(text):
        raise ValidationError([f"{path.name} contiene un posible secreto; usa token_ref con el nombre de una variable"])
    data = yaml.safe_load(text) or {}
    section = data.get("github") if isinstance(data, dict) else None
    if not isinstance(section, dict):
        raise ValidationError([f"{path.name}: falta la sección github"])
    repo, ref = str(section.get("repo", "")).strip(), str(section.get("token_ref", "")).strip()
    api_url = str(section.get("api_url", DEFAULT_API_URL)).strip().rstrip("/")
    problems = []
    if not _REPO_RE.match(repo):
        problems.append("github.repo: debe tener la forma propietario/repositorio")
    if not _TOKEN_REF_RE.match(ref):
        problems.append("github.token_ref: nombre de variable en MAYÚSCULAS, no el valor del token")
    parsed = urllib.parse.urlparse(api_url)
    if parsed.scheme != "https" or not parsed.hostname:
        problems.append("github.api_url: debe ser https://…")
    if problems:
        raise ValidationError(problems)
    return GitHubConfig(repo, ref, api_url)


def env_provider(project_dir: Path, env: str) -> str:
    """Proveedor declarado en `.devkit/environments/<env>.yaml` (gitlab por defecto; `local` = sin remoto)."""
    path = Path(project_dir) / ".devkit" / "environments" / f"{env}.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return "gitlab"
    return str(data.get("provider", "gitlab")).strip().lower() if isinstance(data, dict) else "gitlab"


class _NoAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    """Los logs de Actions redirigen a almacenamiento externo: no se reenvía el token a otro host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(newurl).hostname != urllib.parse.urlparse(req.full_url).hostname:
            new.headers.pop("Authorization", None)
        return new


def urllib_http(method: str, url: str, headers: dict[str, str], body: dict[str, Any] | None) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={**headers, "Content-Type": "application/json"},
                                     method=method)
    try:
        with urllib.request.build_opener(_NoAuthOnRedirect).open(request, timeout=20) as response:  # noqa: S310
            raw = response.read(2_000_000)
            try:
                return response.status, json.loads(raw)
            except json.JSONDecodeError:
                return response.status, raw.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise WorkItemUnavailable(f"no se pudo contactar con GitHub: {type(exc).__name__}") from exc


class _Client:
    def __init__(self, config: GitHubConfig, environ: dict[str, str], transport: HttpTransport | None) -> None:
        self.config = config
        self._token = environ.get(config.token_ref, "")
        self._transport = transport or urllib_http

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        if not self._token:
            raise WorkItemUnavailable(f"falta la variable de entorno {self.config.token_ref}: expórtala con un token")
        url = f"{self.config.api_url}/repos/{self.config.repo}{path}"
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28"}
        status, payload = self._transport(method, url, headers, body)
        if status == 401 or (status == 403 and not _is_rate_limit(payload)):
            raise WorkItemUnavailable(f"GitHub rechazó el token {self.config.token_ref} (HTTP {status}); revisa su alcance")
        if status == 429 or (status == 403 and _is_rate_limit(payload)):
            raise RateLimited("GitHub limitó las peticiones: espera y repite")
        return status, payload


def _is_rate_limit(payload: Any) -> bool:
    return isinstance(payload, dict) and "rate limit" in str(payload.get("message", "")).lower()


def _pr(body: dict[str, Any]) -> ChangeRequest:
    state = "merged" if body.get("merged_at") else str(body.get("state") or "")
    return ChangeRequest(
        id=str(body.get("number", "")), url=str(body.get("html_url") or ""),
        source_branch=str((body.get("head") or {}).get("ref") or ""),
        target_branch=str((body.get("base") or {}).get("ref") or ""),
        draft=bool(body.get("draft")), state=state,
        head_sha=str((body.get("head") or {}).get("sha") or ""))


class GitHubScm(_Client):
    """Pull requests de GitHub; el merge se ejecuta solo tras aprobación y se verifica por API."""

    def find_change_request(self, source_branch: str) -> ChangeRequest | None:
        owner = self.config.repo.split("/")[0]
        query = urllib.parse.urlencode({"head": f"{owner}:{source_branch}", "state": "open"})
        status, body = self.call("GET", f"/pulls?{query}")
        if status != 200 or not isinstance(body, list):
            raise WorkItemUnavailable(f"respuesta inesperada al buscar la PR (HTTP {status})")
        return _pr(body[0]) if body else None

    def create_change_request(self, source_branch: str, target_branch: str, title: str, description: str,
                              draft: bool = True) -> ChangeRequest:
        existing = self.find_change_request(source_branch)
        if existing is not None:
            return existing
        status, body = self.call("POST", "/pulls", {
            "head": source_branch, "base": target_branch, "title": title,
            "body": redact(description)[0], "draft": draft})
        if status == 422:
            found = self.find_change_request(source_branch)
            if found is not None:
                return found
        if status not in (200, 201) or not isinstance(body, dict):
            raise WorkItemUnavailable(f"no se pudo crear la PR (HTTP {status})")
        return _pr(body)

    def update_description(self, change_request_id: str, description: str) -> ChangeRequest:
        status, body = self.call("PATCH", f"/pulls/{int(change_request_id)}", {"body": redact(description)[0]})
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"no se pudo actualizar la PR (HTTP {status})")
        return _pr(body)

    def get_change_request(self, change_request_id: str) -> ChangeRequest:
        status, body = self.call("GET", f"/pulls/{int(change_request_id)}")
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"no se pudo leer la PR #{change_request_id} (HTTP {status})")
        return _pr(body)

    def merge_change_request(self, change_request_id: str, expected_head_sha: str) -> ChangeRequest:
        current = self.get_change_request(change_request_id)
        if current.state == "merged":
            return current
        if current.state != "open":
            raise WorkItemUnavailable(f"la PR #{change_request_id} no está abierta (estado: {current.state})")
        if current.head_sha != expected_head_sha:
            raise WorkItemUnavailable(
                f"la rama origen de la PR #{change_request_id} cambió desde la aprobación; "
                "vuelve a verificar CI y solicita aprobación de nuevo"
            )
        if current.draft:
            ready_status, _ = self.call("POST", f"/pulls/{int(change_request_id)}/ready_for_review")
            if ready_status not in (200, 201):
                raise WorkItemUnavailable(f"no se pudo marcar como lista para revisión la PR #{change_request_id}")
        status, body = self.call(
            "PUT", f"/pulls/{int(change_request_id)}/merge",
            {"sha": expected_head_sha, "merge_method": "merge"},
        )
        if status != 200 or not isinstance(body, dict) or body.get("merged") is not True:
            raise WorkItemUnavailable(f"GitHub no pudo fusionar la PR #{change_request_id} (HTTP {status})")
        merged = self.get_change_request(change_request_id)
        if merged.state != "merged":
            raise WorkItemUnavailable(
                f"GitHub no confirmó la fusión de la PR #{change_request_id} (estado: {merged.state})"
            )
        return merged

    def remote_head(self, branch: str) -> str | None:
        status, body = self.call("GET", f"/branches/{urllib.parse.quote(branch, safe='')}")
        if status == 404:
            return None
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"respuesta inesperada al leer la rama (HTTP {status})")
        return str((body.get("commit") or {}).get("sha") or "") or None

    def protection(self, branch: str) -> dict[str, Any]:
        status, _ = self.call("GET", f"/branches/{urllib.parse.quote(branch, safe='')}/protection")
        return {"protected": status == 200, "known": status in (200, 404)}


def _run(body: dict[str, Any]) -> Pipeline:
    if body.get("status") == "completed":
        status = _CONCLUSION_MAP.get(str(body.get("conclusion")), "unknown")
    else:
        status = _STATUS_MAP.get(str(body.get("status")), "unknown")
    return Pipeline(id=str(body.get("id", "")), sha=str(body.get("head_sha") or ""), status=status,
                    url=str(body.get("html_url") or ""))


class GitHubCi(_Client):
    """GitHub Actions: un workflow run es el equivalente de un pipeline."""

    def pipeline_for_sha(self, branch: str, sha: str) -> Pipeline | None:
        query = urllib.parse.urlencode({"head_sha": sha, "branch": branch, "per_page": 20})
        status, body = self.call("GET", f"/actions/runs?{query}")
        runs = body.get("workflow_runs") if isinstance(body, dict) else None
        if status != 200 or not isinstance(runs, list):
            raise WorkItemUnavailable(f"respuesta inesperada al leer workflow runs (HTTP {status})")
        matching = sorted((r for r in runs if str(r.get("head_sha")) == sha), key=lambda r: int(r.get("id", 0)),
                          reverse=True)
        return _run(matching[0]) if matching else None

    def failed_jobs(self, pipeline_id: str) -> list[CiJob]:
        status, body = self.call("GET", f"/actions/runs/{int(pipeline_id)}/jobs?filter=latest&per_page=100")
        jobs_raw = body.get("jobs") if isinstance(body, dict) else None
        if status != 200 or not isinstance(jobs_raw, list):
            raise WorkItemUnavailable(f"respuesta inesperada al leer jobs (HTTP {status})")
        jobs = []
        for item in jobs_raw:
            if item.get("conclusion") not in ("failure", "timed_out", "startup_failure"):
                continue
            code, trace = self.call("GET", f"/actions/jobs/{int(item['id'])}/logs")
            text = trace if code == 200 and isinstance(trace, str) else ""
            jobs.append(CiJob(id=str(item["id"]), name=str(item.get("name") or ""), stage=str(item.get("name") or ""),
                              status="failed", log=redact(text[-MAX_LOG_CHARS:])[0]))
        return jobs

    def retry_pipeline(self, pipeline_id: str) -> Pipeline:
        status, _ = self.call("POST", f"/actions/runs/{int(pipeline_id)}/rerun-failed-jobs")
        if status not in (200, 201, 202):
            raise WorkItemUnavailable(f"no se pudo reintentar el run (HTTP {status})")
        status, body = self.call("GET", f"/actions/runs/{int(pipeline_id)}")
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"respuesta inesperada al leer el run (HTTP {status})")
        return _run(body)
