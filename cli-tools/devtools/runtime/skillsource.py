from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Protocol

from devtools.runtime.errors import DevkitRuntimeError, PolicyViolation, ValidationError

SCHEMA_VERSION = 1
DEFAULT_ALLOWED_ORIGINS = ("github.com/android/skills", "developer.android.com")
HTTP_TIMEOUT_SECONDS = 20
MAX_BLOB_BYTES = 200_000
MAX_MATERIALIZED_FILES = 300
_ORIGIN_RE = re.compile(r"^github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")
_SCRIPT_SUFFIXES = (".sh", ".py", ".js", ".ts", ".rb", ".ps1", ".bat", ".kts", ".gradle")
_DOC_SUFFIXES = (".md", ".txt", ".yaml", ".yml", ".json")


class SkillSourceUnavailable(DevkitRuntimeError):
    pass


@dataclass(frozen=True)
class SkillSnapshot:
    origin: str
    tag: str | None
    commit_sha: str | None
    content_hash: str
    source: str  # web | local-fallback
    version_known: bool
    files: tuple[tuple[str, str], ...]  # (ruta, sha del blob)
    scripts: tuple[str, ...]

    def to_json(self) -> dict[str, Any]:
        return {
            "origin": self.origin, "tag": self.tag, "commit_sha": self.commit_sha,
            "content_hash": self.content_hash, "source": self.source, "version_known": self.version_known,
            "file_count": len(self.files), "scripts": list(self.scripts),
        }


class SkillSourcePort(Protocol):
    def resolve(self, origin: str) -> SkillSnapshot: ...


def check_origin(origin: str, allowed: tuple[str, ...]) -> None:
    if origin not in allowed:
        raise PolicyViolation(
            f"origen de skills no permitido: {origin!r}. Permitidos: {', '.join(allowed)}. "
            "Ampliar la lista requiere cambiarla en la política del proyecto y revisarla")


