from __future__ import annotations

import glob
import hashlib
import json
import os
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from devtools.runtime.baseline import (
    BaselineCommand,
    _resolve_executable,
    _run_one,
    parse_commands,
    scrubbed_environment,
)
from devtools.runtime.errors import ValidationError
from devtools.runtime.scope import added_lines
from devtools.runtime.workspace import diff_hash, run_git

SCHEMA_VERSION = 1
GATES = ("build", "static_analysis", "unit_tests", "coverage")
DEFAULT_COVERAGE_THRESHOLD = 40.0
_VERSION_TIMEOUT = 30

_GRADLE = "./gradlew"
_JUNIT_GRADLE = ("**/build/test-results/**/*.xml",)
_JACOCO = "**/build/reports/jacoco/**/*.xml"


def _cmd(cid: str, *argv: str, timeout: int = 1800) -> dict[str, Any]:
    return {"id": cid, "argv": list(argv), "timeout": timeout}


def _gradle_defaults() -> dict[str, dict[str, Any]]:
    return {
        "build": {"commands": [_cmd("assemble", _GRADLE, "assemble", "--console=plain")]},
        "static_analysis": {"commands": [_cmd("lint", _GRADLE, "check", "-x", "test", "--console=plain")]},
        "unit_tests": {"commands": [_cmd("test", _GRADLE, "test", "--console=plain")], "junit": list(_JUNIT_GRADLE)},
        "coverage": {"commands": [_cmd("jacoco", _GRADLE, "jacocoTestReport", "--console=plain")],
                     "report": _JACOCO},
    }


def _python_defaults() -> dict[str, dict[str, Any]]:
    junit = ".devkit/gates/junit.xml"
    return {
        "build": {"commands": [_cmd("compile", "python3", "-m", "compileall", "-q", ".")]},
        "static_analysis": {"commands": [_cmd("ruff", "python3", "-m", "ruff", "check", ".")]},
        "unit_tests": {"commands": [_cmd("pytest", "python3", "-m", "pytest", "-q", f"--junitxml={junit}")],
                       "junit": [junit]},
        "coverage": {"commands": [_cmd("pytest-cov", "python3", "-m", "pytest", "-q", "--cov",
                                       "--cov-report=xml:.devkit/gates/coverage.xml")],
                     "report": ".devkit/gates/coverage.xml"},
    }


# Valores por defecto del perfil; iOS y Spring necesitan esquema/módulo y deben declararse en project.yaml.
PROFILE_DEFAULTS: dict[str, dict[str, dict[str, Any]]] = {
    "android-compose": _gradle_defaults(), "android-legacy": _gradle_defaults(), "kmp": _gradle_defaults(),
    "cmp": _gradle_defaults(), "backend-kotlin": _gradle_defaults(), "python": _python_defaults(),
}


@dataclass(frozen=True)
class GateSpec:
    gate: str
    commands: tuple[BaselineCommand, ...]
    junit: tuple[str, ...] = ()
    report: str | None = None
    threshold: float = DEFAULT_COVERAGE_THRESHOLD
    source: str = "project.yaml"
    notes: tuple[str, ...] = field(default_factory=tuple)


def _spec_from(gate: str, raw: Any, source: str) -> GateSpec:
    if not isinstance(raw, dict):
        raise ValidationError([f"gates.{gate}: debe ser un mapa"])
    commands = parse_commands(raw.get("commands", []), f"gates.{gate}.commands")
    if not commands:
        raise ValidationError([f"gates.{gate}.commands: al menos un comando"])
    junit = raw.get("junit", [])
    threshold = raw.get("threshold", DEFAULT_COVERAGE_THRESHOLD)
    problems = []
    if not isinstance(junit, list) or not all(isinstance(j, str) for j in junit):
        problems.append(f"gates.{gate}.junit: lista de patrones")
    if not isinstance(threshold, (int, float)) or isinstance(threshold, bool) or not 0 <= threshold <= 100:
        problems.append(f"gates.{gate}.threshold: número entre 0 y 100")
    if raw.get("report") is not None and not isinstance(raw["report"], str):
        problems.append(f"gates.{gate}.report: patrón de fichero")
    for pattern in [*junit, raw.get("report") or ""]:
        if isinstance(pattern, str) and (pattern.startswith("/") or ".." in Path(pattern).parts):
            problems.append(f"gates.{gate}: los informes deben ser rutas relativas sin '..'")
    if problems:
        raise ValidationError(problems)
    return GateSpec(gate, tuple(commands), tuple(junit), raw.get("report"), float(threshold), source)


