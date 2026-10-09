from __future__ import annotations

from datetime import datetime


def build_evidence(gate_id: str, passed: bool, tool: str, inputs_hash: str, started: datetime,
                   finished: datetime, summary: str, artifact_uri: str | None = None) -> dict:
    """Evidencia con el esquema común del runtime (`Evidence` en models.py)."""
    evidence = {
        "gate_id": gate_id,
        "status": "passed" if passed else "failed",
        "tool": tool,
        "inputs_hash": inputs_hash,
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": finished.isoformat(timespec="seconds"),
        "exit_code": 0 if passed else 1,
        "summary": summary,
    }
    if artifact_uri:
        evidence["artifact_uri"] = artifact_uri
    return evidence
