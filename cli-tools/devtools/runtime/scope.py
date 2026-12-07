from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Any

from devtools.runtime.access import (
    OP_WRITE,
    AccessRules,
    is_unlockable,
    protected_write_hash,
)
from devtools.runtime.workspace import PolicyViolation, run_git, run_git_paths_z

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")

# Configuración de calidad: cualquier cambio exige replantear (no se relaja para que pase el gate).
QUALITY_CONFIG_GLOBS = (
    "**/detekt*.yml", "**/detekt*.yaml", "**/.editorconfig", "**/.swiftlint.yml", "**/.swiftformat",
    "**/ruff.toml", "**/.ruff.toml", "**/.pre-commit-config.yaml", "**/codecov.yml", "**/jacoco*",
    ".gitlab-ci.yml", ".github/workflows/**", "**/.gitlab-ci/**", "**/lint.xml", "**/.flake8",
)
# Ficheros de CI donde añadir jobs o stages no relaja nada; solo editar o borrar líneas existentes.
CI_CONFIG_GLOBS = (".gitlab-ci.yml", ".github/workflows/**", "**/.gitlab-ci/**")
# Ficheros de build donde solo importan ciertas líneas añadidas.
BUILD_FILE_GLOBS = ("**/build.gradle", "**/build.gradle.kts", "pyproject.toml", "setup.cfg", "pytest.ini", "tox.ini")

_SUPPRESSIONS = (
    (re.compile(r"@Suppress\(|@SuppressWarnings\(|@file:Suppress"), "supresión de avisos (@Suppress)"),
    (re.compile(r"swiftlint:disable|swiftformat:disable"), "desactivación de SwiftLint/SwiftFormat"),
    (re.compile(r"#\s*noqa\b|#\s*pylint:\s*disable|#\s*type:\s*ignore"), "supresión de lint/tipos"),
    (re.compile(r"@Ignore\b|@Disabled\b|pytest\.mark\.skip|XCTSkip|@pytest\.mark\.xfail|\.skip\("), "test desactivado"),
    (re.compile(r"ignoreFailures\s*=\s*true|isIgnoreFailures\s*=\s*true|continue-on-error:\s*true|allow_failure:\s*true"),
     "fallos ignorados"),
    (re.compile(r"enabled\s*=\s*false|\bactive:\s*false"), "regla o tarea desactivada"),
)
_THRESHOLD_RE = re.compile(
    r"(fail[_-]?under|minimum|threshold|min[_-]?coverage|cov-fail-under)\D{0,12}(\d+(?:\.\d+)?)", re.IGNORECASE)


def _matches(path: str, patterns: tuple[str, ...] | list[str]) -> bool:
    return any(path == p or fnmatch.fnmatch(path, p) or fnmatch.fnmatch(path, p.replace("**/", "")) for p in patterns)


def changed_files(cwd: Path, base: str) -> list[str]:
    tracked = run_git_paths_z(cwd, "diff", "--name-only", "-z", "--no-renames", base)
    untracked = run_git_paths_z(cwd, "ls-files", "-z", "--others", "--exclude-standard")
    return sorted({f for f in (*tracked, *untracked) if f and not f.startswith(".devkit/")})


