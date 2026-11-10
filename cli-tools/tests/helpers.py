from __future__ import annotations

from typing import Any
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from devtools.runtime import machine

HASH = "sha256:" + "a" * 64


def evidence(gate_id: str, status: str = "passed", **overrides: Any) -> dict[str, Any]:
    data = {
        "gate_id": gate_id,
        "status": status,
        "tool": "pytest",
        "inputs_hash": HASH,
        "started_at": "2026-10-09T10:00:00+00:00",
        "finished_at": "2026-10-09T10:00:05+00:00",
        "summary": f"{gate_id} {status}",
    }
    data.update(overrides)
    return data


def approve(service: Any, run_id: str, action: str, params_hash: str = HASH) -> dict[str, Any]:
    """Solicita y concede una aprobación como lo haría una persona (los tests saltan el terminal interactivo)."""
    pending = service.request_approval(run_id, action, params_hash, "test")
    return service.decide_approval(run_id, pending["id"], True, {"user": "tester", "interactive": True})


def walk_to(service: Any, run_id: str, target: str, gate_overrides: dict[str, dict[str, Any]] | None = None) -> None:
    """Supera steps con evidencia válida y las aprobaciones que haga falta hasta llegar a `target`."""
    while service.get(run_id).current_state != target:
        state = service.get(run_id)
        if state.current_state == "INIT.READY" and state.execution_mode is None:
            state = service.set_execution_mode(run_id, "auto")
        extra: dict[str, Any] = {}
        options = machine.allowed_next(state.current_state, "passed")
        if len(options) > 1:
            extra["next_state"] = options[0]
        for action in machine.approvals_required(state.current_state, state.approval_requirements):
            params = (machine.area_transition_hash(
                run_id, state.current_state, extra.get("next_state"),
                state.execution_mode if state.current_state == "INIT.READY" else None,
            )
                      if action == "area_transition" else HASH)
            approve(service, run_id, action, params)
            extra.setdefault("approval_params", {})[action] = params
        if state.current_state == "INIT.WORK_ITEM":
            work_item_id = state.work_item_id.removeprefix("US-").lstrip("#")
            service.record_backlog_transition(
                run_id, work_item_id, "gitlab", "IN-PROGRESS", ["IN-PROGRESS"],
                "IN-PROGRESS", "BACKLOG",
            )
        if state.current_state == "INT.MERGE":
            service.record_merge_result(
                run_id, "gitlab", "1", "https://gitlab.example/merge_requests/1", state.branch,
                "develop", "a" * 40, True,
            )
            service.record_backlog_testing(
                run_id, state.work_item_id, ["TESTING"], "IN-PROGRESS", "TESTING",
            )
        service.checkpoint(run_id, result(run_id, state.current_state, gate_overrides=gate_overrides, **extra))
    if target == "DEV.PREPARE" and service.get(run_id).execution_mode is None:
        service.set_execution_mode(run_id, "auto")


def result(run_id: str, state: str, status: str = "passed", gates: list[str] | None = None,
           gate_overrides: dict[str, dict[str, Any]] | None = None, **extra: Any) -> dict[str, Any]:
    gate_ids = machine.DEFAULT_REQUIREMENTS.get(state, ()) if gates is None else gates
    payload: dict[str, Any] = {
        "run_id": run_id,
        "state": state,
        "status": status,
        "summary": f"{state} {status}",
        "evidence": [evidence(g, **(gate_overrides or {}).get(g, {})) for g in gate_ids],
    }
    payload.update(extra)
    return payload


def manual_package(root: Path, state: Any, plan: dict[str, Any], kind: str,
                   case_ids: list[str]) -> Path:
    from devtools.runtime.git import GitPort
    from devtools.runtime.manualevidence import digest
    from devtools.runtime.workspace import diff_hash

    directory = root / ".devkit" / "manual-fixture"
    directory.mkdir(parents=True, exist_ok=True)

    def artifact(name: str, content: bytes) -> dict[str, Any]:
        (directory / name).write_bytes(content)
        return {"path": name, "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content)}

    executed = datetime.now(timezone.utc) - timedelta(seconds=5)
    environment = {"environment_id": "stage", "device": "simulator-1", "os": "iOS 18.0",
                   "target_version": "app:1.2.3"}
    build = {"build_id": "build-123", "app_id": "org.example.app", "version": "1.2.3",
             "configuration": "Debug", "source_commit": GitPort(root).head(),
             "source_hash": diff_hash(root, "HEAD")}
    build["binary"] = artifact("app.bin", b"synthetic test binary")
    build["build_record"] = artifact("build.log", b"synthetic build record for build-123")
    build["installation_record"] = artifact("installation.log", b"synthetic deployment record for build-123")
    provenance = {key: build[key] for key in ("build_id", "app_id", "version", "configuration", "source_commit", "source_hash")}
    provenance.update(binary_sha256=build["binary"]["sha256"], record_sha256=build["build_record"]["sha256"])
    build["provenance"] = artifact("provenance.json", json.dumps(provenance).encode())
    installation = {key: build[key] for key in ("build_id", "app_id", "version")}
    installation.update(environment, binary_sha256=build["binary"]["sha256"],
                        record_sha256=build["installation_record"]["sha256"],
                        installed_at=(executed - timedelta(seconds=10)).isoformat())
    build["installation"] = artifact("installation.json", json.dumps(installation).encode())
    proof = artifact("proof.png", b"synthetic anonymized capture")
    report = {"schema_version": 1, "kind": kind, "run_id": state.run_id, "state": state.current_state,
              "actor": "manual-tester", "executed_at": executed.isoformat(), "anonymized": True,
              "plan_hash": digest(plan), "environment": environment, "build": build,
              "cases": [{"id": case_id, "expected": "Expected screen", "actual": "Expected screen",
                         "result": "passed", "artifacts": [proof]} for case_id in case_ids]}
    path = directory / "input.json"
    path.write_text(json.dumps(report))
    return path
