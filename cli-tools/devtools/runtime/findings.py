from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from devtools.runtime.errors import ValidationError

SCHEMA_VERSION = 1
SOURCES = ("clean_code", "architecture", "diff_review")
SEVERITIES = ("HIGH", "MEDIUM", "LOW", "SMELL")
BLOCKING = ("HIGH", "MEDIUM")
DECISIONS = ("fix", "accept_debt", "ignore")
_SEVERITY_ALIASES = {"CRITICAL": "HIGH", "CODE SMELL": "SMELL", "CODE-SMELL": "SMELL"}
_SEV_RE = re.compile(r"\b(CRITICAL|HIGH|MEDIUM|LOW|CODE[ -]SMELL|SMELL)\b")
_PATH_RE = re.compile(r"`?([\w./@+-]+\.[A-Za-z0-9]{1,6})(?::(\d+))?`?")
_KEY_RE = re.compile(r"^[-*]\s*\*\*(File|Location|Issue|Violation|Recommendation|Rule)\*\*\s*:\s*(.*)$", re.IGNORECASE)


def finding_key(source: str, file: str, rule: str, message: str) -> str:
    """Identidad estable (sin línea, que se desplaza) para enlazar decisiones con hallazgos."""
    digest = hashlib.sha1(f"{source}\0{file}\0{rule}\0{message}".encode()).hexdigest()
    return f"F-{digest[:10]}"


def _norm_severity(raw: str) -> str:
    raw = raw.upper().replace("  ", " ")
    return _SEVERITY_ALIASES.get(raw, raw)


def parse_legacy_markdown(text: str, source: str) -> dict[str, Any]:
    """Compatibilidad con los informes md antiguos: secciones por severidad y viñetas File/Issue o inline."""
    findings: list[dict[str, Any]] = []
    section: str | None = None
    current: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal current
        if current and (current.get("file") or current.get("message")):
            current.setdefault("file", "")
            current.setdefault("message", "")
            current["rule"] = current.get("rule", "")
            current["id"] = finding_key(source, current["file"], current["rule"], current["message"])
            findings.append(current)
        current = None

    for raw in text.splitlines():
        line = raw.strip()
        heading = re.match(r"^#{2,4}\s+(.*)$", line)
        if heading:
            flush()
            found = _SEV_RE.search(heading.group(1).upper())
            section = _norm_severity(found.group(1)) if found else None
            continue
        key = _KEY_RE.match(line)
        if key and section:
            name, value = key.group(1).lower(), key.group(2).strip()
            slot = {"file": "file", "location": "file", "issue": "message", "violation": "message",
                    "rule": "rule"}.get(name)
            if slot and current is not None and slot in current:
                flush()
            if slot:
                current = current or {"severity": section, "status": "open"}
                if slot == "file":
                    match = _PATH_RE.search(value)
                    current["file"] = match.group(1) if match else value
                    if match and match.group(2):
                        current["line"] = int(match.group(2))
                else:
                    current[slot] = value
            continue
        inline = _SEV_RE.search(line.upper()) if line.startswith(("-", "*", "|")) else None
        path = _PATH_RE.search(line) if inline else None
        if inline and path and ("/" in path.group(1) or path.group(2)):
            flush()
            item: dict[str, Any] = {"severity": _norm_severity(inline.group(1)), "status": "open",
                                    "file": path.group(1), "message": _inline_message(line, inline.group(0), path.group(0))}
            if path.group(2):
                item["line"] = int(path.group(2))
            current = item
            flush()
    flush()
    return {"schema_version": SCHEMA_VERSION, "source": source, "findings": findings}


def _inline_message(line: str, severity: str, path: str) -> str:
    text = re.sub(r"(?i)\b" + re.escape(severity) + r"\b", "", line, count=1).replace(path, "", 1)
    return re.sub(r"[`*|·—]+", " ", text).strip(" -:")


def validate_findings(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return ["findings.json debe ser un objeto"]
    problems: list[str] = []
    if data.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"schema_version: debe ser {SCHEMA_VERSION}")
    if data.get("source") not in SOURCES:
        problems.append(f"source: uno de {list(SOURCES)}")
    items = data.get("findings")
    if not isinstance(items, list):
        return [*problems, "findings: debe ser una lista"]
    seen: set[str] = set()
    for index, item in enumerate(items):
        where = f"findings[{index}]"
        if not isinstance(item, dict):
            problems.append(f"{where}: debe ser un objeto")
            continue
        if item.get("severity") not in SEVERITIES:
            problems.append(f"{where}.severity: uno de {list(SEVERITIES)}")
        if item.get("status") not in ("open", "resolved"):
            problems.append(f"{where}.status: open|resolved")
        if not isinstance(item.get("file"), str) or not isinstance(item.get("message"), str):
            problems.append(f"{where}: file y message son cadenas")
        fid = item.get("id")
        if not isinstance(fid, str) or not fid or fid in seen:
            problems.append(f"{where}.id: obligatorio y único")
        else:
            seen.add(fid)
    return problems


