from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .errors import DevkitRuntimeError
from .models import TERMINAL_RUN_STATUSES
from .store import FileStateStore

logger = logging.getLogger(__name__)


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def prune_candidates(store: FileStateStore, older_than_days: int, now: datetime | None = None) -> list[dict[str, Any]]:
    """Runs terminales (completed/aborted) cuya última actualización supera la ventana.

    Los runs activos, pausados o bloqueados nunca son candidatos.
    """
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=older_than_days)
    found: list[dict[str, Any]] = []
    for run_id in store.list_ids():
        try:
            state = store.load(run_id)
            updated = _parse(state.updated_at)
        except (DevkitRuntimeError, OSError, ValueError, TypeError, KeyError) as exc:
            logger.warning("Se omite el run ilegible %s durante la retención: %s", run_id, exc)
            continue
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        if state.status in TERMINAL_RUN_STATUSES and updated < cutoff:
            found.append({"run_id": run_id, "status": state.status, "updated_at": state.updated_at})
    return found


def prune(store: FileStateStore, older_than_days: int, apply: bool, now: datetime | None = None) -> list[dict[str, Any]]:
    """Devuelve los candidatos; solo borra el directorio del run si `apply` es True."""
    candidates = prune_candidates(store, older_than_days, now)
    if apply:
        root = Path(store.root).resolve()
        for item in candidates:
            target = (root / item["run_id"]).resolve()
            if target.parent == root and target.is_dir():
                shutil.rmtree(target)
    return candidates
