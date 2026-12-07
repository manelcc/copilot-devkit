from __future__ import annotations

import json
import threading
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest
from devtools.runtime.errors import (
    LockError,
    NotFound,
    ValidationError,
    VersionConflict,
)
from devtools.runtime.models import RunState
from devtools.runtime.store import FileStateStore


def _state(run_id: str = "us-1-20261009-abc123") -> RunState:
    return RunState(
        run_id=run_id, work_item_id="US-1", branch="feature/x", status="active",
        current_state="INIT.DISCOVER", created_at="t", updated_at="t",
    )


def test_create_and_load_roundtrip(store: FileStateStore):
    store.create(_state())
    assert store.load("us-1-20261009-abc123").work_item_id == "US-1"
    assert store.list_ids() == ["us-1-20261009-abc123"]


def test_create_twice_fails(store: FileStateStore):
    store.create(_state())
    with pytest.raises(FileExistsError):
        store.create(_state())


def test_load_missing_run(store: FileStateStore):
    with pytest.raises(NotFound):
        store.load("no-existe-1")


@pytest.mark.parametrize("bad", ["../evil", "A/B", "x", "run id", ""])
def test_run_id_cannot_escape_the_store(store: FileStateStore, bad: str):
    with pytest.raises(ValidationError):
        store.load(bad)


def test_save_bumps_version_and_leaves_no_temp_file(store: FileStateStore):
    state = _state()
    store.create(state)
    state.current_state = "INIT.STACK_DETECT"
    store.save(state, expected_version=0)
    assert store.load(state.run_id).version == 1
    assert not list(Path(store.root, state.run_id).glob("*.tmp"))


def test_stale_save_is_rejected(store: FileStateStore):
    state = _state()
    store.create(state)
    store.save(state, expected_version=0)
    with pytest.raises(VersionConflict):
        store.save(state, expected_version=0)


def test_corrupt_state_is_reported_not_swallowed(store: FileStateStore):
    store.create(_state())
    (store.root / "us-1-20261009-abc123" / "state.json").write_text("{no json", encoding="utf-8")
    with pytest.raises(ValidationError):
        store.load("us-1-20261009-abc123")


def test_events_are_appended_as_json_lines(store: FileStateStore):
    store.create(_state())
    store.append_event("us-1-20261009-abc123", {"type": "a"})
    store.append_event("us-1-20261009-abc123", {"type": "b"})
    assert [e["type"] for e in store.read_events("us-1-20261009-abc123")] == ["a", "b"]
    raw = (store.root / "us-1-20261009-abc123" / "events.jsonl").read_text().splitlines()
    assert all(json.loads(line) for line in raw)


def test_lock_blocks_a_second_holder(store: FileStateStore):
    store.create(_state())
    entered = threading.Event()
    release = threading.Event()

    def holder():
        with store.lock("us-1-20261009-abc123"):
            entered.set()
            release.wait(5)

    thread = threading.Thread(target=holder)
    thread.start()
    assert entered.wait(5)
    with pytest.raises(LockError), store.lock("us-1-20261009-abc123", wait_seconds=0.2):
        pass
    release.set()
    thread.join()
    with store.lock("us-1-20261009-abc123", wait_seconds=1):
        pass


def _increment(args: tuple[str, str]) -> None:
    root, run_id = args
    local = FileStateStore(Path(root))
    with local.lock(run_id, wait_seconds=30):
        state = local.load(run_id)
        state.pending_items.append("x")
        local.save(state, state.version)


def test_concurrent_processes_never_lose_updates(store: FileStateStore):
    store.create(_state())
    with ProcessPoolExecutor(max_workers=6) as pool:
        list(pool.map(_increment, [(str(store.root), "us-1-20261009-abc123")] * 12))
    final = store.load("us-1-20261009-abc123")
    assert len(final.pending_items) == 12
    assert final.version == 12
