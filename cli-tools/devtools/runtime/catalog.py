"""Catálogo de pruebas del proyecto: flujos reutilizables y fichas de regresión (`.devkit/testcards/`).

`flows/<id>.json` son tramos parametrizados (login, crear reserva…) que las fichas invocan con un paso
`use`; `cards/<id>.json` son fichas promovidas a regresión que se pueden reejecutar sin un plan nuevo.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from devtools.runtime import testcards

CATALOG_DIR = Path(".devkit") / "testcards"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


class CatalogError(ValueError):
    """Fichero de catálogo ilegible o inválido."""


def _dir(project_dir: Path, kind: str) -> Path:
    return project_dir / CATALOG_DIR / kind


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise CatalogError(f"{path}: debe ser un objeto JSON")
    return data


def _load(project_dir: Path, kind: str) -> dict[str, dict[str, Any]]:
    folder = _dir(project_dir, kind)
    if not folder.is_dir():
        return {}
    items: dict[str, dict[str, Any]] = {}
    for path in sorted(folder.glob("*.json")):
        item = _read(path)
        ident = item.get("id")
        if not isinstance(ident, str) or ident != path.stem:
            raise CatalogError(f"{path}: el id debe coincidir con el nombre del fichero")
        items[ident] = item
    return items


def load_flows(project_dir: Path) -> dict[str, dict[str, Any]]:
    return _load(project_dir, "flows")


def load_cards(project_dir: Path) -> dict[str, dict[str, Any]]:
    return _load(project_dir, "cards")


def _store(project_dir: Path, kind: str, item: dict[str, Any], overwrite: bool) -> Path:
    ident = item["id"]
    if not _ID.match(ident):
        raise CatalogError(f"id inválido {ident!r}: usa letras, dígitos, '.', '_' o '-'")
    target = _dir(project_dir, kind) / f"{ident}.json"
    if target.exists() and not overwrite:
        raise CatalogError(f"{target} ya existe (usa --overwrite para reemplazarlo)")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(item, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


def add_flow(project_dir: Path, flow: dict[str, Any], overwrite: bool = False) -> Path:
    problems = testcards.validate_flow(flow, load_flows(project_dir))
    if problems:
        raise CatalogError("flujo inválido:\n" + "\n".join(f"- {p}" for p in problems))
    return _store(project_dir, "flows", flow, overwrite)


def promote_card(project_dir: Path, card: dict[str, Any], new_id: str | None = None,
                 overwrite: bool = False) -> Path:
    """Guarda una ficha del plan como regresión del proyecto, con los flujos ya referenciados (no expandidos)."""
    entry = {**card, "id": new_id or card["id"], "regression_candidate": True}
    problems = testcards.validate_cards([entry], set(entry["ac_refs"]), load_flows(project_dir))
    if problems:
        raise CatalogError("ficha inválida:\n" + "\n".join(f"- {p}" for p in problems))
    return _store(project_dir, "cards", entry, overwrite)
