"""Adaptador git local (WP-06.2): commits agrupados por unidad, push con guarda, sin --amend ni force."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from devtools.runtime.errors import PolicyViolation
from devtools.runtime.redact import scan_paths
from devtools.runtime.scope import CI_CONFIG_GLOBS, QUALITY_CONFIG_GLOBS, _exists_in_base, _matches
from devtools.runtime.workspace import _git, diff_hash, run_git

QUALITY_REPORTS_DIR = "docs/quality/"
QUALITY_REPORTS_UNIT = "quality-reports"
PROTECTED_BRANCHES = ("main", "master", "develop")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,120}$")
_BINARY_EXT = (".jar", ".aar", ".apk", ".ipa", ".keystore", ".jks", ".p12", ".so", ".dylib", ".class", ".zip")
_IDENT = ("-c", "user.name=devtools", "-c", "user.email=devtools@localhost")


def _commit_ident(cwd: Path) -> tuple[str, ...]:
    """Usa la identidad git configurada; `devtools` solo como respaldo."""
    name = _git(cwd, "config", "user.name").stdout.strip()
    email = _git(cwd, "config", "user.email").stdout.strip()
    return () if name and email else _IDENT


def _porcelain_files(cwd: Path) -> list[str]:
    files = []
    for line in run_git(cwd, "status", "--porcelain", "-uall").splitlines():
        name = line[3:].split(" -> ")[-1].strip().strip('"')
        if name and not name.startswith(".devkit/"):
            files.append(name)
    return sorted(set(files))


def plan_commits(cwd: Path, units: list[dict[str, Any]]) -> dict[str, Any]:
    """Agrupa los cambios pendientes por unidad; lo que no pertenece a ninguna unidad es inesperado."""
    pending = _porcelain_files(cwd)
    groups, claimed = [], set()
    for unit in units:
        files = [f for f in pending if f in set(unit.get("files", [])) | set(unit.get("tests", [])) and f not in claimed]
        if files:
            claimed.update(files)
            groups.append({"unit": unit["id"], "title": unit.get("title", ""), "ac_refs": unit.get("ac_refs", []),
                           "files": files})
    rest = [f for f in pending if f not in claimed]
    reports = [f for f in rest if f.startswith(QUALITY_REPORTS_DIR)]
    if reports:
        groups.append({"unit": QUALITY_REPORTS_UNIT, "title": "informes de auditoría de calidad", "ac_refs": [],
                       "files": reports})
    return {"groups": groups, "unexpected": [f for f in rest if f not in reports]}


def _is_additive_ci_change(cwd: Path, name: str) -> bool:
    """Un fichero de CI existente al que solo se añaden líneas no relaja ningún gate."""
    if not _matches(name, CI_CONFIG_GLOBS):
        return False
    stat = run_git(cwd, "diff", "--numstat", "HEAD", "--", name).split()
    return len(stat) >= 2 and stat[1] == "0"


def precheck_files(cwd: Path, files: list[str]) -> list[dict[str, str]]:
    """Secretos, binarios y configuración de CI/calidad: bloquean el commit."""
    problems = [{"file": f, "rule": "binary"} for f in files if f.lower().endswith(_BINARY_EXT)]
    problems += [{"file": f, "rule": "quality_or_ci_config"} for f in files
                 if _matches(f, QUALITY_CONFIG_GLOBS) and _exists_in_base(cwd, "HEAD", f)
                 and not _is_additive_ci_change(cwd, f)]
    report = scan_paths(cwd, files)
    problems += [{"file": f, "rule": f"secret:{finding.kind}"} for f, finding in report.findings]
    return problems


def commit_group(cwd: Path, group: dict[str, Any], message: str) -> dict[str, str]:
    problems = precheck_files(cwd, group["files"])
    if problems:
        raise PolicyViolation(f"commit bloqueado: {problems}")
    run_git(cwd, "add", "--", *group["files"])
    staged = run_git(cwd, "diff", "--cached", "--name-only").split()
    if not staged:
        raise PolicyViolation("nada que confirmar para este grupo")
    done = _git(cwd, *_commit_ident(cwd), "commit", "-q", "-m", message)
    if done.returncode != 0:
        raise PolicyViolation(f"git commit falló: {done.stderr.strip()[:200]}")
    sha = run_git(cwd, "rev-parse", "HEAD").strip()
    return {"sha": sha, "diff_hash": diff_hash(cwd, f"{sha}~1", group["files"])}


def remote_head(cwd: Path, remote: str, branch: str) -> str | None:
    out = run_git(cwd, "ls-remote", "--heads", remote, branch).split()
    return out[0] if out else None


def push(cwd: Path, remote: str, branch: str, expected_remote_head: str | None) -> dict[str, Any]:
    """Push sin force. Si el remoto ya tiene nuestro HEAD no hace nada; si cambió, no sobrescribe."""
    if not _BRANCH_RE.match(branch) or ".." in branch:
        raise PolicyViolation(f"rama no válida: {branch!r}")
    if branch in PROTECTED_BRANCHES:
        raise PolicyViolation(f"no se hace push directo a la rama protegida {branch}")
    head = run_git(cwd, "rev-parse", "HEAD").strip()
    current = remote_head(cwd, remote, branch)
    if current == head:
        return {"pushed": False, "already": True, "sha": head}
    if current != expected_remote_head:
        raise PolicyViolation(
            f"el remoto cambió (esperado {expected_remote_head or 'rama inexistente'}, actual {current}): "
            "no se sobrescribe; reconcilia o replanifica")
    run_git(cwd, "push", "--set-upstream", remote, f"HEAD:refs/heads/{branch}")
    return {"pushed": True, "already": False, "sha": head}
