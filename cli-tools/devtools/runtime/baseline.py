from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

import yaml

from devtools.runtime.errors import ValidationError
from devtools.runtime.git import GitPort
from devtools.runtime.gradle_wrapper import (
    GradleWrapperError,
    literal_jvm_options,
    offline_cache,
)
from devtools.runtime.redact import redact

SCHEMA_VERSION = 1
DEFAULT_TIMEOUT_SECONDS = 900
MAX_TIMEOUT_SECONDS = 3600
OUTPUT_TAIL_CHARS = 4000
_COMMAND_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,40}$")
_FORBIDDEN_EXECUTABLES = frozenset({
    "sh", "bash", "zsh", "fish", "dash", "ksh", "csh", "tcsh", "cmd", "powershell", "pwsh",
    "eval", "sudo", "su", "ssh", "scp", "curl", "wget", "nc", "rm",
})
_ENV_ALLOWED = frozenset({
    "PATH", "HOME", "USER", "LANG", "LC_ALL", "TERM", "TMPDIR", "JAVA_HOME", "ANDROID_HOME", "ANDROID_SDK_ROOT",
    "GRADLE_USER_HOME", "DEVELOPER_DIR", "PYTHONPATH", "VIRTUAL_ENV",
})
_SECRET_NAME_RE = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|API_?KEY|_KEY$", re.IGNORECASE)


@dataclass(frozen=True)
class BaselineCommand:
    id: str
    argv: tuple[str, ...]
    timeout: int = DEFAULT_TIMEOUT_SECONDS


def load_baseline_commands(project_dir: Path) -> list[BaselineCommand]:
    """Comandos de `baseline.commands` en `.devkit/project.yaml`; los valores por defecto del perfil se confirman allí."""
    path = Path(project_dir) / ".devkit" / "project.yaml"
    if not path.is_file():
        return []
    try:
        data: Any = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ValidationError([f"{path.name} no es YAML válido: {exc}"]) from exc
    section = data.get("baseline", {}) if isinstance(data, dict) else {}
    raw = section.get("commands", []) if isinstance(section, dict) else None
    return parse_commands(raw, "baseline.commands")


def parse_commands(raw: Any, label: str) -> list[BaselineCommand]:
    """Valida una lista de comandos (id, argv sin shell, timeout) con las mismas reglas del baseline."""
    if not isinstance(raw, list):
        raise ValidationError([f"{label}: debe ser una lista"])
    problems: list[str] = []
    commands: list[BaselineCommand] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        where = f"{label}[{index}]"
        if not isinstance(item, dict):
            problems.append(f"{where}: debe ser un mapa con id y argv")
            continue
        before = len(problems)
        cid, argv, timeout = item.get("id"), item.get("argv"), item.get("timeout", DEFAULT_TIMEOUT_SECONDS)
        if not isinstance(cid, str) or not _COMMAND_ID_RE.match(cid) or cid in seen:
            problems.append(f"{where}.id: obligatorio, único, minúsculas/dígitos/-/_")
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
            problems.append(f"{where}.argv: lista de cadenas no vacía (sin shell)")
        elif Path(argv[0]).name in _FORBIDDEN_EXECUTABLES:
            problems.append(f"{where}.argv: ejecutable no permitido en el baseline: {Path(argv[0]).name}")
        if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= MAX_TIMEOUT_SECONDS:
            problems.append(f"{where}.timeout: entero entre 1 y {MAX_TIMEOUT_SECONDS}")
        if isinstance(cid, str):
            seen.add(cid)
        if len(problems) == before:
            commands.append(BaselineCommand(cid, tuple(argv), timeout))
    if problems:
        raise ValidationError(problems)
    return commands


def scrubbed_environment(environ: dict[str, str]) -> dict[str, str]:
    """Entorno mínimo para el baseline: sin tokens ni credenciales heredadas de la sesión."""
    return {k: v for k, v in environ.items() if k in _ENV_ALLOWED and not _SECRET_NAME_RE.search(k)}


