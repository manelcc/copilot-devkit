from __future__ import annotations

import hashlib
import os
import re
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

SCHEMA_VERSION = 1
UI_PATH_RE = re.compile(r"(^|/)(res/(layout|navigation|drawable|menu)|.*\.(storyboard|xib|xcassets))")
_COMPOSABLE = re.compile(r"@Composable|import androidx\.compose|import SwiftUI")
_STEP_KEYS = ("id", "argv", "timeout", "artifact")


def touches_ui(cwd: Path, files: list[str]) -> bool:
    """El cambio toca UI si altera recursos de pantalla o ficheros con Compose/SwiftUI."""
    for name in files:
        if UI_PATH_RE.search(name):
            return True
        if name.endswith((".kt", ".swift")):
            try:
                if _COMPOSABLE.search((Path(cwd) / name).read_text(encoding="utf-8", errors="replace")):
                    return True
            except OSError:
                continue
    return False


def load_smoke_steps(project_dir: Path) -> tuple[list[BaselineCommand], dict[str, str]]:
    """Pasos de `mobile.device_smoke.steps` (project.yaml); `artifact` es la ruta relativa de la captura."""
    path = Path(project_dir) / ".devkit" / "project.yaml"
    if not path.is_file():
        return [], {}
    try:
        data: Any = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ValidationError([f"{path.name} no es YAML válido: {exc}"]) from exc
    section = ((data.get("mobile") or {}).get("device_smoke") or {}) if isinstance(data, dict) else {}
    raw = section.get("steps", [])
    commands = parse_commands([{k: v for k, v in s.items() if k != "artifact"} for s in raw if isinstance(s, dict)],
                              "mobile.device_smoke.steps") if raw else []
    artifacts = {s["id"]: str(s["artifact"]) for s in raw if isinstance(s, dict) and s.get("artifact")}
    for rel in artifacts.values():
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise ValidationError(["mobile.device_smoke.steps.artifact: ruta relativa sin '..'"])
    return commands, artifacts


def run_device_smoke(cwd: Path, steps: list[BaselineCommand], artifacts: dict[str, str], ui_touched: bool,
                     environ: dict[str, str] | None = None) -> dict[str, Any]:
    """Smoke en dispositivo/emulador. Sin CLI `android` se degrada y se registra; nunca se da por pasado."""
    cwd = Path(cwd).resolve()
    env = scrubbed_environment(dict(os.environ if environ is None else environ))
    started = datetime.now(timezone.utc)
    base = {"schema_version": SCHEMA_VERSION, "execution_mode": "automatic", "ui_touched": ui_touched,
            "started_at": started.isoformat(timespec="seconds")}
    if not ui_touched:
        return {**base, "execution_mode": "not_applicable", "status": "not_applicable", "reason": "el cambio no toca UI", "results": [], "artifacts": []}
    if not steps:
        return {**base, "status": "blocked", "results": [], "artifacts": [],
                "reason": "cambio de UI sin pasos en mobile.device_smoke.steps"}
    if _resolve_executable(steps[0].argv[0], cwd, env) is None:
        return {**base, "execution_mode": "degraded", "status": "degraded", "results": [], "artifacts": [],
                "reason": f"CLI no disponible ({steps[0].argv[0]}): verificación en dispositivo no realizada"}
    results = [_run_one(step, cwd, env) for step in steps]
    captured = []
    for step_id, rel in artifacts.items():
        target = cwd / rel
        if target.is_file():
            captured.append({"step": step_id, "path": rel,
                             "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
    failed = [r["id"] for r in results if r["outcome"] != "passed"]
    missing = [s for s in artifacts if s not in {c["step"] for c in captured}]
    reason = None
    if failed:
        reason = f"pasos fallidos: {', '.join(failed)}"
    elif missing:
        reason = f"capturas esperadas ausentes: {', '.join(missing)}"
    return {**base, "status": "failed" if reason else "passed", "reason": reason, "results": results,
            "artifacts": captured, "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
