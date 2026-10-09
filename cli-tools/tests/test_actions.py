from __future__ import annotations

import pytest

from devtools.runtime.errors import NotFound, TransitionError, ValidationError

from .helpers import walk_to

SHA_A = "a" * 40


@pytest.fixture
def run_id(service, settings) -> str:
    return service.start("US-1", "feature/x", settings).run_id


def test_recording_is_idempotent_by_key(service, store, run_id):
    first = service.record_action(run_id, "commit", "commit:abc", ref=SHA_A)
    second = service.record_action(run_id, "commit", "commit:abc", ref=SHA_A)
    assert first["duplicate"] is False and second["duplicate"] is True
    assert len(store.read_actions(run_id)) == 1


def test_same_key_with_another_type_or_ref_is_a_conflict(service, run_id):
    service.record_action(run_id, "commit", "k1", ref=SHA_A)
    with pytest.raises(TransitionError, match="otro tipo o referencia"):
        service.record_action(run_id, "push", "k1")
    with pytest.raises(TransitionError):
        service.record_action(run_id, "commit", "k1", ref="b" * 40)


@pytest.mark.parametrize(
    "kind, key, ref",
    [("deploy", "k", None), ("commit", "con espacios", None), ("commit", "k", "no-es-sha"), ("mr", "k", "x" * 300)],
)
def test_invalid_actions_are_rejected(service, run_id, kind, key, ref):
    with pytest.raises(ValidationError):
        service.record_action(run_id, kind, key, ref=ref)


def test_find_action(service, run_id):
    assert service.find_action(run_id, "k") is None
    service.record_action(run_id, "mr", "mr:us-1", ref="!42")
    assert service.find_action(run_id, "mr:us-1")["ref"] == "!42"
    with pytest.raises(NotFound):
        service.find_action("no-existe-1", "k")


def test_actions_are_audited_with_their_step(service, store, run_id):
    walk_to(service, run_id, "INIT.CONFIG")
    action = service.record_action(run_id, "comment", "c1", details="nota")
    assert action["state"] == "INIT.CONFIG"
    assert any(e["type"] == "action_recorded" for e in store.read_events(run_id))
