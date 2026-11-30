from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

import yaml

from devtools.runtime.errors import DevkitRuntimeError, ValidationError
from devtools.runtime.redact import find_secrets

HTTP_TIMEOUT_SECONDS = 15
MAX_RESPONSE_BYTES = 1_000_000
_AC_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*(criterios? de aceptaci[oó]n|acceptance criteria)\b", re.IGNORECASE)
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s")
_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s*)?(.+?)\s*$")
_ID_RE = re.compile(r"^(?:US-)?#?(\d+)$", re.IGNORECASE)
_BRANCH_ID_RE = re.compile(r"(?:^|[/_-])(?:us-?)?(\d{1,7})(?=$|[-_/])", re.IGNORECASE)
_TOKEN_REF_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")


class WorkItemUnavailable(DevkitRuntimeError):
    """Faltan credenciales, entorno o acceso: el step queda BLOCKED con una acción humana concreta."""


@dataclass(frozen=True)
class WorkItem:
    id: str
    title: str
    description: str
    acceptance_criteria: list[dict[str, str]]
    updated_at: str
    url: str
    state: str
    labels: list[str] = field(default_factory=list)

    @property
    def content_hash(self) -> str:
        canonical = json.dumps(
            {"title": self.title, "description": self.description, "ac": self.acceptance_criteria},
            sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["content_hash"] = self.content_hash
        return data


class WorkItemPort(Protocol):
    def fetch(self, work_item_id: str) -> WorkItem: ...


def parse_acceptance_criteria(markdown: str) -> list[dict[str, str]]:
    """Extrae los criterios de la sección «Criterios de aceptación»; lista vacía si no hay sección o ítems."""
    criteria: list[dict[str, str]] = []
    inside = False
    for line in markdown.splitlines():
        if _AC_HEADING_RE.match(line):
            inside = True
            continue
        if inside and _HEADING_RE.match(line):
            break
        match = _ITEM_RE.match(line) if inside else None
        if match:
            criteria.append({"id": f"AC-{len(criteria) + 1}", "text": match.group(1)})
        elif inside and criteria and line[:1].isspace() and line.strip():
            criteria[-1]["text"] += f" {line.strip()}"
    return criteria


def resolve_work_item_id(explicit: str | None, branch: str | None, configured: str | None = None) -> tuple[str, str]:
    """Devuelve (iid, origen); el ID explícito/configurado prevalece sobre la clave numérica de rama."""
    candidates: dict[str, str] = {}
    for source, raw in (("argumento", explicit), ("configuración", configured)):
        if raw:
            match = _ID_RE.match(raw.strip())
            if not match:
                raise ValidationError([f"identificador de US no válido en {source}: {raw!r} (usa US-123, #123 o 123)"])
            candidates[source] = match.group(1)
    if branch and not candidates:
        ids = {m.group(1) for m in _BRANCH_ID_RE.finditer(branch)}
        if len(ids) > 1:
            raise ValidationError([f"la rama {branch!r} contiene varios números ({', '.join(sorted(ids))}); indica la US"])
        if ids:
            candidates["rama"] = ids.pop()
    if not candidates:
        raise ValidationError(["no se pudo determinar la US: indica --id, usa una rama feature/us-<n>-... o configúrala"])
    if len(set(candidates.values())) > 1:
        detail = ", ".join(f"{src}={val}" for src, val in candidates.items())
        raise ValidationError([f"fuentes de US en conflicto ({detail}); indica cuál es la correcta"])
    source = next(iter(candidates))
    return next(iter(candidates.values())), source


@dataclass(frozen=True)
class GitLabConfig:
    base_url: str
    project: str
    token_ref: str
    token_env_file: str | None = None


def load_gitlab_config(project_dir: Path, env: str) -> GitLabConfig:
    """Lee `.devkit/environments/<env>.yaml`; el token solo se referencia por nombre de variable."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", env):
        raise ValidationError([f"entorno no válido: {env!r}"])
    path = Path(project_dir) / ".devkit" / "environments" / f"{env}.yaml"
    if not path.is_file():
        raise WorkItemUnavailable(
            f"falta {path.relative_to(project_dir)}: crea el fichero con gitlab.url, gitlab.project y "
            "gitlab.token_ref (nombre de la variable de entorno con el token)")
    text = path.read_text(encoding="utf-8")
    if find_secrets(text):
        raise ValidationError([f"{path.name} contiene un posible secreto; usa token_ref con el nombre de una variable"])
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ValidationError([f"{path.name} no es YAML válido: {exc}"]) from exc
    provider = str(data.get("provider", "gitlab")).strip().lower() if isinstance(data, dict) else "gitlab"
    if provider == "github":
        raise WorkItemUnavailable("provider 'github' pendiente de implementar; de momento solo 'gitlab'")
    if provider != "gitlab":
        raise ValidationError([f"{path.name}: provider '{provider}' no soportado (gitlab; github pendiente)"])
    section = data.get("gitlab") if isinstance(data, dict) else None
    if not isinstance(section, dict):
        raise ValidationError([f"{path.name}: falta la sección gitlab"])
    problems: list[str] = []
    url, project, ref = (str(section.get(k, "")).strip() for k in ("url", "project", "token_ref"))
    token_env_file = section.get("token_env_file")
    if token_env_file is not None and (
        not isinstance(token_env_file, str)
        or not token_env_file.strip()
        or Path(token_env_file).is_absolute()
        or ".." in Path(token_env_file).parts
    ):
        problems.append("gitlab.token_env_file: ruta relativa dentro del proyecto")
        token_env_file = None
    parsed = urllib.parse.urlparse(url)
    local = parsed.hostname in ("localhost", "127.0.0.1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local) or not parsed.hostname:
        problems.append("gitlab.url: debe ser https://… (http solo para localhost)")
    if not project:
        problems.append("gitlab.project: obligatorio (id numérico o ruta grupo/proyecto)")
    if not _TOKEN_REF_RE.match(ref):
        problems.append("gitlab.token_ref: nombre de variable en MAYÚSCULAS, no el valor del token")
    if problems:
        raise ValidationError(problems)
    return GitLabConfig(url.rstrip("/"), project, ref, token_env_file.strip() if token_env_file else None)


def load_provider_environment(project_dir: Path, config: GitLabConfig,
                              environ: dict[str, str]) -> dict[str, str]:
    """Añade al entorno solo `token_ref` desde `token_env_file`; nunca expone el contenido del fichero."""
    if config.token_ref in environ:
        return environ
    if not config.token_env_file:
        return environ
    path = (Path(project_dir) / config.token_env_file).resolve()
    try:
        path.relative_to(Path(project_dir).resolve())
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        raise WorkItemUnavailable(
            f"no se pudo leer el fichero configurado para el token ({config.token_env_file})"
        ) from exc
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[7:].lstrip()
        name, separator, value = stripped.partition("=")
        if name.strip() != config.token_ref or not separator:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if value:
            return {**environ, config.token_ref: value}
    raise WorkItemUnavailable(
        f"el fichero configurado ({config.token_env_file}) no contiene la variable {config.token_ref}"
    )


Transport = Callable[[str, dict[str, str]], tuple[int, Any]]


def _urllib_transport(url: str, headers: dict[str, str]) -> tuple[int, Any]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310 - esquema validado
            return response.status, json.loads(response.read(MAX_RESPONSE_BYTES))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise WorkItemUnavailable(f"no se pudo contactar con GitLab: {type(exc).__name__}") from exc


class GitLabIssuesAdapter:
    """Lectura de Issues de GitLab (ADR-003). Solo GET: no cambia estado ni escribe comentarios."""

    def __init__(self, config: GitLabConfig, environ: dict[str, str], transport: Transport | None = None) -> None:
        self.config = config
        self._token = environ.get(config.token_ref, "")
        self._transport = transport or _urllib_transport

    def fetch(self, work_item_id: str) -> WorkItem:
        if not self._token:
            raise WorkItemUnavailable(
                f"falta la variable de entorno {self.config.token_ref}: expórtala con un token de solo lectura "
                "(read_api) y repite el step")
        project = urllib.parse.quote(self.config.project, safe="")
        url = f"{self.config.base_url}/api/v4/projects/{project}/issues/{int(work_item_id)}"
        status, body = self._transport(url, {"PRIVATE-TOKEN": self._token, "Accept": "application/json"})
        if status in (401, 403):
            raise WorkItemUnavailable(f"GitLab rechazó el token {self.config.token_ref} (HTTP {status}); revisa su alcance")
        if status == 404:
            raise WorkItemUnavailable(f"la US {work_item_id} no existe o el token no tiene acceso al proyecto")
        if status != 200 or not isinstance(body, dict):
            raise WorkItemUnavailable(f"respuesta inesperada de GitLab (HTTP {status})")
        description = str(body.get("description") or "")
        return WorkItem(
            id=str(body.get("iid", work_item_id)),
            title=str(body.get("title") or ""),
            description=description,
            acceptance_criteria=parse_acceptance_criteria(description),
            updated_at=str(body.get("updated_at") or ""),
            url=str(body.get("web_url") or ""),
            state=str(body.get("state") or ""),
            labels=[str(label) for label in body.get("labels") or []],
        )


_FRONT_MATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)(.*)", re.DOTALL)


class ManualWorkItemAdapter:
    """US aportada a mano (Taiga, Jira, Azure Boards…): fichero Markdown con front matter YAML.

    Obligatorios: `id`, `title`, `source` y `validated_by` (persona que confirma que la US es la vigente).
    Opcionales: `url`, `state`, `updated_at`, `labels`. Los criterios se parsean del cuerpo.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def fetch(self, work_item_id: str | None = None) -> WorkItem:
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise WorkItemUnavailable(f"no se pudo leer el work item manual ({self.path}): {exc.strerror}") from exc
        match = _FRONT_MATTER_RE.match(text)
        if not match:
            raise ValidationError([f"{self.path.name}: falta el front matter YAML (--- … ---)"])
        try:
            meta = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError as exc:
            raise ValidationError([f"{self.path.name}: front matter no válido: {exc}"]) from exc
        if not isinstance(meta, dict):
            raise ValidationError([f"{self.path.name}: el front matter debe ser un mapa"])
        problems = [f"{self.path.name}: falta '{key}' en el front matter"
                    for key in ("id", "title", "source", "validated_by") if not str(meta.get(key) or "").strip()]
        if problems:
            raise ValidationError(problems)
        raw_id = str(meta["id"]).strip()
        id_match = _ID_RE.match(raw_id)
        iid = id_match.group(1) if id_match else raw_id
        if work_item_id and work_item_id != iid:
            raise ValidationError([f"el work item manual es {iid!r} pero se pidió {work_item_id!r}"])
        body = match.group(2)
        labels = meta.get("labels") or []
        return WorkItem(
            id=iid,
            title=str(meta["title"]).strip(),
            description=body.strip(),
            acceptance_criteria=parse_acceptance_criteria(body),
            updated_at=str(meta.get("updated_at") or ""),
            url=str(meta.get("url") or ""),
            state=str(meta.get("state") or "manual"),
            labels=[str(label) for label in labels] if isinstance(labels, list) else [],
        )

    def provenance(self) -> dict[str, str]:
        """Origen y validador declarados, para dejarlos en la evidencia del gate."""
        match = _FRONT_MATTER_RE.match(self.path.read_text(encoding="utf-8"))
        meta = yaml.safe_load(match.group(1)) if match else {}
        return {"source": str(meta.get("source", "")), "validated_by": str(meta.get("validated_by", ""))}


def check_stale(previous: dict[str, Any] | None, current: WorkItem) -> dict[str, Any]:
    """Compara con la versión con la que se aprobó el plan. Cambia `updated_at` o el hash → plan `stale`."""
    if not previous:
        return {"stale": False, "reasons": []}
    reasons = []
    if previous.get("content_hash") != current.content_hash:
        reasons.append("el contenido (título, descripción o criterios) cambió")
    if previous.get("updated_at") != current.updated_at:
        reasons.append("updated_at distinto")
    return {"stale": bool(reasons), "reasons": reasons}
