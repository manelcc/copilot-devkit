"""Adaptadores GitLab de SCM y CI (WP-06.3 y 06.4). El token solo viaja en la cabecera y nunca se imprime."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from devtools.runtime.errors import DevkitRuntimeError, PolicyViolation
from devtools.runtime.ports import CiJob, ChangeRequest, Pipeline
from devtools.runtime.redact import redact
from devtools.runtime.workitem import GitLabConfig, WorkItemUnavailable

HTTP_TIMEOUT_SECONDS = 20
MAX_RESPONSE_BYTES = 2_000_000
MAX_LOG_CHARS = 8000
DRAFT_PREFIX = "Draft: "

# (método, url, cabeceras, cuerpo JSON) -> (estado HTTP, cuerpo JSON o texto)
HttpTransport = Callable[[str, str, dict[str, str], dict[str, Any] | None], tuple[int, Any]]


class RateLimited(DevkitRuntimeError):
    """HTTP 429: reintentar más tarde sin insistir."""


def urllib_http(method: str, url: str, headers: dict[str, str], body: dict[str, Any] | None) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={**headers, "Content-Type": "application/json"},
                                     method=method)
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310 - esquema validado
            raw = response.read(MAX_RESPONSE_BYTES)
            try:
                return response.status, json.loads(raw)
            except json.JSONDecodeError:
                return response.status, raw.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise WorkItemUnavailable(f"no se pudo contactar con GitLab: {type(exc).__name__}") from exc


class _Client:
    def __init__(self, config: GitLabConfig, environ: dict[str, str], transport: HttpTransport | None) -> None:
        self.config = config
        self._token = environ.get(config.token_ref, "")
        self._transport = transport or urllib_http
        self._project = urllib.parse.quote(config.project, safe="")

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        if not self._token:
            raise WorkItemUnavailable(
                f"falta la variable de entorno {self.config.token_ref}: expórtala con un token con alcance api")
        url = f"{self.config.base_url}/api/v4/projects/{self._project}{path}"
        status, payload = self._transport(method, url, {"PRIVATE-TOKEN": self._token, "Accept": "application/json"}, body)
        if status in (401, 403):
            raise WorkItemUnavailable(f"GitLab rechazó el token {self.config.token_ref} (HTTP {status}); revisa su alcance")
        if status == 429:
            raise RateLimited("GitLab limitó las peticiones (HTTP 429): espera y repite")
        return status, payload


def _mr(body: dict[str, Any]) -> ChangeRequest:
    title = str(body.get("title") or "")
    return ChangeRequest(
        id=str(body.get("iid", "")), url=str(body.get("web_url") or ""),
        source_branch=str(body.get("source_branch") or ""), target_branch=str(body.get("target_branch") or ""),
        draft=bool(body.get("draft") or body.get("work_in_progress") or title.lower().startswith("draft:")),
        state="merged" if body.get("state") == "merged" or body.get("merged_at") else
        str(body.get("state") or ""), head_sha=str(body.get("sha") or ""))


def _ready_title(title: str) -> str:
    return title[6:].lstrip() if title.lower().startswith("draft:") else title


class GitLabScm(_Client):
    """MR de GitLab. El merge se ejecuta solo tras aprobación y se verifica leyendo la MR."""

    def find_change_request(self, source_branch: str) -> ChangeRequest | None:
        query = urllib.parse.urlencode({"source_branch": source_branch, "state": "opened"})
        status, body = self.call("GET", f"/merge_requests?{query}")
        if status != 200 or not isinstance(body, list):
            raise WorkItemUnavailable(f"respuesta inesperada al buscar la MR (HTTP {status})")
        return _mr(body[0]) if body else None

    def create_change_request(self, source_branch: str, target_branch: str, title: str, description: str,
                              draft: bool = True) -> ChangeRequest:
        existing = self.find_change_request(source_branch)
        if existing is not None:
            return existing
        full_title = title if not draft or title.lower().startswith("draft:") else DRAFT_PREFIX + title
        status, body = self.call("POST", "/merge_requests", {
            "source_branch": source_branch, "target_branch": target_branch, "title": full_title,
            "description": redact(description)[0], "remove_source_branch": True})
        if status == 409:
            found = self.find_change_request(source_branch)
            if found is not None:
                return found
        if status not in (200, 201) or not isinstance(body, dict):
            raise WorkItemUnavailable(f"no se pudo crear la MR (HTTP {status})")
        return _mr(body)

    def get_change_request(self, change_request_id: str) -> ChangeRequest:
        status, body = self.call("GET", f"/merge_requests/{int(change_request_id)}")
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"no se pudo leer la MR !{change_request_id} (HTTP {status})")
        return _mr(body)

    def merge_change_request(self, change_request_id: str, expected_head_sha: str) -> ChangeRequest:
        current = self.get_change_request(change_request_id)
        if current.state == "merged":
            return current
        if current.state != "opened":
            raise WorkItemUnavailable(f"la MR !{change_request_id} no está abierta (estado: {current.state})")
        if current.head_sha != expected_head_sha:
            raise WorkItemUnavailable(
                f"la rama origen de la MR !{change_request_id} cambió desde la aprobación; "
                "vuelve a verificar CI y solicita aprobación de nuevo"
            )
        if current.draft:
            title_status, body = self.call(
                "PUT", f"/merge_requests/{int(change_request_id)}",
                {"title": _ready_title(self._merge_request_title(change_request_id))},
            )
            if title_status != 200 or not isinstance(body, dict):
                raise WorkItemUnavailable(f"no se pudo marcar como lista para fusionar la MR !{change_request_id}")
            current = _mr(body)
        status, _ = self.call(
            "PUT", f"/merge_requests/{int(change_request_id)}/merge", {"sha": expected_head_sha}
        )
        if status not in (200, 201):
            raise WorkItemUnavailable(f"GitLab no pudo fusionar la MR !{change_request_id} (HTTP {status})")
        merged = self.get_change_request(change_request_id)
        if merged.state != "merged":
            raise WorkItemUnavailable(
                f"GitLab no confirmó la fusión de la MR !{change_request_id} (estado: {merged.state})"
            )
        return merged

    def _merge_request_title(self, change_request_id: str) -> str:
        status, body = self.call("GET", f"/merge_requests/{int(change_request_id)}")
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"no se pudo leer el título de la MR !{change_request_id}")
        return str(body.get("title") or "")

    def update_description(self, change_request_id: str, description: str) -> ChangeRequest:
        status, body = self.call("PUT", f"/merge_requests/{int(change_request_id)}",
                                 {"description": redact(description)[0]})
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"no se pudo actualizar la MR (HTTP {status})")
        return _mr(body)

    def remote_head(self, branch: str) -> str | None:
        status, body = self.call("GET", f"/repository/branches/{urllib.parse.quote(branch, safe='')}")
        if status == 404:
            return None
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"respuesta inesperada al leer la rama (HTTP {status})")
        return str((body.get("commit") or {}).get("id") or "") or None

    def protection(self, branch: str) -> dict[str, Any]:
        status, body = self.call("GET", f"/protected_branches/{urllib.parse.quote(branch, safe='')}")
        return {"protected": status == 200, "known": status in (200, 404)}


def _pipeline(body: dict[str, Any]) -> Pipeline:
    status = str(body.get("status") or "unknown")
    simple = {"created": "pending", "waiting_for_resource": "pending", "preparing": "pending",
              "scheduled": "pending", "manual": "pending"}
    return Pipeline(id=str(body.get("id", "")), sha=str(body.get("sha") or ""),
                    status=simple.get(status, status), url=str(body.get("web_url") or ""))


class GitLabCi(_Client):
    def pipeline_for_sha(self, branch: str, sha: str) -> Pipeline | None:
        query = urllib.parse.urlencode({"sha": sha, "ref": branch, "order_by": "id", "sort": "desc"})
        status, body = self.call("GET", f"/pipelines?{query}")
        if status != 200 or not isinstance(body, list):
            raise WorkItemUnavailable(f"respuesta inesperada al leer pipelines (HTTP {status})")
        matching = [b for b in body if str(b.get("sha")) == sha]
        return _pipeline(matching[0]) if matching else None

    def failed_jobs(self, pipeline_id: str) -> list[CiJob]:
        status, body = self.call("GET", f"/pipelines/{int(pipeline_id)}/jobs?scope[]=failed")
        if status != 200 or not isinstance(body, list):
            raise WorkItemUnavailable(f"respuesta inesperada al leer jobs (HTTP {status})")
        jobs = []
        for item in body:
            code, trace = self.call("GET", f"/jobs/{int(item['id'])}/trace")
            text = trace if code == 200 and isinstance(trace, str) else ""
            jobs.append(CiJob(id=str(item["id"]), name=str(item.get("name") or ""), stage=str(item.get("stage") or ""),
                              status=str(item.get("status") or "failed"),
                              log=redact(text[-MAX_LOG_CHARS:])[0]))
        return jobs

    def retry_pipeline(self, pipeline_id: str) -> Pipeline:
        status, body = self.call("POST", f"/pipelines/{int(pipeline_id)}/retry")
        if status == 409:
            raise PolicyViolation("GitLab devolvió 409: el pipeline no se puede reintentar ahora")
        if status not in (200, 201) or not isinstance(body, dict):
            raise WorkItemUnavailable(f"no se pudo reintentar el pipeline (HTTP {status})")
        return _pipeline(body)
