from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from devtools.runtime.access import OP_READ, RULES_RELATIVE_PATH, AccessRules
from devtools.runtime.redact import redact

SCHEMA_VERSION = 1
DEFAULT_BUDGET_BYTES = 120_000
MAX_FILE_BYTES = 16_000
_DOC_NAMES = ("README.md", "README", "CONTRIBUTING.md", "ARCHITECTURE.md", "AGENTS.md")


def candidate_sources(inventory: dict[str, Any], extra: list[str]) -> list[tuple[str, str]]:
    """Ficheros candidatos con su motivo, de más a menos relevante; el orden decide qué entra en el presupuesto."""
    ordered: list[tuple[str, str]] = [(name, "documentación del proyecto") for name in _DOC_NAMES]
    ordered += [(path, "fichero de build") for path in inventory.get("build", {}).get("markers", [])]
    ordered += [(path, "dependencias") for path in inventory.get("build", {}).get("dependency_files", [])]
    ordered += [(path, "configuración de calidad") for path in inventory.get("quality_config", [])]
    ordered += [(path, "integración continua") for path in inventory.get("ci", [])]
    ordered += [(path, "propietarios de código") for path in inventory.get("codeowners", [])]
    ordered += [(path, "plantilla de MR") for path in inventory.get("merge_request_templates", [])]
    ordered += [(path, "solicitado explícitamente") for path in extra]
    seen: set[str] = set()
    result = []
    for path, reason in ordered:
        if path not in seen:
            seen.add(path)
            result.append((path, reason))
    return result


def build_context(project_dir: Path, inventory: dict[str, Any], detection: dict[str, Any], extra: list[str] | None = None,
                  budget_bytes: int = DEFAULT_BUDGET_BYTES) -> dict[str, Any]:
    """Contexto con presupuesto y trazabilidad: qué se leyó, qué se excluyó y por qué. Lo oculto no se lee."""
    root = project_dir.resolve()
    rules_path = root / RULES_RELATIVE_PATH
    rules = AccessRules(root, rules_path.read_text(encoding="utf-8") if rules_path.is_file() else "")
    sources: list[dict[str, Any]] = []
    excluded: list[dict[str, str]] = []
    used = 0
    for rel, reason in candidate_sources(inventory, extra or []):
        path = root / rel
        if not path.is_file():
            if reason == "solicitado explícitamente":
                excluded.append({"path": rel, "reason": "no existe"})
            continue
        decision = rules.evaluate(rel, OP_READ)
        if not decision.allowed:
            excluded.append({"path": rel, "reason": decision.reason})
            continue
        raw = path.read_bytes()
        remaining = budget_bytes - used
        if remaining <= 0:
            excluded.append({"path": rel, "reason": "presupuesto agotado"})
            continue
        take = min(len(raw), MAX_FILE_BYTES, remaining)
        text, redactions = redact(raw[:take].decode("utf-8", errors="replace"))
        used += take
        sources.append({
            "path": rel, "reason": reason, "bytes_total": len(raw), "bytes_read": take,
            "truncated": take < len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
            "redactions": redactions, "excerpt": text,
        })
    return {
        "schema_version": SCHEMA_VERSION,
        "modules": [
            {"path": m["path"], "profile": m["profile"], "languages": m["languages"], "confidence": m["confidence"]}
            for m in detection["modules"]
        ],
        "budget": {"limit_bytes": budget_bytes, "used_bytes": used},
        "sources": sources,
        "excluded": excluded,
    }


def context_hash(context: dict[str, Any]) -> str:
    digest = hashlib.sha256()
    for source in context["sources"]:
        digest.update(f"{source['path']}\0{source['sha256']}\0{source['bytes_read']}\n".encode())
    return "sha256:" + digest.hexdigest()