def load_findings(path: Path, source: str | None = None) -> dict[str, Any]:
    """Lee findings.json o, si es un informe md antiguo, lo convierte (parser de compatibilidad)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise ValidationError([f"no se pudo leer {path}: {exc}"]) from exc
    if Path(path).suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValidationError([f"{path}: JSON no válido: {exc}"]) from exc
        problems = validate_findings(data)
        if problems:
            raise ValidationError(problems)
        return data
    if source not in SOURCES:
        raise ValidationError([f"informe md: indica --source ({', '.join(SOURCES)})"])
    return parse_legacy_markdown(text, source)


class DecisionStore:
    """Decisiones y excepciones aprobadas persistidas en el run; recuperables al reanudar."""

    def __init__(self, run_dir: Path) -> None:
        self.path = Path(run_dir) / "decisions.json"

    def _load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"schema_version": 1, "decisions": {}, "exceptions": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("decisions", {}), dict):
                raise TypeError("decisions debe ser un objeto")
            exceptions = data.get("exceptions", {})
            if not isinstance(exceptions, dict) or any(not isinstance(value, dict) for value in exceptions.values()):
                raise ValueError("exceptions debe ser un objeto de excepciones")
            return data
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise ValidationError([f"decisions.json ilegible: {exc}"]) from exc

    def load(self) -> dict[str, dict[str, Any]]:
        return self._load().get("decisions", {})

    def load_exceptions(self) -> dict[str, dict[str, Any]]:
        return self._load().get("exceptions", {})

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def record(self, finding_id: str, decision: str, justification: str = "") -> dict[str, Any]:
        if decision not in DECISIONS:
            raise ValidationError([f"decisión no válida: {decision!r} (una de {list(DECISIONS)})"])
        if decision != "fix" and len(justification.strip()) < 10:
            raise ValidationError([f"'{decision}' exige una justificación (mínimo 10 caracteres)"])
        data = self._load()
        decisions = data.get("decisions", {})
        decisions[finding_id] = {"decision": decision, "justification": justification.strip(),
                                 "decided_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        data["decisions"] = decisions
        self._save(data)
        return decisions[finding_id]

    def record_exception(self, finding_id: str, exception: dict[str, Any]) -> dict[str, Any]:
        required = ("justification", "approved_by", "approval_id", "approved_at", "expires_at")
        if any(not isinstance(exception.get(field), str) or not exception[field].strip() for field in required):
            raise ValidationError(["la excepción requiere justificación, aprobador, aprobación y caducidad"])
        try:
            expiry = datetime.fromisoformat(exception["expires_at"])
            if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
                raise ValueError("la aprobación caducó")
        except ValueError as exc:
            raise ValidationError([f"expires_at no válido: {exc}"]) from exc
        data = self._load()
        exceptions = data.get("exceptions", {})
        exceptions[finding_id] = exception
        data["exceptions"] = exceptions
        self._save(data)
        return exception


def evaluate_findings(data: dict[str, Any], decisions: dict[str, dict[str, Any]],
                      exceptions: dict[str, dict[str, Any]] | None = None,
                      now: datetime | None = None) -> dict[str, Any]:
    """Legacy sin regresión no bloquea; HIGH/MEDIUM nuevos exigen excepción aprobada."""
    moment = now or datetime.now(timezone.utc)
    exceptions = exceptions or {}
    open_items = [f for f in data["findings"] if f["status"] == "open"]
    active_exceptions: dict[str, dict[str, Any]] = {}
    expired_exceptions: list[str] = []
    for finding_id, exception in exceptions.items():
        try:
            valid = (isinstance(exception, dict) and exception.get("justification") and exception.get("approved_by")
                     and exception.get("approval_id") and exception.get("approved_at")
                     and datetime.fromisoformat(exception["expires_at"]) > moment)
        except (KeyError, TypeError, ValueError):
            valid = False
        if valid:
            active_exceptions[finding_id] = exception
        else:
            expired_exceptions.append(finding_id)
    def is_legacy_baseline(finding: dict[str, Any]) -> bool:
        analyzer_baseline = finding.get("origin") == "analyzer" and finding.get("legacy_baseline")
        verified_manual_baseline = (
            finding.get("origin") == "manual"
            and finding.get("legacy_baseline")
            and finding.get("legacy_baseline_verified")
        )
        return bool(analyzer_baseline or verified_manual_baseline)

    blocking = [f for f in open_items if f["severity"] in BLOCKING
                and not is_legacy_baseline(f)
                and f["id"] not in active_exceptions]
    undecided = [f for f in open_items if f["severity"] not in BLOCKING and f["id"] not in decisions]
    counts = {s: sum(1 for f in open_items if f["severity"] == s) for s in SEVERITIES}
    return {"counts": counts, "blocking": [f["id"] for f in blocking],
            "pending_decisions": [f["id"] for f in undecided],
            "legacy_baseline": [f["id"] for f in open_items
                                if is_legacy_baseline(f)],
            "approved_exceptions": [{**exception, "id": finding_id} for finding_id, exception in active_exceptions.items()
                                    if any(f["id"] == finding_id and f["severity"] in BLOCKING for f in open_items)],
            "expired_exceptions": expired_exceptions,
            "passed": not blocking and not undecided}
