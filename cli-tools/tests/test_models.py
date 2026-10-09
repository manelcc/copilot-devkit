from __future__ import annotations

import pytest

from devtools.runtime.errors import ValidationError
from devtools.runtime.models import Evidence, RunState, StepResult

from .helpers import HASH, evidence, result


def _parse_evidence(data):
    problems: list[str] = []
    parsed = Evidence.parse(data, "e", problems)
    return parsed, problems


def test_valid_evidence_parses():
    parsed, problems = _parse_evidence(evidence("build", exit_code=0, tool_version="8.5"))
    assert problems == [] and parsed is not None and parsed.exit_code == 0


@pytest.mark.parametrize(
    "override, fragment",
    [
        ({"inputs_hash": "abc"}, "inputs_hash"),
        ({"inputs_hash": "sha256:" + "G" * 64}, "inputs_hash"),
        ({"status": "ok"}, "status"),
        ({"tool": " "}, "tool"),
        ({"started_at": "ayer"}, "started_at"),
        ({"finished_at": "2026-10-09T09:00:00+00:00"}, "anterior"),
        ({"exit_code": "0"}, "exit_code"),
        ({"exit_code": True}, "exit_code"),
    ],
)
def test_invalid_evidence_is_rejected(override, fragment):
    parsed, problems = _parse_evidence(evidence("build", **override))
    assert parsed is None
    assert any(fragment in p for p in problems)


def test_step_result_collects_all_problems():
    with pytest.raises(ValidationError) as caught:
        StepResult.parse({"run_id": "", "state": "x", "status": "weird", "summary": "s",
                          "evidence": [{"gate_id": "g"}]})
    text = " ".join(caught.value.problems)
    assert "run_id" in text and "status" in text and "evidence[0]" in text


def test_blocked_requires_blocker_and_blocker_only_when_blocked():
    with pytest.raises(ValidationError):
        StepResult.parse(result("r-1", "INIT.DISCOVER", "blocked", gates=[]))
    ok = StepResult.parse(
        result("r-1", "INIT.DISCOVER", "blocked", gates=[], blocker={"code": "x", "description": "y"})
    )
    assert ok.blocker == {"code": "x", "description": "y"}
    with pytest.raises(ValidationError):
        StepResult.parse(result("r-1", "INIT.DISCOVER", "passed", blocker={"code": "x", "description": "y"}))


def test_step_result_must_be_an_object():
    with pytest.raises(ValidationError):
        StepResult.parse([])


def test_run_state_rejects_unknown_schema_version():
    with pytest.raises(ValidationError) as caught:
        RunState.from_dict({"schema_version": 99})
    assert "schema_version" in str(caught.value)


def test_run_state_roundtrip(settings, service):
    state = service.start("US-1", "feature/x", settings)
    again = RunState.from_dict(state.to_dict())
    assert again == state
    assert HASH.startswith("sha256:")
