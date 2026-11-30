from __future__ import annotations

import re
import subprocess
import unicodedata
from pathlib import Path

from .errors import ValidationError
from .git import GitPort

MAX_SLUG = 40
_USER_STORY_KEY_RE = re.compile(
    r"^US-(?:\d+[A-Za-z]?(?:-[A-Za-z0-9]+)*|"
    r"(?=[A-Za-z0-9-]*\d)[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*)$",
    re.IGNORECASE,
)


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def feature_branch_name(user_story_key: str, slug: str = "") -> str:
    """Genera la rama desde la clave textual de la US, nunca desde el IID del tracker."""
    key = user_story_key.strip()
    if not _USER_STORY_KEY_RE.fullmatch(key):
        raise ValidationError([
            f"clave textual de US no válida: {user_story_key!r} (usa el identificador de la historia, p. ej. US-05)"
        ])
    ident = _slug(key)
    tail = _slug(slug)[:MAX_SLUG].strip("-")
    return f"feature/{ident}" + (f"-{tail}" if tail else "")


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def _validate_feature_branch(cwd: Path, user_story_key: str, slug: str, base: str, require_clean: bool) -> str:
    name = feature_branch_name(user_story_key, slug)
    port = GitPort(cwd)
    problems = []
    if not port.available():
        problems.append("no es un repositorio git")
    elif require_clean and port.is_dirty():
        problems.append("hay cambios sin confirmar: confírmalos o guárdalos antes de crear la rama")
    if _git(cwd, "check-ref-format", "--branch", name).returncode != 0:
        problems.append(f"nombre de rama no válido: {name}")
    if _git(cwd, "check-ref-format", "--branch", base).returncode != 0:
        problems.append(f"base no válida: {base!r}")
    if problems:
        raise ValidationError(problems)
    if _git(cwd, "rev-parse", "--verify", "-q", f"refs/heads/{base}").returncode != 0:
        raise ValidationError([f"la rama base '{base}' no existe en local"])
    if _git(cwd, "rev-parse", "--verify", "-q", f"refs/heads/{name}").returncode == 0:
        raise ValidationError([f"la rama '{name}' ya existe: usa --branch para trabajar en ella"])
    return name


def create_feature_branch(cwd: Path, user_story_key: str, slug: str, base: str) -> str:
    """Crea y activa la rama de la US desde `base` local. Sin red, sin borrar ni sobrescribir nada."""
    name = _validate_feature_branch(cwd, user_story_key, slug, base, require_clean=True)
    done = _git(cwd, "switch", "-c", name, base)
    if done.returncode != 0:
        raise ValidationError([f"no se pudo crear la rama: {done.stderr.strip()[:200]}"])
    return name


def create_feature_branch_ref(cwd: Path, user_story_key: str, slug: str, base: str) -> str:
    """Crea solo la referencia de rama, para runs aislados con el checkout principal modificado."""
    name = _validate_feature_branch(cwd, user_story_key, slug, base, require_clean=False)
    done = _git(cwd, "branch", name, base)
    if done.returncode != 0:
        raise ValidationError([f"no se pudo crear la rama: {done.stderr.strip()[:200]}"])
    return name


def discard_feature_branch_ref(cwd: Path, name: str) -> None:
    """Elimina una referencia recién creada sin cambiar el checkout actual."""
    done = _git(cwd, "branch", "-d", name)
    if done.returncode != 0:
        raise ValidationError([f"no se pudo deshacer la rama recién creada: {done.stderr.strip()[:200]}"])


def discard_branch(cwd: Path, name: str, previous: str) -> None:
    """Deshace una rama recién creada (solo si no tiene commits propios) tras un fallo posterior."""
    if _git(cwd, "switch", previous).returncode == 0:
        _git(cwd, "branch", "-d", name)
