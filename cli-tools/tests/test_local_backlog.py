from __future__ import annotations

import json
from datetime import datetime, timezone

from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime import gates, machine
from devtools.runtime.models import Evidence, RunState, StepResult
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore


def _work_item(path, state: str = "IN-PROGRESS") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""---
id: US-004
title: Mantener colaboradores y región
source: backlog local
validated_by: Manel Cabezas
state: {state}
---

## Criterios de aceptación
1. Alta de colaborador con región y tecnología.
""",
        encoding="utf-8",
    )


def _run_at_work_item(root) -> tuple[RunService, RunState]:
    store = FileStateStore(root / ".devkit" / "runs")
    service = RunService(store)
    state = service.start("US-004", "feature/US-004-colaboradores", ProjectSettings())
    state.current_state = "INIT.WORK_ITEM"
    store.save(state, state.version)
    return service, store.load(state.run_id)


def test_local_start_records_markdown_backlog_status(tmp_path) -> None:
    service, state = _run_at_work_item(tmp_path)
    story = tmp_path / "backlog" / "US-004.md"
    _work_item(story)

    result = CliRunner().invoke(main, [
        "backlog", "local-start", "US-004",
        "--project-dir", str(tmp_path),
        "--run-id", state.run_id,
        "--manual-file", str(story),
        "--evidence",
    ])

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["gate_id"] == "backlog_in_progress"
    transition = service.get(state.run_id).backlog_transition
    assert transition["provider"] == "local"
    assert transition["validated_by"] == "Manel Cabezas"
    assert transition["verification"] == "local_file"


def test_local_backlog_transition_satisfies_work_item_gate(tmp_path) -> None:
    service, state = _run_at_work_item(tmp_path)
    service.record_local_backlog_transition(
        state.run_id, "US-004", "backlog/US-004.md", "Manel Cabezas", "sha256:story",
    )
    state = service.get(state.run_id)
    now = datetime.now(timezone.utc).isoformat()
    evidence = tuple(
        Evidence(
            gate_id=gate_id,
            status="passed",
            tool="test",
            inputs_hash="sha256:" + "0" * 64,
            started_at=now,
            finished_at=now,
            summary="valid",
        )
        for gate_id in machine.required_gates("INIT.WORK_ITEM", state.requirements)
    )
    result = StepResult(
        run_id=state.run_id,
        state="INIT.WORK_ITEM",
        status="passed",
        summary="local work item verified",
        evidence=evidence,
        next_state="INIT.BASELINE",
    )

    assert gates.evaluate(state, result, datetime.now(timezone.utc)) == []


def test_local_start_rejects_story_not_in_progress(tmp_path) -> None:
    _, state = _run_at_work_item(tmp_path)
    story = tmp_path / "backlog" / "US-004.md"
    _work_item(story, "BACKLOG")

    result = CliRunner().invoke(main, [
        "backlog", "local-start", "US-004",
        "--project-dir", str(tmp_path),
        "--run-id", state.run_id,
        "--manual-file", str(story),
        "--evidence",
    ])

    assert result.exit_code != 0
    assert "IN-PROGRESS" in result.output
