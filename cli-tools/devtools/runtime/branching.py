from __future__ import annotations

import re
import subprocess
import unicodedata
from pathlib import Path

from .errors import ValidationError
from .git import GitPort

MAX_SLUG = 40


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def feature_branch_name(work_item: str, slug: str = "") -> str:
    """`feature/us-<id>[-<slug>]` con partes saneadas; vacío en el id es un error."""
    ident = _slug(work_item)
    if not ident:
        raise ValidationError([f"identificador de US no válido: {work_item!r}"])
    ident = ident if ident.startswith("us-") else f"us-{ident}"
    tail = _slug(slug)[:MAX_SLUG].strip("-")
    return f"feature/{ident}" + (f"-{tail}" if tail else "")


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def create_feature_branch(cwd: Path, work_item: str, slug: str, base: str) -> str:
    """Crea y activa la rama de la US desde `base` local. Sin red, sin borrar ni sobrescribir nada."""
    name = feature_branch_name(work_item, slug)
    port = GitPort(cwd)
    problems = []
    if not port.available():
        problems.append("no es un repositorio git")
    elif port.is_dirty():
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
    done = _git(cwd, "switch", "-c", name, base)
    if done.returncode != 0:
        raise ValidationError([f"no se pudo crear la rama: {done.stderr.strip()[:200]}"])
    return name


def discard_branch(cwd: Path, name: str, previous: str) -> None:
    """Deshace una rama recién creada (solo si no tiene commits propios) tras un fallo posterior."""
    if _git(cwd, "switch", previous).returncode == 0:
        _git(cwd, "branch", "-d", name)
