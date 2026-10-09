from __future__ import annotations

import fnmatch
import re
import secrets
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from . import gates, machine
from .errors import NotFound, PolicyViolation, TransitionError, ValidationError
from .models import (
    RUN_ABORTED,
    RUN_ACTIVE,
    RUN_BLOCKED,
    RUN_COMPLETED,
    RUN_PAUSED,
    TERMINAL_RUN_STATUSES,
    RunState,
    StepResult,
)
from .projectconfig import ProjectSettings
from .store import FileStateStore

Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def is_protected_branch(branch: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(branch, pattern) for pattern in patterns)


class RunService:
    def __init__(self, store: FileStateStore, clock: Clock | None = None) -> None:
        self.store = store
        self._clock = clock or _utc_now

    def _now(self) -> str:
        return self._clock().isoformat(timespec="seconds")

    def _event(self, state: RunState, kind: str, **payload: Any) -> dict[str, Any]:
        return {
            "ts": self._now(),
            "run_id": state.run_id,
            "type": kind,
            "state": state.current_state,
            "payload": payload,
        }

    # -- creación ---------------------------------------------------------

    def start(self, work_item_id: str, branch: str, settings: ProjectSettings) -> RunState:
        if not settings.agent.enabled:
            raise PolicyViolation("el agente está desactivado en este proyecto (agent.enabled: false)")
        work_item_id = work_item_id.strip()
        branch = branch.strip()
        if not work_item_id or len(work_item_id) > 64:
            raise ValidationError(["work item: obligatorio y de hasta 64 caracteres"])
        if not branch:
            raise ValidationError(["rama: obligatoria"])
        if is_protected_branch(branch, settings.protected_branches):
            raise PolicyViolation(
                f"la rama '{branch}' está protegida: el trabajo debe hacerse en una rama de feature"
            )
        now = self._now()
        slug = re.sub(r"[^a-z0-9]+", "-", work_item_id.lower()).strip("-") or "run"
        run_id = f"{slug}-{self._clock().strftime('%Y%m%d')}-{secrets.token_hex(3)}"
        state = RunState(
            run_id=run_id,
            work_item_id=work_item_id,
            branch=branch,
            status=RUN_ACTIVE,
            current_state=machine.FIRST_STATE,
            created_at=now,
            updated_at=now,
            requirements=machine.default_requirements(),
            recovery={"last_safe_checkpoint": None, "resume_hint": None},
        )
        self.store.create(state)
        self.store.append_event(run_id, self._event(state, "run_started", work_item=work_item_id, branch=branch))
        return state

    # -- checkpoints --------------------------------------------------------

    def checkpoint(self, run_id: str, payload: Any) -> RunState:
        result = StepResult.parse(payload)
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            problems = gates.evaluate(state, result)
            if problems:
                self.store.append_event(
                    run_id, self._event(state, "checkpoint_rejected", status=result.status, problems=problems)
                )
                raise TransitionError(problems)
            self._apply(state, result)
            state.updated_at = self._now()
            self.store.save(state, expected)
            last = state.checkpoints[-1] if state.checkpoints else None
            self.store.append_event(
                run_id,
                self._event(state, "checkpoint_accepted", status=result.status, checkpoint=last,
                            run_status=state.status),
            )
            return state

    def _apply(self, state: RunState, result: StepResult) -> None:
        now = self._now()
        origin = state.current_state
        checkpoint_id = f"cp-{len(state.checkpoints) + 1:04d}"
        state.checkpoints.append({"id": checkpoint_id, "state": origin, "status": result.status, "at": now})
        state.pending_items = list(result.pending_items)
        for evidence in result.evidence:
            state.gates[evidence.gate_id] = {
                "status": evidence.status,
                "inputs_hash": evidence.inputs_hash,
                "state": origin,
                "checkpoint": checkpoint_id,
                "finished_at": evidence.finished_at,
            }
        for uri in result.artifacts:
            state.artifacts.append({"uri": uri, "state": origin, "checkpoint": checkpoint_id})
        state.recovery["resume_hint"] = result.resume_hint

        if result.status == "passed":
            target = result.next_state or machine.allowed_next(origin, "passed")[0]
            state.completed_steps.append({"id": origin, "checkpoint": checkpoint_id, "at": now, "adopted": False})
            state.recovery["last_safe_checkpoint"] = checkpoint_id
            state.current_state = target
            state.attempt = 0
            if target == machine.COMPLETED:
                state.status = RUN_COMPLETED
        elif result.status == "failed":
            self._apply_failure(state, result, origin, now)
        elif result.status == "blocked":
            assert result.blocker is not None
            state.status = RUN_BLOCKED
            state.blockers.append({**result.blocker, "state": origin, "at": now})
        else:
            state.status = RUN_PAUSED

    def _apply_failure(self, state: RunState, result: StepResult, origin: str, now: str) -> None:
        options = machine.allowed_next(origin, "failed")
        if options:
            target = result.next_state or options[0]
            loops = state.loops.get(target, 0)
            if loops >= state.max_repair_cycles:
                self._block(state, origin, now, "max_repair_cycles_exceeded",
                            f"se alcanzó el máximo de {state.max_repair_cycles} ciclos de reparación")
                return
            state.loops[target] = loops + 1
            state.current_state = target
            state.attempt = 0
            return
        state.attempt += 1
        if state.attempt >= state.max_attempts:
            self._block(state, origin, now, "max_attempts_exceeded",
                        f"se alcanzó el máximo de {state.max_attempts} intentos en {origin}")

    @staticmethod
    def _block(state: RunState, origin: str, now: str, code: str, description: str) -> None:
        state.status = RUN_BLOCKED
        state.blockers.append({"code": code, "description": description, "state": origin, "at": now})

    # -- control ---------------------------------------------------------

    def pause(self, run_id: str, note: str = "") -> RunState:
        def change(state: RunState) -> None:
            if state.status != RUN_ACTIVE:
                raise TransitionError([f"solo se puede pausar un run activo (estado: {state.status})"])
            state.status = RUN_PAUSED

        return self._mutate(run_id, "run_paused", change, note=note)

    def resume(self, run_id: str, note: str = "") -> RunState:
        def change(state: RunState) -> None:
            if state.status not in (RUN_PAUSED, RUN_BLOCKED):
                raise TransitionError([f"solo se reanuda un run pausado o bloqueado (estado: {state.status})"])
            now = self._now()
            for blocker in state.blockers:
                blocker.setdefault("resolved_at", now)
                blocker.setdefault("resolution", note)
            state.status = RUN_ACTIVE
            state.attempt = 0

        return self._mutate(run_id, "run_resumed", change, note=note)

    def abort(self, run_id: str, reason: str) -> RunState:
        def change(state: RunState) -> None:
            if state.status in TERMINAL_RUN_STATUSES:
                raise TransitionError([f"el run ya está terminado (estado: {state.status})"])
            state.status = RUN_ABORTED

        return self._mutate(run_id, "run_aborted", change, reason=reason)

    def _mutate(self, run_id: str, kind: str, change: Callable[[RunState], None], **payload: Any) -> RunState:
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            change(state)
            state.updated_at = self._now()
            self.store.save(state, expected)
            self.store.append_event(run_id, self._event(state, kind, run_status=state.status, **payload))
            return state

    # -- consulta ---------------------------------------------------------

    def get(self, run_id: str) -> RunState:
        return self.store.load(run_id)

    def status(self, run_id: str) -> dict[str, Any]:
        state = self.store.load(run_id)
        area = machine.area_of(state.current_state)
        return {
            "run_id": state.run_id,
            "work_item": state.work_item_id,
            "branch": state.branch,
            "status": state.status,
            "area": area,
            "step": machine.step_of(state.current_state),
            "current_state": state.current_state,
            "attempt": state.attempt,
            "completed_steps": len(state.completed_steps),
            "pending_items": list(state.pending_items),
            "open_blockers": [b for b in state.blockers if "resolved_at" not in b],
            "last_checkpoint": state.checkpoints[-1] if state.checkpoints else None,
            "last_safe_checkpoint": state.recovery.get("last_safe_checkpoint"),
            "resume_hint": state.recovery.get("resume_hint"),
            "updated_at": state.updated_at,
            "version": state.version,
        }

    def next_info(self, run_id: str) -> dict[str, Any]:
        state = self.store.load(run_id)
        current = state.current_state
        return {
            "run_id": state.run_id,
            "current_state": current,
            "status": state.status,
            "required_gates": list(state.requirements.get(current, [])),
            "allowed_next": {
                "passed": list(machine.allowed_next(current, "passed")),
                "failed": list(machine.allowed_next(current, "failed")),
            },
            "max_attempts": state.max_attempts,
            "attempt": state.attempt,
        }

    def list_runs(self) -> list[dict[str, Any]]:
        runs = []
        for run_id in self.store.list_ids():
            try:
                runs.append(self.status(run_id))
            except (ValidationError, NotFound) as exc:
                runs.append({"run_id": run_id, "status": "invalid", "error": str(exc)})
        return sorted(runs, key=lambda r: r.get("updated_at", ""), reverse=True)

    def latest_open_run(self) -> str:
        for run in self.list_runs():
            if run.get("status") not in (*TERMINAL_RUN_STATUSES, "invalid"):
                return str(run["run_id"])
        raise NotFound("no hay ningún run abierto")
