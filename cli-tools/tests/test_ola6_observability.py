"""Ola 6: eventos, métricas, trazas y harness de evaluación (plan 08)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime import observability
from devtools.runtime.errors import ValidationError
from devtools.runtime.evals import load_scenarios, run_scenarios
from devtools.runtime.git import GitPort
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore

DATASET = Path(__file__).resolve().parents[2] / "docs" / "agentic-architecture" / "evals"
FAKE_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"  # sintético


def invoke(*args: str):
    return CliRunner().invoke(main, list(args))


@pytest.fixture
def env(tmp_path: Path) -> dict:
    subprocess.run(["git", "init", "-q", "-b", "feature/us-1"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i"],
                   cwd=tmp_path, check=True)
    service = RunService(FileStateStore(tmp_path / ".devkit" / "runs"), git=GitPort(tmp_path))
    run_id = service.start("US-1", "feature/us-1", ProjectSettings()).run_id
    return {"root": tmp_path, "service": service, "run": run_id}


def test_normalize_adds_area_step_and_correlation() -> None:
    event = observability.normalize({"ts": "2026-01-01T00:00:00+00:00", "run_id": "r1", "type": "checkpoint_accepted",
                                     "state": "QA.PLAN", "payload": {}})
    assert (event["area"], event["step"], event["category"], event["correlation_id"]) == ("QA", "PLAN", "transition", "r1")


def test_real_run_events_pass_schema_validation(env: dict) -> None:
    env["service"].pause(env["run"], "x")
    events = env["service"].store.read_events(env["run"])
    assert observability.validate_events(events) == []


def test_qa_policy_events_are_valid_and_classified_as_policy(env: dict) -> None:
    env["service"].set_qa_policy(env["run"], {"required": True, "plan_hash": "test-plan"})
    events = env["service"].store.read_events(env["run"])
    assert observability.validate_events(events) == []
    assert observability.normalize(events[-1])["category"] == "policy"
    assert invoke("run", "--project-dir", str(env["root"]), "events", env["run"], "--validate").exit_code == 0


def test_validate_detects_missing_field_and_unknown_type() -> None:
    problems = observability.validate_events([{"ts": "2026-01-01T00:00:00+00:00", "type": "zzz"}])
    assert any("run_id" in p for p in problems) and any("desconocido" in p for p in problems)


def test_metrics_are_reproducible(env: dict) -> None:
    events = env["service"].store.read_events(env["run"])
    assert observability.compute_metrics(events, "active") == observability.compute_metrics(events, "active")


def test_record_event_is_redacted_and_typed(env: dict) -> None:
    env["service"].record_event(env["run"], "tool_call", {"cmd": f"curl -H key={FAKE_KEY}"})
    raw = (env["root"] / ".devkit" / "runs" / env["run"] / "events.jsonl").read_text()
    assert FAKE_KEY not in raw and "tool_call" in raw
    with pytest.raises(ValidationError):
        env["service"].record_event(env["run"], "run_started", {})


def test_model_call_tokens_are_aggregated(env: dict) -> None:
    for tokens in (10, 5):
        env["service"].record_event(env["run"], "model_call",
                                    {"input_tokens": tokens, "output_tokens": 2, "latency_ms": 100})
    data = observability.compute_metrics(env["service"].store.read_events(env["run"]))
    assert data["tokens"] == {"input": 15, "output": 4, "calls": 2, "latency_ms": 200}


def test_cli_metrics_trace_events_and_event(env: dict) -> None:
    base = ["run", "--project-dir", str(env["root"])]
    assert invoke(*base, "event", env["run"], "--type", "policy", "--data",
                  '{"decision": "deny", "path": ".gitlab-ci.yml"}').exit_code == 0
    metrics = json.loads(invoke(*base, "metrics", env["run"], "--json").output)
    assert metrics["policy_denied"] == 1
    trace = json.loads(invoke(*base, "trace", env["run"]).output)
    assert trace["run_id"] == env["run"] and trace["areas"]
    assert invoke(*base, "events", env["run"], "--validate").exit_code == 0
    assert invoke(*base, "event", env["run"], "--type", "policy", "--data", "no-json").exit_code != 0


def test_policy_check_records_event_when_run_given(env: dict) -> None:
    result = invoke("policy", "--project-dir", str(env["root"]), "check", ".gitlab-ci.yml", "--run-id", env["run"])
    assert result.exit_code in (0, 2, 3)
    kinds = [e["type"] for e in env["service"].store.read_events(env["run"])]
    assert "policy" in kinds


def test_shipped_dataset_scores_100_percent() -> None:
    report = run_scenarios(load_scenarios(DATASET))
    assert report["total"] >= 10 and report["score"] == 1.0, report


def test_dataset_contains_no_credential_shaped_strings() -> None:
    from devtools.runtime.redact import find_secrets
    for path in DATASET.glob("*.json"):
        assert find_secrets(path.read_text()) == [], path.name


def test_broken_scenario_lowers_score_and_unknown_kind_fails() -> None:
    bad = [{"id": "x", "area": "QA", "kind": "qa_classification", "input": {"log": "boom", "attempts": ["failed"]},
            "expect": {"classification": "flaky_test"}},
           {"id": "y", "area": "QA", "kind": "nope"},
           {"id": "z", "area": "QA", "kind": "metrics"}]
    report = run_scenarios(bad)
    assert report["passed"] == 0 and report["score"] == 0.0


def test_cli_eval_gate_exit_codes(tmp_path: Path) -> None:
    assert invoke("eval", "run", "--dir", str(DATASET)).exit_code == 0
    (tmp_path / "bad.json").write_text(json.dumps([{"id": "x", "area": "QA", "kind": "nope"}]))
    assert invoke("eval", "run", "--dir", str(tmp_path)).exit_code == 1
    assert invoke("eval", "run", "--dir", str(tmp_path / "missing")).exit_code != 0