def _resolve_executable(argv0: str, project_dir: Path, env: dict[str, str]) -> str | None:
    if "/" in argv0:
        candidate = (project_dir / argv0) if not os.path.isabs(argv0) else Path(argv0)
        return str(candidate) if candidate.is_file() and os.access(candidate, os.X_OK) else None
    return shutil.which(argv0, path=env.get("PATH"))


def _tail(text: str) -> str:
    return redact(text[-OUTPUT_TAIL_CHARS:])[0]


def _resolve_in_working_dir(argv0: str, project_dir: Path, env: dict[str, str]) -> str | None:
    project_dir = Path(project_dir).resolve()
    if "/" in argv0:
        return _resolve_executable(argv0, project_dir, env)
    paths = env.get("PATH", os.defpath).split(os.pathsep)
    search_path = os.pathsep.join(
        entry if os.path.isabs(entry) else str(project_dir / entry) for entry in paths
    )
    return shutil.which(argv0, path=search_path)


def _gradle_java_argv(
    command: BaselineCommand, project_dir: Path, env: dict[str, str], *, gradle_offline: bool = False,
) -> tuple[list[str] | None, str | None, dict[str, Any] | None]:
    script = _resolve_in_working_dir(command.argv[0], project_dir, env)
    if script is None:
        return None, f"ejecutable no encontrado: {command.argv[0]}", None
    jar = Path(script).resolve().parent / "gradle" / "wrapper" / "gradle-wrapper.jar"
    if not jar.is_file() or not os.access(jar, os.R_OK):
        return None, f"gradle-wrapper.jar no encontrado o no legible: {jar}", None
    try:
        with ZipFile(jar) as archive:
            archive.getinfo("org/gradle/wrapper/GradleWrapperMain.class")
    except (OSError, BadZipFile, KeyError, UnicodeError):
        return None, f"gradle-wrapper.jar inválido o sin GradleWrapperMain: {jar}", None
    try:
        options = literal_jvm_options(Path(script))
    except GradleWrapperError as exc:
        return None, str(exc), None
    home = env.get("JAVA_HOME")
    java = str(Path(home) / "bin" / "java") if home else "java"
    executable = _resolve_in_working_dir(java, project_dir, env)
    if executable is None:
        label = "JAVA_HOME/bin/java" if home else "java"
        return None, f"ejecutable no encontrado: {label} ({java})", None
    try:
        with Path(executable).open("rb") as binary:
            if binary.read(2) == b"#!":
                return None, f"el ejecutable java no puede ser un script: {executable}", None
    except OSError:
        return None, f"no se pudo leer el ejecutable java: {executable}", None
    cache = None
    if gradle_offline:
        cache, problem = offline_cache(jar, executable, project_dir, env, options, command.argv[1:])
        if problem:
            return None, problem, cache
    offline = ["--offline"] if gradle_offline else []
    argv = [executable, *options, f"-Dorg.gradle.appname={Path(command.argv[0]).name}", "-classpath", str(jar),
            "org.gradle.wrapper.GradleWrapperMain", *offline, *command.argv[1:]]
    return argv, None, cache


