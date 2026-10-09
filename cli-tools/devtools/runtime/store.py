from __future__ import annotations

import contextlib
import json
import os
import socket
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Protocol

from .errors import LockError, NotFound, ValidationError, VersionConflict
from .models import RUN_ID_RE, RunState
from .redact import redact_json

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
    import msvcrt


class StateStore(Protocol):
    def create(self, state: RunState) -> None: ...
    def load(self, run_id: str) -> RunState: ...
    def save(self, state: RunState, expected_version: int) -> None: ...
    def append_event(self, run_id: str, event: dict[str, Any]) -> None: ...
    def list_ids(self) -> list[str]: ...
    def lock(self, run_id: str, wait_seconds: float = 5.0) -> contextlib.AbstractContextManager[None]: ...


class FileStateStore:
    """Estado en `<root>/<run_id>/state.json` y eventos en `events.jsonl` (ADR-002)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _dir(self, run_id: str) -> Path:
        if not RUN_ID_RE.match(run_id):
            raise ValidationError([f"run_id inválido: {run_id!r}"])
        return self.root / run_id

    def create(self, state: RunState) -> None:
        directory = self._dir(state.run_id)
        directory.mkdir(parents=True, exist_ok=False)
        (directory / "artifacts").mkdir()
        self._write_state(directory, state)

    def load(self, run_id: str) -> RunState:
        path = self._dir(run_id) / "state.json"
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise NotFound(f"no existe el run {run_id!r}") from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValidationError([f"state.json corrupto en {run_id!r}: {exc}"]) from exc
        return RunState.from_dict(data)

    def save(self, state: RunState, expected_version: int) -> None:
        directory = self._dir(state.run_id)
        current = self.load(state.run_id)
        if current.version != expected_version:
            raise VersionConflict(
                f"el run {state.run_id!r} cambió (versión {current.version}, esperada {expected_version})"
            )
        state.version = expected_version + 1
        self._write_state(directory, state)

    def _write_state(self, directory: Path, state: RunState) -> None:
        tmp = directory / "state.json.tmp"
        payload = json.dumps(state.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, directory / "state.json")

    def append_event(self, run_id: str, event: dict[str, Any]) -> None:
        path = self._dir(run_id) / "events.jsonl"
        clean, _ = redact_json(event)
        line = json.dumps(clean, ensure_ascii=False, sort_keys=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def read_events(self, run_id: str) -> list[dict[str, Any]]:
        path = self._dir(run_id) / "events.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def append_action(self, run_id: str, action: dict[str, Any]) -> None:
        path = self._dir(run_id) / "external-actions.jsonl"
        clean, _ = redact_json(action)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(clean, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def read_actions(self, run_id: str) -> list[dict[str, Any]]:
        path = self._dir(run_id) / "external-actions.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def list_ids(self) -> list[str]:
        if not self.root.exists():
            return []
        return sorted(p.name for p in self.root.iterdir() if (p / "state.json").exists())

    @contextlib.contextmanager
    def lock(self, run_id: str, wait_seconds: float = 5.0) -> Iterator[None]:
        directory = self._dir(run_id)
        if not directory.exists():
            raise NotFound(f"no existe el run {run_id!r}")
        handle = open(directory / ".lock", "a+")
        deadline = time.monotonic() + wait_seconds
        try:
            while True:
                try:
                    _try_lock(handle)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise LockError(f"el run {run_id!r} está bloqueado por otro proceso") from None
                    time.sleep(0.05)
            handle.seek(0)
            handle.truncate()
            handle.write(f"{socket.gethostname()}:{os.getpid()}\n")
            handle.flush()
            try:
                yield
            finally:
                _unlock(handle)
        finally:
            handle.close()


def _try_lock(handle: Any) -> None:
    if fcntl is not None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:  # pragma: no cover - Windows
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)


def _unlock(handle: Any) -> None:
    if fcntl is not None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    else:  # pragma: no cover - Windows
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
