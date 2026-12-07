"""Adaptador git local (WP-06.2): commits agrupados por unidad, push con guarda, sin --amend ni force."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from devtools.runtime.errors import PolicyViolation
from devtools.runtime.redact import scan_paths
from devtools.runtime.scope import (
    CI_CONFIG_GLOBS,
    QUALITY_CONFIG_GLOBS,
    _exists_in_base,
    _matches,
)
from devtools.runtime.workspace import (
    _git,
    _git_root,
    _run_git_bytes,
    diff_hash,
    run_git,
    run_git_paths_z,
)

QUALITY_REPORTS_DIR = "docs/quality/"
QUALITY_REPORTS_UNIT = "quality-reports"
GRADLE_WRAPPER_UNIT = "gradle-wrapper"
# Único binario admitido: el wrapper de Gradle, que permite compilar desde un clon limpio.
GRADLE_WRAPPER_FILES = (
    "gradle/wrapper/gradle-wrapper.jar", "gradle/wrapper/gradle-wrapper.properties", "gradlew", "gradlew.bat",
)
PROTECTED_BRANCHES = ("main", "master", "develop")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,120}$")
_BINARY_EXT = (".jar", ".aar", ".apk", ".ipa", ".keystore", ".jks", ".p12", ".so", ".dylib", ".class", ".zip")
_IDENT = ("-c", "user.name=devtools", "-c", "user.email=devtools@localhost")


def _commit_ident(cwd: Path) -> tuple[str, ...]:
    """Usa la identidad git configurada; `devtools` solo como respaldo."""
    name = _git(cwd, "config", "user.name").stdout.strip()
    email = _git(cwd, "config", "user.email").stdout.strip()
    return () if name and email else _IDENT


def _porcelain_entries(cwd: Path) -> list[tuple[str, str, str | None]]:
    records = iter(_run_git_bytes(cwd, "status", "--porcelain=v1", "--renames", "-z", "-uall").split(b"\0"))
    entries = []
    for record in records:
        if not record:
            continue
        if len(record) < 4 or record[2:3] != b" ":
            raise PolicyViolation("salida git status incompleta")
        status = record[:2].decode("ascii")
        name = os.fsdecode(record[3:])
        source = None
        if "R" in status or "C" in status:
            original = next(records, None)
            if not original:
                raise PolicyViolation("renombrado incompleto en git status")
            source = os.fsdecode(original)
        entries.append((status, name, source))
    return entries


def _pending_files(entries: list[tuple[str, str, str | None]]) -> list[str]:
    names = {name for _, name, _ in entries if not name.startswith(".devkit/")}
    names.update(source for status, _, source in entries
                 if "R" in status and source and not source.startswith(".devkit/"))
    return sorted(names)


def _porcelain_files(cwd: Path) -> list[str]:
    return _pending_files(_porcelain_entries(cwd))


def _claims(entries: set[str], path: str, literal_entries: set[str]) -> bool:
    """Una ruta existente prevalece sobre su interpretación como glob."""
    for entry in entries:
        if path == entry:
            return True
        if entry in literal_entries:
            continue
        if entry.endswith("/") and path.startswith(entry):
            return True
        if any(ch in entry for ch in "*?[") and _matches(path, [entry]):
            return True
    return False


def plan_commits(cwd: Path, units: list[dict[str, Any]]) -> dict[str, Any]:
    """Agrupa los cambios pendientes por unidad; lo que no pertenece a ninguna unidad es inesperado."""
    root = _git_root(cwd)
    entries_status = _porcelain_entries(root)
    pending = _pending_files(entries_status)
    pending_set = set(pending)
    groups, claimed = [], set()
    for unit in units:
        entries = set(unit.get("files", [])) | set(unit.get("tests", []))
        literal_entries = {entry for entry in entries if entry in pending_set
                           or (not entry.endswith("/") and os.path.lexists(root / entry))}
        files = [f for f in pending if f not in claimed and _claims(entries, f, literal_entries)]
        if files:
            claimed.update(files)
            groups.append({"unit": unit["id"], "title": unit.get("title", ""), "ac_refs": unit.get("ac_refs", []),
                           "files": files})
    # Un renombrado sin otra unidad propietaria incluye su origen en el grupo del destino.
    for status, name, source in entries_status:
        if ("R" not in status or not source or name not in claimed or source in claimed
                or source not in pending_set or os.path.lexists(root / source)
                or source in GRADLE_WRAPPER_FILES or source.startswith(QUALITY_REPORTS_DIR)):
            continue
        group = next(group for group in groups if name in group["files"])
        group["files"].append(source)
        group["files"].sort()
        claimed.add(source)
    rest = [f for f in pending if f not in claimed]
    wrapper = [f for f in rest if f in GRADLE_WRAPPER_FILES]
    if wrapper:
        groups.append({"unit": GRADLE_WRAPPER_UNIT, "title": "Gradle Wrapper para compilar desde un clon limpio",
                       "ac_refs": [], "files": wrapper})
    reports = [f for f in rest if f.startswith(QUALITY_REPORTS_DIR)]
    if reports:
        groups.append({"unit": QUALITY_REPORTS_UNIT, "title": "informes de auditoría de calidad", "ac_refs": [],
                       "files": reports})
    return {"groups": groups, "unexpected": [f for f in rest if f not in reports and f not in wrapper]}


def _is_additive_ci_change(cwd: Path, name: str) -> bool:
    """Un fichero de CI existente al que solo se añaden líneas no relaja ningún gate."""
    if not _matches(name, CI_CONFIG_GLOBS):
        return False
    output = _run_git_bytes(cwd, "--literal-pathspecs", "diff", "--numstat", "-z", "HEAD", "--", name)
    stat = output.split(b"\0", 1)[0].split(b"\t", 2)
    return len(stat) >= 2 and stat[1] == b"0"


def precheck_files(cwd: Path, files: list[str]) -> list[dict[str, str]]:
    """Secretos, binarios y configuración de CI/calidad: bloquean el commit."""
    problems = [{"file": f, "rule": "binary"} for f in files
                if f.lower().endswith(_BINARY_EXT) and f not in GRADLE_WRAPPER_FILES]
    problems += [{"file": f, "rule": "quality_or_ci_config"} for f in files
                 if _matches(f, QUALITY_CONFIG_GLOBS) and _exists_in_base(cwd, "HEAD", f)
                 and not _is_additive_ci_change(cwd, f)]
    report = scan_paths(cwd, files)
    problems += [{"file": f, "rule": f"secret:{finding.kind}"} for f, finding in report.findings]
    return problems


def _in_group(cwd: Path, path: str, files: list[str]) -> bool:
    for item in files:
        if not item:
            continue
        if item in (".", "./") or path == item.rstrip("/"):
            return True
        selected = cwd / item
        if path.startswith(item.rstrip("/") + "/") and (
            item.endswith("/") or (selected.is_dir() and not selected.is_symlink())
        ):
            return True
    return False


def _assert_only_group_staged(cwd: Path, files: list[str]) -> list[str]:
    staged = run_git_paths_z(cwd, "diff", "--cached", "--name-only", "--no-renames", "-z")
    foreign = [name for name in staged if not _in_group(cwd, name, files)]
    if foreign:
        raise PolicyViolation(f"el índice contiene ficheros ajenos al grupo: {foreign!r}")
    return staged


def commit_group(cwd: Path, group: dict[str, Any], message: str) -> dict[str, str]:
    cwd = _git_root(cwd)
    files = group["files"]
    if not files:
        raise PolicyViolation("nada que confirmar para este grupo")
    entries = _porcelain_entries(cwd)
    for status, name, source in entries:
        if not _in_group(cwd, name, files):
            continue
        if "U" in status or status in ("AA", "DD"):
            raise PolicyViolation(f"el fichero {name!r} tiene un conflicto sin resolver")
        if status[1] == "D" and status[0] not in " ?!":
            raise PolicyViolation(f"el fichero {name!r} tiene cambios en el índice y está eliminado del árbol")
        if "R" in status and source and not _in_group(cwd, source, files):
            raise PolicyViolation(f"el origen del renombrado {source!r} está fuera del grupo")
    commit_files = list(dict.fromkeys(files))
    _assert_only_group_staged(cwd, commit_files)
    problems = precheck_files(cwd, commit_files)
    if problems:
        raise PolicyViolation(f"commit bloqueado: {problems}")
    indexed = run_git_paths_z(cwd, "--literal-pathspecs", "ls-files", "-z", "--", *files)
    to_add = [name for name in files if os.path.lexists(cwd / name)
              or any(_in_group(cwd, path, [name]) for path in indexed)]
    if to_add:
        run_git(cwd, "--literal-pathspecs", "add", "--", *to_add)
    staged = _assert_only_group_staged(cwd, commit_files)
    if not staged:
        raise PolicyViolation("nada que confirmar para este grupo")
    done = _git(cwd, *_commit_ident(cwd), "--literal-pathspecs", "commit", "-q", "--only", "-m", message,
                "--", *commit_files)
    if done.returncode != 0:
        raise PolicyViolation(f"git commit falló: {done.stderr.strip()[:200]}")
    sha = run_git(cwd, "rev-parse", "HEAD").strip()
    return {"sha": sha, "diff_hash": diff_hash(cwd, f"{sha}~1", commit_files)}


def merge_local(cwd: Path, branch: str, target: str, approved_sha: str) -> dict[str, str]:
    """Integra `branch` en `target` sin remoto y verifica con git que el SHA aprobado quedó dentro."""
    for name in (branch, target):
        if not _BRANCH_RE.match(name) or ".." in name:
            raise PolicyViolation(f"rama no válida: {name!r}")
    head = run_git(cwd, "rev-parse", branch).strip()
    if head != approved_sha:
        raise PolicyViolation("el SHA actual de la rama no coincide con el SHA aprobado")
    if _git(cwd, "merge-base", "--is-ancestor", approved_sha, target).returncode != 0:
        if run_git(cwd, "rev-parse", "--abbrev-ref", "HEAD").strip() != target:
            raise PolicyViolation(f"sitúate en {target} (árbol limpio) para integrar {branch} en local")
        if run_git(cwd, "status", "--porcelain", "-uno").strip():
            raise PolicyViolation("el árbol tiene cambios sin confirmar; no se integra")
        done = _git(cwd, *_commit_ident(cwd), "merge", "--no-ff", "-m", f"Merge {branch} into {target}", branch)
        if done.returncode != 0:
            _git(cwd, "merge", "--abort")
            raise PolicyViolation(f"git merge falló: {done.stderr.strip()[:200]}")
    if _git(cwd, "merge-base", "--is-ancestor", approved_sha, target).returncode != 0:
        raise PolicyViolation(f"git no confirma que {approved_sha[:12]} esté en {target}")
    return {"sha": run_git(cwd, "rev-parse", target).strip()}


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