def _run_one(command: BaselineCommand, project_dir: Path, env: dict[str, str], *,
             gradle_java_wrapper: bool = False, gradle_offline: bool = False) -> dict[str, Any]:
    if gradle_offline and not gradle_java_wrapper:
        raise ValidationError(["--gradle-offline requiere --gradle-java-wrapper"])
    base = {"id": command.id, "argv": list(command.argv)}
    use_wrapper = gradle_java_wrapper and Path(command.argv[0]).name == "gradlew"
    cache = None
    if use_wrapper:
        argv, problem, cache = _gradle_java_argv(command, project_dir, env, gradle_offline=gradle_offline)
    else:
        executable = _resolve_executable(command.argv[0], project_dir, env)
        argv = [executable, *command.argv[1:]] if executable is not None else None
        problem = None if executable is not None else f"ejecutable no encontrado: {command.argv[0]}"
    started = time.monotonic()
    if gradle_java_wrapper:
        base["execution"] = {"mode": "gradle_java_wrapper" if use_wrapper else "direct", "argv": argv}
        if gradle_offline and use_wrapper:
            base["execution"]["offline_preflight"] = cache or {"status": "not_checked"}
    if argv is None:
        return {**base, "outcome": "not_runnable", "exit_code": None, "duration_s": 0.0,
                "output_tail": problem}
    try:
        done = subprocess.run(argv, cwd=project_dir, env=env, capture_output=True,
                              text=True, timeout=command.timeout, stdin=subprocess.DEVNULL, errors="replace",
                              check=False)
    except subprocess.TimeoutExpired as exc:
        partial = (exc.stdout or b"") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        text = partial.decode(errors="replace") if isinstance(partial, bytes) else partial
        return {**base, "outcome": "timeout", "exit_code": None, "duration_s": round(time.monotonic() - started, 2),
                "output_tail": _tail(text)}
    except OSError as exc:
        return {**base, "outcome": "not_runnable", "exit_code": None, "duration_s": 0.0,
                "output_tail": f"no se pudo lanzar: {type(exc).__name__}"}
    return {**base, "outcome": "passed" if done.returncode == 0 else "failed", "exit_code": done.returncode,
            "duration_s": round(time.monotonic() - started, 2), "output_tail": _tail(done.stdout + done.stderr)}


def run_baseline(project_dir: Path, commands: list[BaselineCommand], environ: dict[str, str] | None = None,
                 git: GitPort | None = None, *, gradle_java_wrapper: bool = False,
                 gradle_offline: bool = False) -> dict[str, Any]:
    """Ejecuta los comandos sobre el estado actual. Los fallos aquí son preexistentes: no se atribuyen al cambio."""
    if gradle_offline and not gradle_java_wrapper:
        raise ValidationError(["--gradle-offline requiere --gradle-java-wrapper"])
    root = project_dir.resolve()
    git = git or GitPort(root)
    env = scrubbed_environment(dict(os.environ if environ is None else environ))
    started = datetime.now(timezone.utc)
    dirty = git.is_dirty() if git.available() else None
    results = [_run_one(c, root, env, gradle_java_wrapper=gradle_java_wrapper, gradle_offline=gradle_offline)
               for c in commands]
    unusable = [r["id"] for r in results if r["outcome"] in ("not_runnable", "timeout")]
    preexisting = [r["id"] for r in results if r["outcome"] == "failed"]
    report = {
        "schema_version": SCHEMA_VERSION,
        "head_sha": git.head() if git.available() else None,
        "dirty": dirty,
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "configured": bool(commands),
        "results": results,
        "preexisting_failures": preexisting,
        "unusable": unusable,
        "status": "unusable" if unusable else ("red" if preexisting else "green" if commands else "not_configured"),
    }
    if gradle_java_wrapper:
        report["gradle_java_wrapper_requested"] = True
    if gradle_offline:
        report["gradle_offline_requested"] = True
    return report


def baseline_hash(report: dict[str, Any]) -> str:
    payload = "\n".join(f"{r['id']}\0{r['outcome']}\0{r['exit_code']}" for r in report["results"])
    payload += f"\n{report.get('head_sha')}\n{report.get('dirty')}"
    return "sha256:" + hashlib.sha256(payload.encode()).hexdigest()


def compare_with_baseline(baseline: dict[str, Any], current: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Separa regresiones (fallan ahora y pasaban o no estaban) de fallos preexistentes."""
    known = set(baseline.get("preexisting_failures", []))
    failing = [r["id"] for r in current if r["outcome"] in ("failed", "timeout", "not_runnable")]
    return {
        "regressions": [i for i in failing if i not in known],
        "preexisting": [i for i in failing if i in known],
        "fixed": sorted(known - set(failing)),
    }