def _diff_lines(cwd: Path, base: str) -> dict[str, dict[str, list[tuple[int, str]]]]:
    """Líneas añadidas (con número) y eliminadas por fichero, con `git diff -U0` y ficheros nuevos."""
    result: dict[str, dict[str, list[tuple[int, str]]]] = {}
    tracked = run_git_paths_z(cwd, "diff", "--name-only", "-z", "--no-renames", base)
    for name in tracked:
        if name.startswith(".devkit/"):
            continue
        lines: dict[str, list[tuple[int, str]]] = {"added": [], "removed": []}
        result[name] = lines
        new_line, in_hunk = 0, False
        diff = run_git(cwd, "--literal-pathspecs", "diff", "--no-color", "--no-ext-diff",
                       "--no-renames", "-U0", base, "--", name)
        for line in diff.splitlines():
            if line.startswith("@@"):
                match = _HUNK_RE.match(line)
                in_hunk = match is not None
                new_line = int(match.group(1)) if match else 0
            elif in_hunk and line.startswith("+"):
                lines["added"].append((new_line, line[1:]))
                new_line += 1
            elif in_hunk and line.startswith("-"):
                lines["removed"].append((0, line[1:]))
            elif in_hunk and line.startswith(" "):
                new_line += 1
    for name in run_git_paths_z(cwd, "ls-files", "-z", "--others", "--exclude-standard"):
        if name.startswith(".devkit/"):
            continue
        try:
            text = (Path(cwd) / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        result[name] = {"added": list(enumerate(text.splitlines(), start=1)), "removed": []}
    return result


def added_lines(cwd: Path, base: str) -> dict[str, set[int]]:
    return {f: {n for n, _ in d["added"]} for f, d in _diff_lines(cwd, base).items()}


def check_scope(cwd: Path, base: str, allowed: list[str], rules: AccessRules,
                protected: tuple[str, ...] = (), run_id: str | None = None,
                approved_hashes: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Diff frente al plan: ficheros fuera de alcance y rutas protegidas (escritura denegada).

    Las rutas protegidas desbloqueables solo pasan si `approved_hashes` contiene la aprobación humana
    vigente de ese run para el conjunto exacto de rutas (`protected_write_hash`).
    """
    files = changed_files(cwd, base)
    blocked: list[dict[str, Any]] = []
    for name in files:
        decision = rules.evaluate(name, OP_WRITE)
        if not decision.allowed or _matches(name, protected):
            blocked.append({"file": name, "reason": decision.reason or "ruta protegida por el perfil",
                            "unlockable": is_unlockable(name, decision)})
    unlockable = sorted(b["file"] for b in blocked if b["unlockable"])
    unlock_hash = protected_write_hash(run_id, unlockable) if run_id and unlockable else None
    unlocked = bool(unlock_hash and unlock_hash in approved_hashes)
    if unlocked:
        blocked = [b for b in blocked if not b["unlockable"]]
    blocked_names = {b["file"] for b in blocked}
    out_of_scope = [n for n in files if n not in blocked_names and not _matches(n, allowed)]
    return {"changed": files, "out_of_scope": out_of_scope, "protected": blocked,
            "unlockable": unlockable, "unlocked_with_approval": unlocked,
            "passed": not out_of_scope and not blocked}


def _exists_in_base(cwd: Path, base: str, name: str) -> bool:
    """Crear una configuración de calidad nueva no relaja nada; solo modificar o borrar una existente."""
    try:
        run_git(cwd, "cat-file", "-e", f"{base}:{name}")
    except PolicyViolation:
        return False
    return True


def check_no_relaxation(cwd: Path, base: str) -> dict[str, Any]:
    """Detecta intentos de pasar un gate relajándolo: configs de calidad, supresiones y umbrales a la baja."""
    findings: list[dict[str, Any]] = []
    for name, lines in _diff_lines(cwd, base).items():
        additive_ci_change = _matches(name, CI_CONFIG_GLOBS) and not lines["removed"]
        if _matches(name, QUALITY_CONFIG_GLOBS) and not additive_ci_change and _exists_in_base(cwd, base, name):
            findings.append({"file": name, "rule": "quality_config_changed",
                             "detail": "configuración de lint, cobertura o CI modificada"})
            continue
        for number, text in lines["added"]:
            for pattern, label in _SUPPRESSIONS:
                if pattern.search(text):
                    findings.append({"file": name, "line": number, "rule": "suppression", "detail": label})
        if _matches(name, BUILD_FILE_GLOBS) or _matches(name, QUALITY_CONFIG_GLOBS):
            findings.extend(_threshold_findings(name, lines))
    return {"findings": findings, "passed": not findings}


def _threshold_findings(name: str, lines: dict[str, list[tuple[int, str]]]) -> list[dict[str, Any]]:
    old = [float(m.group(2)) for _, t in lines["removed"] if (m := _THRESHOLD_RE.search(t))]
    new = [(n, float(m.group(2))) for n, t in lines["added"] if (m := _THRESHOLD_RE.search(t))]
    if not old or not new:
        return []
    ceiling = max(old)
    return [{"file": name, "line": n, "rule": "threshold_lowered",
             "detail": f"umbral bajado de {ceiling:g} a {value:g}"} for n, value in new if value < ceiling]
