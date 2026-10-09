from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore


@pytest.fixture
def store(tmp_path: Path) -> FileStateStore:
    return FileStateStore(tmp_path / ".devkit" / "runs")


@pytest.fixture
def service(store: FileStateStore) -> RunService:
    ticks = iter(range(10_000))
    return RunService(store, clock=lambda: datetime(2026, 10, 9, 10, 0, next(ticks) % 60, tzinfo=timezone.utc))


@pytest.fixture
def settings() -> ProjectSettings:
    return ProjectSettings()