def load_gate_spec(project_dir: Path, gate: str, profile: str | None) -> GateSpec | None:
    """Comandos de `gates.<gate>` en project.yaml; si faltan, los del perfil (marcados como tales)."""
    if gate not in GATES:
        raise ValidationError([f"gate desconocido: {gate!r} (uno de {list(GATES)})"])
    path = Path(project_dir) / ".devkit" / "project.yaml"
    data: Any = {}
    if path.is_file():
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise ValidationError([f"{path.name} no es YAML válido: {exc}"]) from exc
    section = (data.get("gates") or {}).get(gate) if isinstance(data, dict) else None
    if section is not None:
        return _spec_from(gate, section, "project.yaml")
    default = PROFILE_DEFAULTS.get(profile or "", {}).get(gate)
    if default is None:
        return None
    return _spec_from(gate, default, f"perfil:{profile}")


def parse_junit(cwd: Path, patterns: tuple[str, ...]) -> dict[str, int]:
    files = sorted({f for p in patterns for f in glob.glob(str(Path(cwd) / p), recursive=True)})
    totals = {"files": len(files), "tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for name in files:
        try:
            root = ET.parse(name).getroot()
        except (ET.ParseError, OSError):
            totals["errors"] += 1
            continue
        suites = [root] if root.tag == "testsuite" else [s for s in root if s.tag == "testsuite"]
        for suite in suites:
            for key in ("tests", "failures", "errors", "skipped"):
                totals[key] += int(float(suite.get(key, 0) or 0))
    return totals


def parse_coverage(cwd: Path, pattern: str) -> dict[str, Any]:
    """Cobertura de líneas por fichero desde un informe JaCoCo o Cobertura (XML)."""
    files = sorted(glob.glob(str(Path(cwd) / pattern), recursive=True))
    per_file: dict[str, dict[int, bool]] = {}
    covered = total = 0
    for name in files:
        try:
            root = ET.parse(name).getroot()
        except (ET.ParseError, OSError):
            continue
        if root.tag == "report":
            for package in root.iter("package"):
                for source in package.iter("sourcefile"):
                    key = f"{package.get('name', '')}/{source.get('name', '')}".lstrip("/")
                    lines = per_file.setdefault(key, {})
                    for line in source.iter("line"):
                        lines[int(line.get("nr", 0))] = int(line.get("ci", 0)) > 0
        elif root.tag == "coverage":
            for cls in root.iter("class"):
                lines = per_file.setdefault(cls.get("filename", ""), {})
                for line in cls.iter("line"):
                    lines[int(line.get("number", 0))] = int(line.get("hits", 0)) > 0
    for lines in per_file.values():
        total += len(lines)
        covered += sum(1 for hit in lines.values() if hit)
    return {"reports": len(files), "files": per_file, "covered": covered, "total": total}


def changed_coverage(per_file: dict[str, dict[int, bool]], added: dict[str, set[int]]) -> dict[str, Any]:
    covered = total = 0
    for name, lines in added.items():
        entry = next((v for k, v in per_file.items() if k and (name.endswith(k) or k.endswith(name))), None)
        if not entry:
            continue
        for number in lines:
            if number in entry:
                total += 1
                covered += 1 if entry[number] else 0
    return {"covered": covered, "total": total, "percent": round(100 * covered / total, 1) if total else None}


def tool_version(argv0: str, cwd: Path, env: dict[str, str]) -> str:
    exe = _resolve_executable(argv0, cwd, env)
    if exe is None:
        return "no disponible"
    try:
        done = subprocess.run([exe, "--version"], cwd=cwd, env=env, capture_output=True, text=True,
                              timeout=_VERSION_TIMEOUT, stdin=subprocess.DEVNULL, errors="replace", check=False)
    except (OSError, subprocess.SubprocessError):
        return "versión desconocida"
    first = (done.stdout or done.stderr).strip().splitlines()
    return first[0][:80] if done.returncode == 0 and first else "versión desconocida"


def gate_inputs_hash(cwd: Path, base: str, spec: GateSpec) -> str:
    digest = hashlib.sha256()
    digest.update(run_git(cwd, "rev-parse", "HEAD").strip().encode())
    digest.update(diff_hash(cwd, base).encode())
    digest.update(json.dumps([list(c.argv) for c in spec.commands]).encode())
    digest.update(f"{spec.threshold}|{spec.junit}|{spec.report}".encode())
    return "sha256:" + digest.hexdigest()


def run_gate(cwd: Path, base: str, spec: GateSpec, environ: dict[str, str] | None = None, *,
             gradle_java_wrapper: bool = False, gradle_offline: bool = False,
             capture_inputs_before: bool = False) -> dict[str, Any]:
    """Ejecuta los comandos del gate en `cwd` y valida resultados estructurados (JUnit / cobertura)."""
    if gradle_offline and not gradle_java_wrapper:
        raise ValidationError(["--gradle-offline requiere --gradle-java-wrapper"])
    cwd = Path(cwd).resolve()
    env = scrubbed_environment(dict(os.environ if environ is None else environ))
    started = datetime.now(timezone.utc)
    initial_inputs_hash = gate_inputs_hash(cwd, base, spec) if capture_inputs_before else None
    version_probe = None
    tool = spec.commands[0].argv[0]
    if gradle_java_wrapper:
        version_command = BaselineCommand("version", (tool, "--version"), _VERSION_TIMEOUT)
        version_probe = _run_one(version_command, cwd, env, gradle_java_wrapper=True, gradle_offline=gradle_offline)
        first = version_probe["output_tail"].strip().splitlines()
        version = first[0][:80] if version_probe["outcome"] == "passed" and first else "versión desconocida"
        if version_probe["execution"]["mode"] == "gradle_java_wrapper":
            tool = "java/GradleWrapperMain"
    else:
        version = tool_version(tool, cwd, env)
    results = [_run_one(c, cwd, env, gradle_java_wrapper=gradle_java_wrapper, gradle_offline=gradle_offline)
               for c in spec.commands]
    reasons = [f"{r['id']}: {r['outcome']}" for r in results if r["outcome"] != "passed"]
    details: dict[str, Any] = {}
    if not reasons and spec.gate == "unit_tests":
        details["junit"] = parse_junit(cwd, spec.junit)
        junit = details["junit"]
        if junit["files"] == 0 or junit["tests"] == 0:
            reasons.append("no hay resultados JUnit con tests (¿se ejecutaron?)")
        if junit["failures"] or junit["errors"]:
            reasons.append(f"{junit['failures']} fallos y {junit['errors']} errores en tests")
    if not reasons and spec.gate == "coverage":
        details["coverage"], problem = _coverage_details(cwd, base, spec)
        if problem:
            reasons.append(problem)
    report_patterns = spec.junit if spec.gate == "unit_tests" else ((spec.report,) if spec.report else ())
    report_files = sorted({name for pattern in report_patterns
                           for name in glob.glob(str(cwd / pattern), recursive=True) if Path(name).is_file()})
    report_artifacts = []
    for name in report_files:
        path = Path(name).resolve()
        try:
            relative = path.relative_to(cwd).as_posix()
        except ValueError:
            continue
        report_artifacts.append({"source": relative})
    report = {
        "schema_version": SCHEMA_VERSION, "gate": spec.gate, "source": spec.source, "status": "failed" if reasons else "passed",
        "reasons": reasons, "tool": f"{tool} ({version})", "results": results,
        "details": details, "report_artifacts": report_artifacts,
        "inputs_hash": initial_inputs_hash if initial_inputs_hash is not None else gate_inputs_hash(cwd, base, spec),
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if gradle_java_wrapper:
        report["gradle_java_wrapper_requested"] = True
        report["tool_version_probe"] = version_probe
    if gradle_offline:
        report["gradle_offline_requested"] = True
    if capture_inputs_before:
        report["inputs_hash_scope"] = "before_execution"
    return report


def _coverage_details(cwd: Path, base: str, spec: GateSpec) -> tuple[dict[str, Any], str | None]:
    if not spec.report:
        return {}, "gates.coverage.report: falta el patrón del informe de cobertura"
    parsed = parse_coverage(cwd, spec.report)
    if parsed["reports"] == 0 or parsed["total"] == 0:
        return {}, "no se encontró un informe de cobertura utilizable"
    changed = changed_coverage(parsed["files"], added_lines(cwd, base))
    overall = round(100 * parsed["covered"] / parsed["total"], 1)
    summary = {"threshold": spec.threshold, "overall_percent": overall, "changed": changed}
    # El umbral aplica al código cambiado; si no hay líneas instrumentables, aplica el global.
    measured = changed["percent"] if changed["percent"] is not None else overall
    summary["measured_percent"], summary["scope"] = measured, "changed" if changed["total"] else "overall"
    if measured < spec.threshold:
        return summary, f"cobertura {measured}% < umbral {spec.threshold:g}% ({summary['scope']})"
    return summary, None
