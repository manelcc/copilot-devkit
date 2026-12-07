"""Migración de `.github/devkit-project.config.md` (legado) a `.devkit/project.yaml` (plan 09 §5)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .errors import ValidationError
from .projectconfig import LIFECYCLE_MODES, config_path
from .stackdetect import detect_stacks

LEGACY_PATH = Path(".github") / "devkit-project.config.md"
# Claves que el usuario ya pudo haber configurado a mano en el YAML: nunca se pisan.
PRESERVED_KEYS = ("agent", "repository", "qa", "baseline", "lifecycle")
_ROW = re.compile(r"^\|\s*(.+?)\s*\|\s*(.+?)\s*\|(?:\s*(.*?)\s*\|)?\s*$")


def _rows(text: str) -> dict[str, tuple[str, str]]:
    rows: dict[str, tuple[str, str]] = {}
    for line in text.splitlines():
        match = _ROW.match(line.strip())
        if not match or set(match.group(1)) <= {"-", " ", ":"}:
            continue
        rows[match.group(1).lower()] = (match.group(2).strip(), (match.group(3) or "").strip())
    return rows


def _yes(value: str) -> bool:
    return value.strip().lower() in ("sí", "si", "yes", "true", "s")


def _number(text: str, default: int) -> int:
    match = re.search(r"(\d+)", text)
    return int(match.group(1)) if match else default


def _detail(detail: str, label: str) -> str:
    match = re.search(rf"{label}:\s*([^·|]+)", detail, re.IGNORECASE)
    return match.group(1).strip() if match else ""


def parse_legacy(text: str) -> dict[str, Any]:
    rows = _rows(text)
    if "stack(s)" not in rows:
        raise ValidationError(["el md legado no tiene la fila 'Stack(s)': ¿es devkit-project.config.md?"])
    unit_active, unit_detail = rows.get("unit tests", ("no", ""))
    gate_cov = rows.get("cobertura", ("no", ""))
    return {
        "schema_version": 1,
        "project": {"name": rows.get("proyecto", ("", ""))[0]},
        "stacks": [s.strip() for s in rows["stack(s)"][0].split(",") if s.strip()],
        "repository": {"base_branch": rows.get("rama base", ("develop", ""))[0],
                       "branch_prefix": rows.get("prefijo de rama", ("feature/", ""))[0]},
        "testing": {
            "unit": {"enabled": _yes(unit_active), "framework": _detail(unit_detail, "Framework") or "autodetect",
                     "coverage_min": _number(_detail(unit_detail, "Cobertura mínima"), 40)},
            "e2e": {"enabled": _yes(rows.get("e2e tests", ("no", ""))[0]),
                    "method": _detail(rows.get("e2e tests", ("", ""))[1], "Método") or None},
            "smoke": {"enabled": _yes(rows.get("smoke tests", ("no", ""))[0])},
        },
        "gates": {"clean_code": _yes(rows.get("clean code", ("sí", ""))[0]),
                  "clean_architecture": _yes(rows.get("clean architecture", ("sí", ""))[0]),
                  "coverage": _yes(gate_cov[0]),
                  "max_iterations": _number(rows.get("iteraciones máx. de corrección", ("", "3"))[1], 3)},
        "git": {"commit_style": rows.get("estilo de commits", ("conventional-commits", ""))[0],
                "mr_title_format": rows.get("formato título mr/pr", ("[US-XXX] descripción", ""))[0],
                "required_reviewers": _number(rows.get("revisores requeridos", ("2", ""))[0], 2)},
        "lifecycle": {"mode": "legacy"},
    }


def merge_with_existing(generated: dict[str, Any], existing: dict[str, Any]) -> dict[str, Any]:
    merged = dict(generated)
    for key in PRESERVED_KEYS:
        if key not in existing:
            continue
        if isinstance(existing[key], dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **existing[key]}
        else:
            merged[key] = existing[key]
    return merged


def migrate(project_dir: Path, write: bool, force: bool) -> tuple[str, bool]:
    """Devuelve el YAML resultante y si se escribió. Sin `force`, no pisa un `project.yaml` existente."""
    legacy = Path(project_dir) / LEGACY_PATH
    if not legacy.is_file():
        raise ValidationError([f"no existe {LEGACY_PATH}"])
    generated = parse_legacy(legacy.read_text(encoding="utf-8"))
    target = config_path(project_dir)
    if target.exists():
        existing = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
        if write and not force:
            raise ValidationError([(f"{target.name} ya existe: usa --force para fusionarlo (se conservan agent, "
                                   "repository, qa, baseline y lifecycle)")])
        generated = merge_with_existing(generated, existing if isinstance(existing, dict) else {})
    text = yaml.safe_dump(generated, allow_unicode=True, sort_keys=False)
    if write:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return text, write


def set_mode(project_dir: Path, mode: str) -> None:
    """Cambia `lifecycle.mode` conservando el resto del fichero; volver a `legacy` es siempre posible."""
    if mode not in LIFECYCLE_MODES:
        raise ValidationError([f"modo inválido {mode!r} (válidos: {list(LIFECYCLE_MODES)})"])
    target = config_path(project_dir)
    data = (yaml.safe_load(target.read_text(encoding="utf-8")) or {}) if target.exists() else {}
    if not isinstance(data, dict):
        raise ValidationError([f"{target.name}: debe ser un mapa"])
    lifecycle = data.get("lifecycle") if isinstance(data.get("lifecycle"), dict) else {}
    data["lifecycle"] = {**lifecycle, "mode": mode}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def init_config(project_dir: Path, write: bool) -> tuple[str, bool]:
    """Config mínima para un proyecto sin `project.yaml` ni config legacy. Nunca pisa un fichero existente."""
    target = config_path(project_dir)
    if target.exists():
        raise ValidationError([f"{target.name} ya existe: no se sobrescribe (usa `config set-mode` para cambiar el modo)"])
    data: dict =     {"agent": {"enabled": True}, "lifecycle": {"mode": "runtime"},
                  "backlog": {"provider": "gitlab", "env": "default", "candidates": 4}}
    children = {
        child.name: child.relative_to(project_dir).as_posix()
        for child in Path(project_dir).iterdir()
        if child.is_dir() and (child / ".git").exists()
    }
    if children:
        data["repository"] = {"role": "coordinator", "repos": dict(sorted(children.items()))}
    detection = detect_stacks(Path(project_dir))
    resolved = {m["path"]: m["profile"] for m in detection["modules"] if m["profile"]}
    if resolved:
        data["stack"] = {"resolutions": dict(sorted(resolved.items())), "markers_hash": detection["markers_hash"]}
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    if write:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return text, write