def is_script(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return "scripts" in parts[:-1] or path.endswith(_SCRIPT_SUFFIXES)


def _content_hash(files: list[tuple[str, str]]) -> str:
    digest = hashlib.sha256()
    for path, blob in sorted(files):
        digest.update(f"{path}\0{blob}\n".encode())
    return "sha256:" + digest.hexdigest()


Transport = Callable[[str], Any]


def _http_json(url: str) -> Any:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "devtools"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310 - host fijo
            return json.loads(response.read(8_000_000))
    except urllib.error.HTTPError as exc:
        hint = " (límite de peticiones: exporta GITHUB_TOKEN)" if exc.code in (403, 429) else ""
        raise SkillSourceUnavailable(f"no se pudo consultar {url.split('?')[0]}: HTTP {exc.code}{hint}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise SkillSourceUnavailable(f"no se pudo consultar {url.split('?')[0]}: {type(exc).__name__}") from exc


class GitHubSkillSource:
    """Resuelve la última release oficial con tag y SHA; el contenido se identifica por el árbol git."""

    api = "https://api.github.com"

    def __init__(self, allowed: tuple[str, ...] = DEFAULT_ALLOWED_ORIGINS, transport: Transport | None = None) -> None:
        self.allowed = allowed
        self._get = transport or _http_json

    @staticmethod
    def _repo(origin: str) -> tuple[str, str]:
        match = _ORIGIN_RE.match(origin)
        if not match:
            raise SkillSourceUnavailable(f"el origen {origin!r} no tiene adaptador (solo github.com/<owner>/<repo>)")
        return match.group(1), match.group(2)

    def resolve(self, origin: str, ref: str | None = None) -> SkillSnapshot:
        check_origin(origin, self.allowed)
        owner, repo = self._repo(origin)
        base = f"{self.api}/repos/{owner}/{repo}"
        tag = ref
        if tag is None:
            release = self._get(f"{base}/releases/latest")
            tag = release.get("tag_name") if isinstance(release, dict) else None
        if not isinstance(tag, str) or not tag:
            raise SkillSourceUnavailable(f"{origin} no publica releases; indica una versión con --ref")
        commit = self._get(f"{base}/commits/{tag}")
        sha = commit.get("sha") if isinstance(commit, dict) else None
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise SkillSourceUnavailable(f"no se pudo resolver el commit de {origin}@{tag}")
        tree = self._get(f"{base}/git/trees/{sha}?recursive=1")
        entries = tree.get("tree") if isinstance(tree, dict) else None
        if not isinstance(entries, list):
            raise SkillSourceUnavailable(f"árbol de {origin}@{tag} no disponible")
        files = [(e["path"], e["sha"]) for e in entries if isinstance(e, dict) and e.get("type") == "blob"]
        return SkillSnapshot(
            origin=origin, tag=tag, commit_sha=sha, content_hash=_content_hash(files), source="web",
            version_known=True, files=tuple(sorted(files)), scripts=tuple(sorted(p for p, _ in files if is_script(p))))

    def materialize(self, snapshot: SkillSnapshot, target: Path) -> list[str]:
        """Descarga solo documentación (nunca scripts) a la caché del run. Devuelve las rutas escritas."""
        owner, repo = self._repo(snapshot.origin)
        written: list[str] = []
        for path, blob in snapshot.files:
            if len(written) >= MAX_MATERIALIZED_FILES:
                break
            if is_script(path) or not path.endswith(_DOC_SUFFIXES) or ".." in PurePosixPath(path).parts:
                continue
            data = self._get(f"{self.api}/repos/{owner}/{repo}/git/blobs/{blob}")
            if not isinstance(data, dict) or data.get("encoding") != "base64":
                continue
            raw = base64.b64decode(data.get("content", ""))
            if len(raw) > MAX_BLOB_BYTES:
                continue
            destination = target / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(raw)
            written.append(path)
        return written


class LocalFallbackSource:
    """Copia instalada: solo sirve sin conexión y queda marcada como versión desconocida (ADR-011)."""

    def __init__(self, roots: tuple[Path, ...], skill_names: tuple[str, ...] = ()) -> None:
        self.roots = roots
        self.skill_names = skill_names

    def resolve(self, origin: str) -> SkillSnapshot:
        files: list[tuple[str, str]] = []
        for root in self.roots:
            if not root.is_dir():
                continue
            for skill_file in root.rglob("SKILL.md"):
                folder = skill_file.parent
                if self.skill_names and folder.name not in self.skill_names:
                    continue
                for path in sorted(p for p in folder.rglob("*") if p.is_file()):
                    rel = f"{folder.name}/{path.relative_to(folder).as_posix()}"
                    files.append((rel, hashlib.sha1(path.read_bytes()).hexdigest()))  # noqa: S324 - identificador, no seguridad
        if not files:
            raise SkillSourceUnavailable("sin conexión y sin copia local de los skills")
        return SkillSnapshot(origin, None, None, _content_hash(files), "local-fallback", False, tuple(sorted(files)),
                             tuple(sorted(p for p, _ in files if is_script(p))))


def lock_path(run_dir: Path) -> Path:
    return run_dir / "skills-lock.json"


def load_lock(run_dir: Path) -> dict[str, Any] | None:
    path = lock_path(run_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError([f"{path.name} corrupto: {exc}"]) from exc
    return data if isinstance(data, dict) else None


def diff_snapshots(previous: dict[str, Any] | None, current: SkillSnapshot) -> dict[str, Any]:
    """Qué cambió respecto al lock. Scripts nuevos o modificados exigen revisión humana antes de usarlos (03 §2.10)."""
    if previous is None:
        return {"changed": True, "new_scripts": list(current.scripts), "requires_review": bool(current.scripts)}
    old_scripts = set(previous.get("scripts", []))
    new_scripts = sorted(set(current.scripts) - old_scripts)
    changed = previous.get("content_hash") != current.content_hash
    return {"changed": changed, "new_scripts": new_scripts, "requires_review": bool(new_scripts),
            "from": {"tag": previous.get("tag"), "commit_sha": previous.get("commit_sha")},
            "to": {"tag": current.tag, "commit_sha": current.commit_sha}}


def resolve_for_run(run_dir: Path, origin: str, primary: SkillSourcePort, fallback: SkillSourcePort | None,
                    allowed: tuple[str, ...], refresh: bool = False) -> dict[str, Any]:
    """Un run conserva su versión (reproducible); `refresh` la actualiza y registra qué cambió."""
    check_origin(origin, allowed)
    lock = load_lock(run_dir)
    existing = (lock or {}).get("skills", {}).get(origin)
    if existing and not refresh:
        return {"snapshot": existing, "diff": {"changed": False, "new_scripts": [], "requires_review": False},
                "reused": True}
    try:
        snapshot = primary.resolve(origin)
    except SkillSourceUnavailable:
        if fallback is None:
            raise
        snapshot = fallback.resolve(origin)
    entry = snapshot.to_json()
    diff = diff_snapshots(existing, snapshot)
    if diff["requires_review"]:
        entry["pending_review"] = diff["new_scripts"]
    skills = dict((lock or {}).get("skills", {}))
    skills[origin] = entry
    run_dir.mkdir(parents=True, exist_ok=True)
    path = lock_path(run_dir)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"schema_version": SCHEMA_VERSION, "skills": skills}, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return {"snapshot": entry, "diff": diff, "reused": False}
