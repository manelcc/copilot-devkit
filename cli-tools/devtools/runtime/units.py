from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from devtools.runtime.errors import ValidationError

SCHEMA_VERSION = 1
STATUSES = ("pending", "in_progress", "done", "blocked")
OWNERS = ("agent", "human", "skipped")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,40}$")
FILE_NAME = "units.json"


def units_from_plan(plan: dict[str, Any], owner: str = "agent") -> list[dict[str, Any]]:
    """Una unidad de cambio por cambio del plan, con sus AC, ficheros y tests asociados."""
    units = []
    for change in plan.get("changes", []):
        units.append({
            "id": change["id"], "title": change.get("title", ""),
            "ac_refs": list(change.get("acceptance_criteria", [])), "files": list(change.get("files", [])),
            "tests": list(change.get("tests", [])), "status": "pending", "owner": owner, "diff_hash": None,
        })
    return units


def validate_units(units: Any, acceptance_ids: list[str] | None = None) -> list[str]:
    if not isinstance(units, list) or not units:
        return ["units: debe ser una lista no vacía"]
    problems: list[str] = []
    seen: set[str] = set()
    covered: set[str] = set()
    for index, unit in enumerate(units):
        where = f"units[{index}]"
        if not isinstance(unit, dict):
            problems.append(f"{where}: debe ser un objeto")
            continue
        uid = unit.get("id")
        if not isinstance(uid, str) or not _ID_RE.match(uid) or uid in seen:
            problems.append(f"{where}.id: obligatorio y único")
        else:
            seen.add(uid)
        if unit.get("status") not in STATUSES:
            problems.append(f"{where}.status: uno de {list(STATUSES)}")
        if unit.get("owner") not in OWNERS:
            problems.append(f"{where}.owner: uno de {list(OWNERS)}")
        refs = unit.get("ac_refs")
        if not isinstance(refs, list) or not refs:
            problems.append(f"{where}.ac_refs: al menos un criterio de aceptación")
        else:
            covered.update(str(r) for r in refs)
        if not isinstance(unit.get("files"), list):
            problems.append(f"{where}.files: debe ser una lista")
        if unit.get("status") == "done" and unit.get("owner") != "skipped" and not unit.get("diff_hash"):
            problems.append(f"{where}: una unidad 'done' necesita diff_hash")
    for ac in acceptance_ids or []:
        if ac not in covered:
            problems.append(f"{ac}: ninguna unidad lo cubre")
    return problems


class UnitStore:
    """Estado de unidades del run (`units.json`); `pending_items` del RunState se deriva de aquí."""

    def __init__(self, run_dir: Path) -> None:
        self.path = Path(run_dir) / FILE_NAME

    def exists(self) -> bool:
        return self.path.is_file()

    def load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ValidationError(["no hay unidades: ejecuta `devtools unit init`"]) from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ValidationError([f"units.json ilegible: {exc}"]) from exc
        return data["units"]

    def save(self, units: list[dict[str, Any]]) -> None:
        problems = validate_units(units)
        if problems:
            raise ValidationError(problems)
        payload = {"schema_version": SCHEMA_VERSION, "updated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"), "units": units}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".units-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def update(self, unit_id: str, status: str | None = None, owner: str | None = None,
               diff_hash: str | None = None, tests: list[str] | None = None) -> dict[str, Any]:
        units = self.load()
        unit = next((u for u in units if u["id"] == unit_id), None)
        if unit is None:
            raise ValidationError([f"unidad desconocida: {unit_id}"])
        if status is not None:
            unit["status"] = status
        if owner is not None:
            unit["owner"] = owner
        if diff_hash is not None:
            unit["diff_hash"] = diff_hash
        if tests is not None:
            unit["tests"] = tests
        self.save(units)
        return unit

    def pending(self) -> list[str]:
        return [u["id"] for u in self.load() if u["status"] != "done" and u["owner"] != "skipped"]

    def resume_point(self) -> dict[str, Any]:
        """Unidad exacta por la que continuar: la que está en curso o, si no, la primera pendiente."""
        units = self.load()
        for wanted in ("in_progress", "blocked", "pending"):
            for unit in units:
                if unit["status"] == wanted and unit["owner"] != "skipped":
                    return {"unit": unit["id"], "status": wanted, "owner": unit["owner"],
                            "remaining": self.pending()}
        return {"unit": None, "status": "done", "owner": None, "remaining": []}
