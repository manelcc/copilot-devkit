from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from devtools.runtime.errors import PolicyViolation, ValidationError

DEFAULT_MAX_ITERATIONS = 3
_FIELDS = ("gate", "root_cause", "hypothesis", "change", "evidence", "result")
RESULTS = ("passed", "failed")


def _cause_key(text: str) -> str:
    return hashlib.sha1(re.sub(r"\W+", " ", text.lower()).strip().encode()).hexdigest()[:12]


class CorrectionJournal:
    """Diario del bucle de corrección (Phase E): límite de iteraciones y escalado si la causa se repite."""

    def __init__(self, run_dir: Path, max_iterations: int = DEFAULT_MAX_ITERATIONS) -> None:
        self.path = Path(run_dir) / "correction-journal.json"
        self.max_iterations = max_iterations

    def entries(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))["entries"]
        except (OSError, json.JSONDecodeError, KeyError) as exc:
            raise ValidationError([f"correction-journal.json ilegible: {exc}"]) from exc

    def status(self) -> dict[str, Any]:
        entries = self.entries()
        failed_causes: dict[str, int] = {}
        for entry in entries:
            if entry["result"] == "failed":
                failed_causes[entry["cause_key"]] = failed_causes.get(entry["cause_key"], 0) + 1
        repeated = [k for k, n in failed_causes.items() if n >= 2]
        limit_reached = len(entries) >= self.max_iterations and (not entries or entries[-1]["result"] != "passed")
        reason = None
        if repeated:
            reason = "la misma causa raíz falló dos veces: escalar en lugar de variar al azar"
        elif limit_reached:
            reason = f"límite de {self.max_iterations} iteraciones alcanzado sin resolver"
        return {"iterations": len(entries), "limit": self.max_iterations,
                "remaining": max(self.max_iterations - len(entries), 0),
                "resolved": bool(entries) and entries[-1]["result"] == "passed",
                "escalate": reason is not None, "reason": reason,
                "summary": [f"{e['n']}. {e['gate']}: {e['root_cause']} → {e['result']}" for e in entries]}

    def record(self, **fields: str) -> dict[str, Any]:
        missing = [f for f in _FIELDS if not str(fields.get(f, "")).strip()]
        if missing:
            raise ValidationError([f"faltan campos del diario: {', '.join(missing)}"])
        if fields["result"] not in RESULTS:
            raise ValidationError([f"result: uno de {list(RESULTS)}"])
        current = self.status()
        if current["escalate"]:
            raise PolicyViolation(f"{current['reason']}; resumen: {'; '.join(current['summary'])}")
        entries = self.entries()
        entry = {"n": len(entries) + 1, **{f: fields[f].strip() for f in _FIELDS},
                 "cause_key": _cause_key(fields["root_cause"]),
                 "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        entries.append(entry)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"schema_version": 1, "entries": entries}, indent=2, ensure_ascii=False),
                             encoding="utf-8")
        return entry
