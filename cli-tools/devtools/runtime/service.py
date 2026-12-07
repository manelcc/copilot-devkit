from __future__ import annotations

import fnmatch
import getpass
import json
import re
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import catalog, gates, machine, manualevidence, observability, unitpolicy
from . import plan as planning
from .errors import NotFound, PolicyViolation, TransitionError, ValidationError
from .git import GitPort
from .models import (
    HASH_RE,
    MULTI_REPOSITORY_SCHEMA_VERSION,
    RUN_ABORTED,
    RUN_ACTIVE,
    RUN_BLOCKED,
    RUN_COMPLETED,
    RUN_PAUSED,
    SCHEMA_VERSION,
    TERMINAL_RUN_STATUSES,
    RunState,
    StepResult,
)
from .projectconfig import DEFAULT_PROTECTED_BRANCHES, ProjectSettings
from .reconcile import BLOCKING, WARNING, Finding, Report, reconcile
from .redact import redact, redact_json
from .store import FileStateStore
from .workspace import Workspace

Clock = Callable[[], datetime]
_MAX_PLAN_PROBLEMS = 5

ACTION_TYPES = frozenset({"commit", "push", "mr", "merge", "comment", "transition"})
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_APPROVAL_ACTION_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,79}$")
DEFAULT_APPROVAL_TTL_HOURS = 24
DEV_GATES = "DEV.GATES"
UI_CONVENTIONS_GATE = "ui_conventions"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def is_protected_branch(branch: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(branch, pattern) for pattern in patterns)


class RunService:
    def __init__(self, store: FileStateStore, clock: Clock | None = None, git: GitPort | None = None) -> None:
        self.store = store
        self._clock = clock or _utc_now
        self.git = git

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

    def _git_for_run(self, run_id: str) -> tuple[GitPort | None, str | None]:
        if self.git is None:
            return None, None
        workspace = Workspace(self.git.cwd, run_id)
        if workspace.exists():
            return GitPort(workspace.path), workspace.branch
        return self.git, None

    def _head(self, run_id: str | None = None) -> str | None:
        if run_id is not None and self.store.load(run_id).repositories is not None:
            return None
        git = self.git if run_id is None else self._git_for_run(run_id)[0]
        return git.head() if git is not None and git.available() else None

    # -- creación ---------------------------------------------------------

    def start(
        self,
        work_item_id: str,
        branch: str,
        settings: ProjectSettings,
        area: str = "INIT",
        adopt: bool = False,
        reason: str = "",
        mr: str | None = None,
        pre_branch: bool = False,
        repositories: dict[str, dict[str, Any]] | None = None,
    ) -> RunState:
        if not settings.agent.enabled:
            raise PolicyViolation("el agente está desactivado en este proyecto (agent.enabled: false)")
        work_item_id = work_item_id.strip()
        branch = branch.strip()
        if not work_item_id or len(work_item_id) > 64:
            raise ValidationError(["work item: obligatorio y de hasta 64 caracteres"])
        if not branch:
            raise ValidationError(["rama: obligatoria"])
        if pre_branch and area != "INIT":
            raise ValidationError(["--pre-branch solo aplica al empezar en INIT"])
        if repositories is not None and (not repositories or area != "INIT" or adopt or pre_branch or mr):
            raise ValidationError(["un run multirrepositorio nuevo debe comenzar en INIT sin adopción"])
        if is_protected_branch(branch, settings.protected_branches) and not pre_branch:
            raise PolicyViolation(
                f"la rama '{branch}' está protegida: el trabajo debe hacerse en una rama de feature"
            )
        self._validate_entry(area, adopt, reason, mr)
        now = self._now()
        slug = re.sub(r"[^a-z0-9]+", "-", work_item_id.lower()).strip("-") or "run"
        run_id = f"{slug}-{self._clock().strftime('%Y%m%d')}-{secrets.token_hex(3)}"
        requirements = machine.default_requirements()
        if settings.ui_conventions_gate or any(
            repo.get("ui_conventions_gate") for repo in (repositories or {}).values()
        ):
            requirements[DEV_GATES].append(UI_CONVENTIONS_GATE)
        state = RunState(
            run_id=run_id,
            work_item_id=work_item_id,
            branch=branch,
            status=RUN_ACTIVE,
            current_state=machine.FIRST_STATE,
            created_at=now,
            updated_at=now,
            schema_version=MULTI_REPOSITORY_SCHEMA_VERSION if repositories is not None else SCHEMA_VERSION,
            requirements=requirements,
            approval_requirements=machine.default_approval_requirements(),
            recovery={"last_safe_checkpoint": None, "resume_hint": None},
            head_sha=None if repositories is not None else self._head(),
            unit_tests_policy=unitpolicy.build_snapshot(settings.unit_tests, settings.config_hash, now),
            repositories=repositories,
        )
        RunState.from_dict(state.to_dict())
        if adopt:
            self._adopt(state, area, reason, mr, now)
        self.store.create(state)
        kind = "run_adopted" if adopt else "run_started"
        self.store.append_event(
            run_id, self._event(state, kind, work_item=work_item_id, branch=branch, adoption=state.adoption)
        )
        return state

    @staticmethod
    def _validate_entry(area: str, adopt: bool, reason: str, mr: str | None) -> None:
        valid_areas = (*machine.AREA_ORDER, *machine.OPTIONAL_AREAS)
        if area not in valid_areas:
            raise ValidationError([f"área desconocida: {area!r} (válidas: {list(valid_areas)})"])
        if area == "INIT" and adopt:
            raise ValidationError(["no se adopta en INIT: se inicia normalmente"])
        if area != "INIT" and not adopt:
            raise ValidationError([f"entrar directamente en {area} requiere --adopt (y un motivo)"])
        if adopt and not reason.strip():
            raise ValidationError(["la adopción requiere un motivo (--reason)"])
        if mr and area not in ("INT", "QA"):
            raise ValidationError(["--mr solo aplica a las áreas INT y QA"])

    def _adopt(self, state: RunState, area: str, reason: str, mr: str | None, now: str) -> None:
        """Entra en un área dando por hechos los steps previos, pero marcados como no verificados."""
        target = machine.first_state_of(area)
        previous = machine.states_before(target)
        state.completed_steps = [
            {"id": step, "checkpoint": None, "at": now, "adopted": True} for step in previous
        ]
        state.current_state = target
        extra = list(machine.ADOPTION_REQUIREMENTS.get(area, ()))
        current = state.requirements.get(target, [])
        state.requirements[target] = list(dict.fromkeys([*current, *extra]))
        state.adoption = {
            "area": area,
            "reason": reason.strip(),
            "mr": mr,
            "adopted_by": getpass.getuser(),
            "adopted_at": now,
            "unverified_steps": previous,
            "required_evidence": extra,
        }

    # -- checkpoints --------------------------------------------------------

    def bind_branch(self, run_id: str, branch: str, settings: ProjectSettings) -> RunState:
        """Asocia al run la rama de feature creada por INIT; solo antes de salir de INIT y nunca una protegida."""
        branch = branch.strip()

        def change(state: RunState) -> None:
            if state.repositories is not None:
                raise PolicyViolation("un run multirrepositorio necesita una rama por repositorio")
            if not state.current_state.startswith("INIT."):
                raise TransitionError(["la rama solo se asocia mientras el run está en INIT"])
            if not branch or is_protected_branch(branch, settings.protected_branches):
                raise PolicyViolation(f"la rama '{branch}' no es válida: debe ser una rama de feature")
            state.branch = branch

        return self._mutate(run_id, "branch_bound", change, branch=branch)

    def set_execution_mode(self, run_id: str, mode: str) -> RunState:
        """Selects DEV execution before area transition or records a manual/agent handoff in DEV."""
        if mode not in {"manual", "auto"}:
            raise ValidationError(["el modo de desarrollo debe ser 'manual' o 'auto'"])
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            if state.status != RUN_ACTIVE:
                raise TransitionError(["el modo solo se cambia en un run activo"])
            kind = self._execution_mode_change(state, mode)
            if kind is None:
                return state
            previous = state.execution_mode
            state.execution_mode = mode
            state.updated_at = self._now()
            self.store.save(state, expected)
            self.store.append_event(
                run_id, self._event(state, kind, previous_mode=previous, execution_mode=mode)
            )
            return state

    def _execution_mode_change(self, state: RunState, mode: str) -> str | None:
        if state.current_state == "INIT.READY":
            pending = any(
                approval.get("state") == "INIT.READY" and approval.get("action") == "area_transition"
                and approval.get("status") in {gates.APPROVAL_PENDING, gates.APPROVAL_GRANTED}
                for approval in state.approvals
            )
            if state.execution_mode != mode and pending:
                raise TransitionError(["cancela o resuelve la aprobación de transición antes de cambiar el modo"])
            kind = "dev_execution_mode_selected" if state.execution_mode is None else "dev_execution_mode_changed"
        elif state.current_state in {"DEV.PREPARE", "DEV.IMPLEMENT", "DEV.GATES"}:
            kind = ("dev_manual_to_agent_handoff" if state.execution_mode == "manual" and mode == "auto"
                    else "dev_execution_mode_changed")
        else:
            raise TransitionError(["el modo inicial se elige en INIT.READY y solo cambia durante DEV"])
        if mode == "manual" and self._has_review_contract(state):
            self._verify_init_review(state, require_manual=True)
        return None if state.execution_mode == mode else kind

    @staticmethod
    def _has_review_contract(state: RunState) -> bool:
        checkpoint = state.gates.get("plan_traceability", {}).get("checkpoint")
        return bool((state.qa_policy or {}).get("plan_hash")) or any(
            artifact.get("state") == "INIT.PLAN" and artifact.get("checkpoint") == checkpoint
            for artifact in state.artifacts
        )

    def _init_review_problems(self, state: RunState, result: StepResult) -> list[str]:
        if state.current_state != "INIT.READY" or result.status != "passed":
            return []
        # Older approved runs may predate both the review artifacts and the plan QA policy.
        if not self._has_review_contract(state):
            return []
        try:
            self._verify_init_review(state, require_manual=state.execution_mode == "manual")
        except TransitionError as exc:
            return exc.problems
        return []

    def _verify_init_review(self, state: RunState, *, require_manual: bool) -> None:
        gate = state.gates.get("plan_traceability", {})
        checkpoint = gate.get("checkpoint")
        root = self.store.root.parent.parent
        paths = [
            root / artifact["uri"] for artifact in state.artifacts
            if artifact.get("state") == "INIT.PLAN" and artifact.get("checkpoint") == checkpoint
            and isinstance(artifact.get("uri"), str)
        ]
        guide_paths = [path for path in paths if path.name == "PLAN DE IMPLEMENTACIÓN MANUAL.md"]
        if require_manual and len(guide_paths) != 1:
            raise TransitionError(["el modo manual requiere la guía aprobada; regenera el plan o selecciona auto"])
        plan_data, item = self._review_inputs(paths)
        flows = self._verify_review_revision(state, plan_data, item)
        contents = planning.render_review_documents(plan_data, item, flows)
        self._verify_review_documents(paths, contents, require_manual)

    @staticmethod
    def _review_inputs(paths: list[Path]) -> tuple[dict[str, Any], dict[str, Any]]:
        plans, items = [], []
        for path in paths:
            if path.suffix.lower() != ".json":
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise TransitionError([f"no se pudo leer el artefacto de INIT.PLAN {path}: {exc}"]) from exc
            if isinstance(data, dict) and "schema_version" in data and "changes" in data:
                plans.append(data)
            elif isinstance(data, dict) and "id" in data and "acceptance_criteria" in data:
                items.append(data)
        if len(plans) != 1 or len(items) != 1:
            raise TransitionError(["INIT.PLAN debe registrar el plan aprobado y su work item"])
        return plans[0], items[0]

    @staticmethod
    def _review_criteria(item: dict[str, Any]) -> list[str]:
        criteria = item.get("acceptance_criteria")
        if not isinstance(criteria, list) or not criteria or any(
            not isinstance(criterion, dict) or not isinstance(criterion.get("id"), str) or not criterion["id"]
            for criterion in criteria
        ):
            raise TransitionError(["el work item registrado no contiene criterios de aceptación válidos"])
        return [criterion["id"] for criterion in criteria]

    def _verify_review_revision(self, state: RunState, plan_data: dict[str, Any],
                                item: dict[str, Any]) -> dict[str, Any]:
        try:
            flows = catalog.load_flows(self.store.root.parent.parent)
            digest = planning.plan_hash(planning.freeze_test_cards(plan_data, flows))
        except (catalog.CatalogError, ValidationError) as exc:
            raise TransitionError([f"no se pudo verificar el plan aprobado: {exc}"]) from exc
        approved = any(
            approval.get("action") == "plan_approval" and approval.get("status") == gates.APPROVAL_CONSUMED
            and approval.get("params_hash") == digest for approval in state.approvals
        )
        if state.gates.get("plan_traceability", {}).get("inputs_hash") != digest or not approved:
            raise TransitionError(["el plan registrado ha cambiado o no coincide con la aprobación de INIT.PLAN"])
        problems = planning.validate_plan(plan_data, self._review_criteria(item), flows, allow_legacy=True)
        if problems:
            raise TransitionError(["el plan aprobado ya no es válido: " + "; ".join(problems[:_MAX_PLAN_PROBLEMS])])
        if plan_data.get("schema_version") == planning.LEGACY_SCHEMA_VERSION and "implementation_steps" not in plan_data:
            raise TransitionError(["el plan anterior no contiene pasos para generar la guía"])
        return flows

    @staticmethod
    def _review_document_paths(paths: list[Path]) -> dict[str, list[Path]]:
        test_paths = [path for path in paths if path.name == "test-plan.md"]
        if len(test_paths) != 1:
            raise TransitionError(["INIT.PLAN debe registrar el plan de pruebas"])
        directory = test_paths[0].parent
        return {
            "test_plan": test_paths,
            "manual_guide": [path for path in paths
                             if path.name == "PLAN DE IMPLEMENTACIÓN MANUAL.md" and path.parent == directory],
            "implementation_plan": [
                path for path in paths if path.parent == directory and path.suffix.lower() == ".md"
                and path.name not in {"test-plan.md", "PLAN DE IMPLEMENTACIÓN MANUAL.md"}
            ],
        }

    @staticmethod
    def _verify_document(paths: list[Path], expected: str, label: str) -> None:
        if not paths:
            raise TransitionError([f"falta el {label} registrado en INIT.PLAN"])
        try:
            matches = any(path.read_bytes() == expected.encode("utf-8") for path in paths)
        except OSError as exc:
            raise TransitionError([f"no se pudo leer el {label}: {exc}"]) from exc
        if not matches:
            raise TransitionError([f"el {label} no corresponde al plan aprobado"])

    def _verify_review_documents(self, paths: list[Path], contents: dict[str, str], require_manual: bool) -> None:
        if require_manual and "manual_guide" not in contents:
            raise TransitionError(["el plan aprobado no incluye una guía manual; selecciona auto"])
        candidates = self._review_document_paths(paths)
        labels = {
            "test_plan": "plan de pruebas",
            "manual_guide": "guía manual",
            "implementation_plan": "plan de implementación",
        }
        for key, expected in contents.items():
            self._verify_document(candidates[key], expected, labels[key])

    def rebind_branch(
        self,
        run_id: str,
        expected_branch: str,
        user_story_key: str,
        slug: str,
        settings: ProjectSettings,
    ) -> RunState:
        """Reasocia un run a la rama actual tras validar identidad, fase y estado local."""
        from .branching import feature_branch_name

        branch = feature_branch_name(user_story_key, slug)
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected_version = state.version
            if state.repositories is not None:
                raise PolicyViolation("la reasociación monorepositorio no aplica a un run multirrepositorio")
            if state.status != RUN_ACTIVE or state.current_state != "INT.PUSH":
                raise TransitionError(["la rama solo se puede reasociar en un run activo en INT.PUSH"])
            if state.branch != expected_branch:
                raise TransitionError([
                    f"la rama esperada '{expected_branch}' no coincide con la asociada al run '{state.branch}'"
                ])
            if branch == state.branch:
                raise ValidationError(["la nueva rama debe ser distinta de la rama asociada actual"])
            if self.git is None or not self.git.available():
                raise ValidationError(["no se puede reasociar la rama sin acceso al repositorio git"])
            current_branch = self.git.branch()
            if current_branch != branch:
                message = (
                    f"el checkout actual es '{current_branch or 'HEAD desacoplado'}'; "
                    f"la nueva rama validada es '{branch}'"
                )
                raise TransitionError([
                    message
                ])
            if is_protected_branch(branch, settings.protected_branches):
                raise PolicyViolation(f"la rama '{branch}' está protegida")
            if self.git.is_dirty():
                raise TransitionError(["no se puede reasociar la rama con cambios sin confirmar"])

            actions = self.store.read_actions(run_id)
            if any(action.get("type") in {"push", "mr"} for action in actions):
                raise TransitionError(["no se puede reasociar la rama después de registrar un push o una MR"])

            report = reconcile(state, actions, self.git)
            # A binding must not hide new commits or rewritten history.
            unsafe = [
                finding for finding in report.findings
                if finding.code != "branch_changed" and finding.severity in {BLOCKING, WARNING}
            ]
            if unsafe:
                raise TransitionError([f"[{finding.code}] {finding.message}" for finding in unsafe])

            previous_branch = state.branch
            state.branch = branch
            state.head_sha = self._head() or state.head_sha
            state.recovery["last_reconciliation"] = reconcile(state, actions, self.git).to_list()
            state.updated_at = self._now()
            self.store.save(state, expected_version)
            self.store.append_event(
                run_id,
                self._event(
                    state,
                    "branch_rebound",
                    previous_branch=previous_branch,
                    branch=branch,
                    head_sha=state.head_sha,
                ),
            )
            return state

    def checkpoint(self, run_id: str, payload: Any, protected_branches: tuple[str, ...] | None = None) -> RunState:
        payload, redacted = redact_json(payload)  # un secreto en un resumen no debe llegar al estado
        result = StepResult.parse(payload)
        patterns = protected_branches or DEFAULT_PROTECTED_BRANCHES
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            if (state.current_state == "INIT.PLAN" and result.status == "passed"
                    and is_protected_branch(state.branch, patterns)):
                raise TransitionError([(f"INIT no puede cerrar el plan en la rama protegida '{state.branch}': "
                                       "crea la rama de feature con `devtools run branch`")])
            problems = gates.evaluate(state, result, self._clock()) + self._init_review_problems(state, result)
            problems.extend(manualevidence.checkpoint_problems(self, state, result))
            if state.repositories is None and result.status == "passed":
                from . import qa

                problems.extend(qa.single_repo_checkpoint_problems(self.store, state, result))
            if state.repositories is not None and result.status == "passed":
                from . import multirepo, multirepo_gates, multirepo_integration
                from .repositories import RepositoryCoordinator

                problems.extend(multirepo.plan_problems(self.store, state, result))
                problems.extend(multirepo_gates.checkpoint_problems(self.store, state, result))
                problems.extend(multirepo_integration.checkpoint_problems(self.store, state, result.evidence))
                problems.extend(multirepo.qa_problems(self.store, state, result))
                if state.current_state == "INIT.PLAN" or not state.current_state.startswith("INIT."):
                    report = RepositoryCoordinator(self.store.root.parent.parent).reconcile(state)
                    problems.extend(f"[{finding.code}] {finding.message}" for finding in report.blocking)
                if state.current_state == "DEV.PREPARE":
                    problems.extend(multirepo.unit_problems(self.store, state, require_done=False))
                elif state.current_state.startswith(("DEV.IMPLEMENT", "DEV.GATES", "DEV.READY", "QA.", "LEARN.", "INT.")):
                    problems.extend(multirepo.unit_problems(self.store, state, require_done=True))
            if problems:
                self.store.append_event(
                    run_id, self._event(state, "checkpoint_rejected", status=result.status, problems=problems)
                )
                raise TransitionError(problems)
            qa_snapshot = None
            if state.repositories is not None and result.status == "failed":
                from . import multirepo

                options = machine.allowed_next(
                    state.current_state, "failed", multirepo=result.next_state is not None,
                )
                if options and (result.next_state or options[0]) == machine.REWORK_TARGET:
                    qa_snapshot = multirepo.snapshot_qa(self.store, state)
            self._apply(state, result)
            if qa_snapshot is not None:
                state.artifacts.append({"kind": "qa_snapshot", "uri": qa_snapshot, "state": result.state,
                                        "checkpoint": state.checkpoints[-1]["id"]})
            state.updated_at = self._now()
            self.store.save(state, expected)
            last = state.checkpoints[-1] if state.checkpoints else None
            self.store.append_event(
                run_id,
                self._event(state, "checkpoint_accepted", status=result.status, checkpoint=last,
                            run_status=state.status, redactions=redacted),
            )
            return state

    def defer_qa(self, run_id: str) -> RunState:
        """Difiere QA sin declarar superado el step ni alterar sus resultados."""
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected_version = state.version
            origin = state.current_state
            if state.status != RUN_ACTIVE or origin not in machine.QA_DEFER_SOURCES:
                raise TransitionError(["el diferimiento iniciado solo se admite en QA.EXECUTE activo"])
            if any(a.get("status") == gates.APPROVAL_PENDING for a in state.approvals):
                raise TransitionError(["hay aprobaciones pendientes que deben resolverse antes de diferir QA"])
            for gate_id in state.requirements.get(origin, []):
                if gate_id == "qa_execution":
                    continue
                gate = state.gates.get(gate_id, {})
                if gate.get("status") != "passed" or gate.get("stale"):
                    raise TransitionError([f"el gate adicional '{gate_id}' no está superado"])
            for filename in ("raw-report.json", "execution-report.json"):
                report_path = self.store.root / run_id / "qa" / filename
                if report_path.exists():
                    report = manualevidence.read_object(report_path)
                    cases = report.get("cases")
                    if not isinstance(cases, list) or not all(isinstance(case, dict) for case in cases):
                        raise ValidationError([f"{filename}: lista de casos QA inválida"])
                    if any(case.get("status") == "failed"
                           and case.get("classification") in (None, "product_defect") for case in cases):
                        raise TransitionError(["hay fallos QA de producto o sin clasificar: requiere triage y rework"])
            params = machine.area_transition_hash(run_id, origin, machine.QA_SKIP_TARGET)
            approvals = [
                gates.find_approval(state, action, params, self._clock())
                for action in ("area_transition", machine.QA_WAIVER_ACTION)
            ]
            if any(approval is None for approval in approvals):
                raise TransitionError(["diferir QA requiere area_transition y qa_waiver vigentes para este salto"])
            now = self._now()
            used = []
            for approval in approvals:
                assert approval is not None
                approval["status"] = gates.APPROVAL_CONSUMED
                approval["consumed_at"] = now
                used.append(approval["id"])
            checkpoint_id = f"cp-{len(state.checkpoints) + 1:04d}"
            state.checkpoints.append({
                "id": checkpoint_id, "state": origin, "status": "deferred", "at": now,
                "head": self._head(run_id),
            })
            state.recovery["qa_deferral"] = {
                "state": origin, "target": machine.QA_SKIP_TARGET, "at": now,
                "reason": approvals[1]["reason"], "approvals": used,
            }
            state.recovery["last_safe_checkpoint"] = checkpoint_id
            state.current_state = machine.QA_SKIP_TARGET
            state.attempt = 0
            state.updated_at = now
            self.store.save(state, expected_version)
            self.store.append_event(run_id, self._event(
                state, "qa_deferred", origin=origin, target=state.current_state,
                checkpoint=checkpoint_id, approvals=used, reason=approvals[1]["reason"],
            ))
            return state

    def record_backlog_transition(
        self, run_id: str, work_item_id: str, provider: str, state_name: str, labels: list[str],
        in_progress_label: str, backlog_label: str,
    ) -> RunState:
        """Persists a provider-confirmed work-item status before INIT.WORK_ITEM can pass."""
        normalized_id = work_item_id.removeprefix("US-").lstrip("#")
        if provider != "gitlab":
            raise ValidationError(["solo GitLab tiene integración de transición de backlog disponible"])
        if state_name != "IN-PROGRESS" or in_progress_label not in labels or backlog_label in labels:
            raise ValidationError(["GitLab no confirmó etiquetas coherentes de IN-PROGRESS"])
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            expected_id = state.work_item_id.removeprefix("US-").lstrip("#")
            if state.status != RUN_ACTIVE or state.current_state != "INIT.WORK_ITEM":
                raise TransitionError(["la US solo se registra como IN-PROGRESS durante INIT.WORK_ITEM"])
            if normalized_id != expected_id:
                raise ValidationError([
                    f"la US GitLab {normalized_id!r} no coincide con la US del run {expected_id!r}"
                ])
            transition = {
                "provider": provider,
                "work_item_id": normalized_id,
                "state": state_name,
                "labels": sorted(set(labels)),
                "verified": True,
                "verified_at": self._now(),
            }
            state.backlog_transition = transition
            state.updated_at = self._now()
            self.store.save(state, expected)
            self.store.append_event(run_id, self._event(state, "backlog_transition_verified", transition=transition))
            return state

    def record_local_backlog_transition(
        self, run_id: str, work_item_id: str, source_file: str, validated_by: str, content_hash: str,
    ) -> RunState:
        """Persists a local Markdown backlog status verified from its front matter."""
        normalized_id = work_item_id.removeprefix("US-").lstrip("#")
        if not source_file.strip() or not validated_by.strip() or not content_hash.strip():
            raise ValidationError(["el respaldo del backlog local está incompleto"])
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            expected_id = state.work_item_id.removeprefix("US-").lstrip("#")
            if state.status != RUN_ACTIVE or state.current_state != "INIT.WORK_ITEM":
                raise TransitionError(["la US solo se registra como IN-PROGRESS durante INIT.WORK_ITEM"])
            if normalized_id != expected_id:
                raise ValidationError(["la US del backlog local no coincide con la US del run"])
            transition = {
                "provider": "local",
                "work_item_id": normalized_id,
                "state": "IN-PROGRESS",
                "verification": "local_file",
                "source_file": source_file,
                "validated_by": validated_by,
                "content_hash": content_hash,
                "verified": True,
                "verified_at": self._now(),
            }
            state.backlog_transition = transition
            state.updated_at = self._now()
            self.store.save(state, expected)
            self.store.append_event(run_id, self._event(state, "backlog_transition_verified", transition=transition))
            return state

    def record_backlog_user_confirmation(self, run_id: str, work_item_id: str) -> RunState:
        """Persists an explicit user attestation when GitLab cannot be reached."""
        normalized_id = work_item_id.removeprefix("US-").lstrip("#")
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            expected_id = state.work_item_id.removeprefix("US-").lstrip("#")
            if state.status != RUN_ACTIVE or state.current_state != "INIT.WORK_ITEM":
                raise TransitionError(["la confirmación manual solo se admite durante INIT.WORK_ITEM"])
            if normalized_id != expected_id:
                raise ValidationError([
                    f"la US GitLab {normalized_id!r} no coincide con la US del run {expected_id!r}"
                ])
            confirmation = {
                "provider": "gitlab",
                "work_item_id": normalized_id,
                "state": "IN-PROGRESS",
                "verification": "user_confirmed",
                "confirmed": True,
                "confirmed_at": self._now(),
            }
            state.backlog_transition = confirmation
            state.updated_at = self._now()
            self.store.save(state, expected)
            self.store.append_event(
                run_id,
                self._event(state, "backlog_transition_user_confirmed", confirmation=confirmation),
            )
            return state

    def record_backlog_testing(
        self, run_id: str, work_item_id: str, labels: list[str], in_progress_label: str, testing_label: str,
    ) -> RunState:
        """Persiste que GitLab confirmó la US en TESTING una vez fusionada la MR/PR."""
        normalized_id = work_item_id.removeprefix("US-").lstrip("#")
        if testing_label not in labels or in_progress_label in labels:
            raise ValidationError(["GitLab no confirmó etiquetas coherentes de TESTING"])
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            merge = state.merge_result or {}
            if merge.get("verified") is not True or merge.get("state") != "merged":
                raise TransitionError(["la US solo pasa a TESTING después de verificar la fusión de la MR/PR"])
            if normalized_id != state.work_item_id.removeprefix("US-").lstrip("#"):
                raise ValidationError([f"la US GitLab {normalized_id!r} no coincide con la US del run"])
            state.backlog_testing = {
                "provider": "gitlab", "work_item_id": normalized_id, "state": "TESTING",
                "labels": sorted(set(labels)), "verified": True, "verified_at": self._now(),
            }
            state.updated_at = self._now()
            self.store.save(state, expected)
            self.store.append_event(run_id, self._event(state, "backlog_testing_verified",
                                                        transition=state.backlog_testing))
            return state

    def record_merge_result(
        self, run_id: str, provider: str, change_request_id: str, url: str, source_branch: str,
        target_branch: str, head_sha: str, user_approved: bool,
    ) -> RunState:
        """Stores provider-verified merge state for the INT.MERGE gate."""
        if provider not in ("gitlab", "github", "local"):
            raise ValidationError([f"proveedor SCM no soportado: {provider!r}"])
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            if state.status != RUN_ACTIVE or state.current_state != "INT.MERGE":
                raise TransitionError(["la fusión solo se registra durante INT.MERGE"])
            if source_branch != state.branch:
                raise ValidationError(["la rama origen fusionada no coincide con la rama del run"])
            if not user_approved:
                raise ValidationError(["falta la aprobación explícita del usuario para fusionar"])
            if not change_request_id or not url or not head_sha:
                raise ValidationError(["la confirmación de fusión no contiene MR/PR, URL y SHA"])
            result = {
                "provider": provider,
                "change_request_id": change_request_id,
                "url": url,
                "source_branch": source_branch,
                "target_branch": target_branch,
                "head_sha": head_sha,
                "state": "merged",
                "verified": True,
                "user_approved": True,
                "verified_at": self._now(),
            }
            state.merge_result = result
            state.updated_at = self._now()
            self.store.save(state, expected)
            self.store.append_event(run_id, self._event(state, "merge_verified", merge=result))
            return state

    def _apply(self, state: RunState, result: StepResult) -> None:
        now = self._now()
        origin = state.current_state
        checkpoint_id = f"cp-{len(state.checkpoints) + 1:04d}"
        head = self._head(state.run_id)
        state.checkpoints.append(
            {"id": checkpoint_id, "state": origin, "status": result.status, "at": now, "head": head}
        )
        if head:
            state.head_sha = head
        state.pending_items = list(result.pending_items)
        for evidence in result.evidence:
            state.gates[evidence.gate_id] = {
                "status": evidence.status,
                "inputs_hash": evidence.inputs_hash,
                "state": origin,
                "checkpoint": checkpoint_id,
                "finished_at": evidence.finished_at,
            }
            if evidence.gate_id in state.stale_gates and evidence.status in ("passed", "not_applicable"):
                state.stale_gates.remove(evidence.gate_id)
        for uri in result.artifacts:
            state.artifacts.append({"uri": uri, "state": origin, "checkpoint": checkpoint_id})
        state.recovery["resume_hint"] = result.resume_hint

        if result.status == "passed":
            target = result.next_state or machine.allowed_next(origin, "passed")[0]
            used = self._consume_approvals(state, result, now)
            state.completed_steps.append(
                {"id": origin, "checkpoint": checkpoint_id, "at": now, "adopted": False, "approvals": used}
            )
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
            self._record_blocker(state, {**result.blocker, "state": origin, "at": now})
        else:
            state.status = RUN_PAUSED

    @staticmethod
    def _record_blocker(state: RunState, blocker: dict[str, Any]) -> None:
        """Un bloqueo idéntico al último, abierto o reanudado sin datos nuevos, no se duplica: solo cuenta la repetición."""
        for previous in reversed(state.blockers):
            if not all(previous.get(k) == blocker.get(k) for k in ("code", "description", "state")):
                continue
            if "resolved_at" in previous and previous.get("resolution"):
                break
            previous.pop("resolved_at", None)
            previous.pop("resolution", None)
            previous["repeats"] = int(previous.get("repeats", 0)) + 1
            previous["last_seen_at"] = blocker["at"]
            return
        state.blockers.append(blocker)

    def _apply_failure(self, state: RunState, result: StepResult, origin: str, now: str) -> None:
        options = machine.allowed_next(
            origin, "failed", multirepo=state.repositories is not None and result.next_state is not None,
        )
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
            if origin in (*machine.REWORK_SOURCES, *machine.LEARN_REWORK_SOURCES) and target == machine.REWORK_TARGET:
                self._invalidate_dev_gates(state, result.summary, "LEARN" if origin.startswith("LEARN.") else "QA")
                if state.repositories is not None and origin in machine.LEARN_REWORK_SOURCES:
                    stale = [gate for gate, info in state.gates.items() if str(info.get("state", "")).startswith("LEARN.")]
                    for gate in stale:
                        state.gates[gate]["stale"] = True
                    state.stale_gates = sorted(set(state.stale_gates) | set(stale))
                    for approval in state.approvals:
                        if approval.get("state") == origin and approval.get("status") in (
                            gates.APPROVAL_PENDING, gates.APPROVAL_GRANTED,
                        ):
                            approval.update({"status": gates.APPROVAL_EXPIRED, "expired_at": now,
                                             "expiry_reason": "rework"})
            return
        state.attempt += 1
        if state.attempt >= state.max_attempts:
            self._block(state, origin, now, "max_attempts_exceeded",
                        f"se alcanzó el máximo de {state.max_attempts} intentos en {origin}")

    @staticmethod
    def _invalidate_dev_gates(state: RunState, reason: str, source: str = "QA") -> None:
        """Los gates de DEV dejan de valer tras el fix: hay que repetirlos antes de volver a QA."""
        stale = sorted(
            gate for gate, info in state.gates.items()
            if str(info.get("state", "")).startswith("DEV.")
            and (state.repositories is None or info.get("state") != "DEV.PREPARE")
        )
        for gate_id in stale:
            state.gates[gate_id]["stale"] = True
        state.stale_gates = sorted(set(state.stale_gates) | set(stale))
        current = state.requirements.get(DEV_GATES, [])
        state.requirements[DEV_GATES] = list(dict.fromkeys([*current, *machine.DEFAULT_REQUIREMENTS[DEV_GATES]]))
        state.pending_items = [f"corregir en DEV los defectos hallados en {source}: {reason}", *state.pending_items]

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
        """Reanuda tras reconciliar con git y con las acciones externas registradas (02 §3.5)."""
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            if state.status not in (RUN_PAUSED, RUN_BLOCKED):
                raise TransitionError([f"solo se reanuda un run pausado o bloqueado (estado: {state.status})"])
            report = self._reconcile(run_id, state)
            if report.blocking:
                self.store.append_event(run_id, self._event(state, "resume_rejected", findings=report.to_list()))
                raise TransitionError([f"[{f.code}] {f.message}" for f in report.blocking])
            self._apply_reconciliation(state, report)
            now = self._now()
            for blocker in state.blockers:
                blocker.setdefault("resolved_at", now)
                blocker.setdefault("resolution", note)
            state.status = RUN_ACTIVE
            state.attempt = 0
            state.recovery["last_reconciliation"] = report.to_list()
            state.updated_at = now
            self.store.save(state, expected)
            self.store.append_event(
                run_id, self._event(state, "run_resumed", run_status=state.status, note=note, findings=report.to_list())
            )
            return state

    def _reconcile(self, run_id: str, state: RunState) -> Report:
        if state.repositories is not None:
            from .repositories import RepositoryCoordinator

            return RepositoryCoordinator(self.store.root.parent.parent).reconcile(state)
        git, expected_branch = self._git_for_run(run_id)
        if git is None:
            return Report([Finding("git_unavailable", "info", "sin acceso a git: no se puede reconciliar")])
        report = reconcile(state, self.store.read_actions(run_id), git, expected_branch)
        if expected_branch and self.git is not None and not self.git.branch_exists(state.branch):
            report.findings.append(Finding(
                "feature_branch_missing",
                BLOCKING,
                f"la rama asociada al run '{state.branch}' ya no existe en local",
            ))
        return report

    def reconcile_run(self, run_id: str) -> Report:
        """Informe de solo lectura: qué diferencias hay entre el estado y el repositorio."""
        return self._reconcile(run_id, self.store.load(run_id))

    def _apply_reconciliation(self, state: RunState, report: Report) -> None:
        head = self._head(state.run_id)
        if head and (report.has("unrecorded_commits") or report.has("head_advanced_by_recorded_actions")):
            state.head_sha = head
        if not report.has("unrecorded_commits"):
            return
        stale = sorted(g for g, info in state.gates.items() if info.get("state") == DEV_GATES)
        for gate_id in stale:
            state.gates[gate_id]["stale"] = True
        state.stale_gates = sorted(set(state.stale_gates) | set(stale))
        completed = {step["id"] for step in state.completed_steps}
        if DEV_GATES in completed:
            current = state.requirements.get(state.current_state, [])
            fresh = machine.DEFAULT_REQUIREMENTS[DEV_GATES]
            state.requirements[state.current_state] = list(dict.fromkeys([*current, *fresh]))

    def _consume_approvals(self, state: RunState, result: StepResult, now: str) -> list[str]:
        used: list[str] = []
        moment = self._clock()
        actions = list(machine.approvals_required(state.current_state, state.approval_requirements))
        if machine.is_qa_skip(state.current_state, result.next_state) and (state.qa_policy or {}).get("required"):
            actions.append(machine.QA_WAIVER_ACTION)
        for action in actions:
            wanted = (result.approval_params or {}).get(action, "")
            approval = gates.find_approval(state, action, wanted, moment)
            if approval is not None:
                approval["status"] = gates.APPROVAL_CONSUMED
                approval["consumed_at"] = now
                used.append(approval["id"])
        return used

    def set_qa_policy(self, run_id: str, policy: dict[str, Any]) -> RunState:
        """Registra si el plan de pruebas aprobado hace obligatoria la QA (fichas automatizables)."""
        def change(state: RunState) -> None:
            state.qa_policy = dict(policy)
        return self._mutate(run_id, "qa_policy_set", change, **policy)

    @staticmethod
    def _check_unit_tests_policy_applicable(state: RunState, proposed: dict[str, Any]) -> None:
        if state.status in TERMINAL_RUN_STATUSES:
            raise TransitionError([f"el run ya está terminado (estado: {state.status})"])
        if state.unit_tests_policy is not None:
            raise TransitionError([
                ("el run ya tiene una política de unit_tests congelada; no se reescribe "
                "(los runs nuevos toman la configuración vigente)")
            ])
        if proposed["policy"] != unitpolicy.NOT_APPLICABLE:
            raise ValidationError([
                ("la configuración del proyecto no declara testing.unit_tests.policy: not_applicable; "
                "no hay nada que aplicar (el run conserva el comportamiento 'required')")
            ])
        if (state.gates.get(unitpolicy.GATE_ID) or {}).get("status") == "passed":
            raise TransitionError([
                "el run ya tiene evidencia unit_tests passed; aplicar not_applicable la contradiría"
            ])

    def request_unit_tests_policy_approval(self, run_id: str, settings: ProjectSettings) -> dict[str, Any]:
        """Valida que la política se pueda aplicar y solicita la aprobación humana ligada a run, política y config."""
        proposed = unitpolicy.build_snapshot(settings.unit_tests, settings.config_hash, self._now(),
                                             unitpolicy.SOURCE_MIGRATION)
        self._check_unit_tests_policy_applicable(self.store.load(run_id), proposed)
        reason = f"aplicar unit_tests not_applicable al run existente: {proposed['reason']}"
        return self.request_approval(run_id, unitpolicy.MIGRATION_ACTION,
                                     unitpolicy.migration_hash(run_id, proposed), reason)

    def apply_unit_tests_policy(self, run_id: str, settings: ProjectSettings) -> RunState:
        """Congela en un run antiguo la política `not_applicable` declarada en la configuración del proyecto.

        Solo para runs sin instantánea (comportamiento `required` heredado), con una aprobación humana vigente
        ligada al run, la política y la configuración. No toca checkpoints, pasos, evidencias ni artefactos.
        """
        proposed = unitpolicy.build_snapshot(settings.unit_tests, settings.config_hash, self._now(),
                                             unitpolicy.SOURCE_MIGRATION)
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            self._check_unit_tests_policy_applicable(state, proposed)
            wanted = unitpolicy.migration_hash(run_id, proposed)
            approval = gates.find_approval(state, unitpolicy.MIGRATION_ACTION, wanted, self._clock())
            if approval is None:
                raise PolicyViolation(
                    f"falta una aprobación concedida y vigente para '{unitpolicy.MIGRATION_ACTION}' en "
                    f"{state.current_state} con parámetros {wanted} "
                    "(solicítala con `run apply-unit-tests-policy`)"
                )
            now = self._now()
            approval["status"] = gates.APPROVAL_CONSUMED
            approval["consumed_at"] = now
            proposed["approval_id"] = approval["id"]
            state.unit_tests_policy = proposed
            state.updated_at = now
            self.store.save(state, expected)
            self.store.append_event(
                run_id,
                self._event(state, "unit_tests_policy_applied", policy=proposed["policy"], reason=proposed["reason"],
                            policy_hash=proposed["policy_hash"], config_hash=proposed["config_hash"],
                            approval_id=approval["id"], previous="required (sin instantánea)"),
            )
            return state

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

    def record_event(self, run_id: str, kind: str, payload: dict[str, Any]) -> None:
        """Registra un evento de observabilidad (llamada de modelo/herramienta, gate, política, handoff)."""
        if kind not in observability.RECORDABLE:
            raise ValidationError([f"tipo de evento no registrable: {kind!r} (válidos: {list(observability.RECORDABLE)})"])
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            self.store.append_event(run_id, self._event(state, kind, **payload))

    # -- aprobaciones ------------------------------------------------------

    def request_approval(
        self, run_id: str, action: str, params_hash: str, reason: str = "",
        ttl_hours: int = DEFAULT_APPROVAL_TTL_HOURS,
    ) -> dict[str, Any]:
        problems = []
        if not _APPROVAL_ACTION_RE.match(action):
            problems.append("action: minúsculas, dígitos y _ . : - (hasta 80 caracteres)")
        if not HASH_RE.match(params_hash):
            problems.append("params_hash: formato 'sha256:<64 hex>'")
        if not 1 <= ttl_hours <= 168:
            problems.append("ttl_hours: entre 1 y 168")
        if problems:
            raise ValidationError(problems)
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            if state.status in TERMINAL_RUN_STATUSES:
                raise TransitionError([f"el run ya está terminado (estado: {state.status})"])
            moment = self._clock()
            for existing in state.approvals:
                if (
                    existing["action"] == action and existing["params_hash"] == params_hash
                    and existing["state"] == state.current_state
                    and existing["status"] in (gates.APPROVAL_PENDING, gates.APPROVAL_GRANTED)
                    and not gates.is_expired(existing, moment)
                ):
                    return existing
            approval = {
                "id": f"ap-{len(state.approvals) + 1:04d}",
                "action": action,
                "params_hash": params_hash,
                "state": state.current_state,
                "status": gates.APPROVAL_PENDING,
                "reason": redact(reason)[0],
                "requested_at": moment.isoformat(timespec="seconds"),
                "expires_at": (moment + timedelta(hours=ttl_hours)).isoformat(timespec="seconds"),
            }
            state.approvals.append(approval)
            state.updated_at = self._now()
            self.store.save(state, expected)
            self.store.append_event(run_id, self._event(state, "approval_requested", approval=approval))
            return approval

    def decide_approval(
        self, run_id: str, approval_id: str, grant: bool, decided_by: dict[str, Any], note: str = ""
    ) -> dict[str, Any]:
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            expected = state.version
            approval = next((a for a in state.approvals if a["id"] == approval_id), None)
            if approval is None:
                raise NotFound(f"no existe la aprobación {approval_id!r}")
            if approval["status"] != gates.APPROVAL_PENDING:
                raise TransitionError([f"la aprobación {approval_id} ya está '{approval['status']}'"])
            if gates.is_expired(approval, self._clock()):
                approval["status"] = gates.APPROVAL_EXPIRED
                state.updated_at = self._now()
                self.store.save(state, expected)
                self.store.append_event(run_id, self._event(state, "approval_expired", approval_id=approval_id))
                raise TransitionError([f"la aprobación {approval_id} caducó; solicita una nueva"])
            approval["status"] = gates.APPROVAL_GRANTED if grant else gates.APPROVAL_DENIED
            approval["decided_at"] = self._now()
            approval["decided_by"] = decided_by
            approval["note"] = note
            state.updated_at = approval["decided_at"]
            self.store.save(state, expected)
            kind = "approval_granted" if grant else "approval_denied"
            self.store.append_event(run_id, self._event(state, kind, approval=approval))
            return approval

    def list_approvals(self, run_id: str) -> list[dict[str, Any]]:
        return list(self.store.load(run_id).approvals)

    def attest_manual(self, run_id: str, report_path: Path, plan: dict[str, Any], cwd: Path,
                      kind: str, approval_id: str, case_id: str | None = None) -> dict[str, Any]:
        from .humanapproval import require_approval

        with self.store.lock(run_id):
            state = self.store.load(run_id)
            if state.repositories is not None:
                raise PolicyViolation("la atestación manual multirrepositorio no está soportada; pausa y escala")
            expected = state.version
            report = manualevidence.read_object(report_path)
            manualevidence.validate(report, report_path.parent, state, cwd, plan, kind, case_id)
            run_dir = self.store._dir(run_id)
            project = self.store.root.resolve().parents[1]
            if not cwd.resolve().is_relative_to(project):
                raise ValidationError(["el codigo probado debe estar dentro del proyecto"])
            if kind == "qa":
                manualevidence.validate_qa_context(report, run_dir / "qa", plan)
            params = manualevidence.digest(report)
            existing = next((item for item in state.artifacts if item.get("kind") == "manual_attestation"
                             and item.get("inputs_hash") == params and item.get("approval_id") == approval_id), None)
            approval = require_approval(state, approval_id, manualevidence.ACTIONS[kind], params, self._clock(),
                                        allow_consumed=existing is not None)
            if datetime.fromisoformat(report["executed_at"]) > datetime.fromisoformat(approval["decided_at"]):
                raise ValidationError(["la atestacion humana debe confirmar una prueba ya ejecutada"])
            package = manualevidence.archive(run_dir, report, report_path.parent, plan)
            if existing:
                if kind == "qa":
                    manualevidence.apply_qa_case(run_dir / "qa", report, existing, package, approval)
                return existing
            record = {"kind": "manual_attestation", "manual_kind": kind, "case_id": case_id,
                      "inputs_hash": params, "approval_id": approval_id,
                      "uri": (package / "report.json").resolve().relative_to(project).as_posix(),
                      "cwd": cwd.resolve().relative_to(project).as_posix(), "recorded_at": self._now()}
            if kind == "qa":
                manualevidence.apply_qa_case(run_dir / "qa", report, record, package, approval)
            state.artifacts.append(record)
            if kind == "smoke":
                required = state.requirements.setdefault("DEV.GATES", [])
                if "device_smoke" not in required:
                    required.append("device_smoke")
            approval["status"] = gates.APPROVAL_CONSUMED
            approval["consumed_at"] = self._now()
            state.updated_at = self._now()
            self.store.save(state, expected)
            self.store.append_event(run_id, self._event(state, "manual_attestation_recorded", record=record))
            return record

    # -- acciones externas (idempotencia) ------------------------------------

    def record_action(
        self, run_id: str, kind: str, key: str, ref: str | None = None, details: str = ""
    ) -> dict[str, Any]:
        """Registra una acción con efecto externo; con la misma clave devuelve la ya registrada."""
        problems = []
        if kind not in ACTION_TYPES:
            problems.append(f"type: debe ser uno de {sorted(ACTION_TYPES)}")
        if not _KEY_RE.match(key):
            problems.append("key: hasta 128 caracteres alfanuméricos y . _ : / -")
        if ref is not None and kind == "commit" and not re.fullmatch(r"[0-9a-f]{7,64}", ref):
            problems.append("ref: un commit debe ser un SHA hexadecimal")
        if ref is not None and len(ref) > 256:
            problems.append("ref: demasiado largo")
        if problems:
            raise ValidationError(problems)
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            existing = next((a for a in self.store.read_actions(run_id) if a["key"] == key), None)
            if existing is not None:
                if existing["type"] != kind or (ref and existing.get("ref") and existing["ref"] != ref):
                    raise TransitionError([f"la clave '{key}' ya se registró con otro tipo o referencia"])
                return {**existing, "duplicate": True}
            action = {
                "key": key, "type": kind, "ref": ref, "details": redact(details)[0],
                "state": state.current_state, "recorded_at": self._now(),
            }
            self.store.append_action(run_id, action)
            self.store.append_event(run_id, self._event(state, "action_recorded", action=action))
            return {**action, "duplicate": False}

    def find_action(self, run_id: str, key: str) -> dict[str, Any] | None:
        self.store.load(run_id)
        return next((a for a in self.store.read_actions(run_id) if a["key"] == key), None)

    # -- consulta ---------------------------------------------------------

    def get(self, run_id: str) -> RunState:
        return self.store.load(run_id)

    @staticmethod
    def _blocker_digest(open_blockers: list[dict[str, Any]]) -> str | None:
        """Línea fija para mostrar al usuario en lugar de regenerar el mismo texto con el LLM."""
        if not open_blockers:
            return None
        last = open_blockers[-1]
        repeats = int(last.get("repeats", 0))
        suffix = f" (reintentado {repeats} veces sin datos nuevos)" if repeats else ""
        return f"Bloqueado en {last['state']} [{last['code']}]: {last['description']}{suffix}"

    def status(self, run_id: str) -> dict[str, Any]:
        state = self.store.load(run_id)
        area = machine.area_of(state.current_state)
        open_blockers = [b for b in state.blockers if "resolved_at" not in b]
        return {
            "run_id": state.run_id,
            "work_item": state.work_item_id,
            "branch": state.branch,
            "status": state.status,
            "area": area,
            "step": machine.step_of(state.current_state),
            "current_state": state.current_state,
            "execution_mode": state.execution_mode,
            "attempt": state.attempt,
            "completed_steps": len(state.completed_steps),
            "pending_items": list(state.pending_items),
            "open_blockers": open_blockers,
            "blocker_digest": self._blocker_digest(open_blockers),
            "last_checkpoint": state.checkpoints[-1] if state.checkpoints else None,
            "last_safe_checkpoint": state.recovery.get("last_safe_checkpoint"),
            "resume_hint": state.recovery.get("resume_hint"),
            "updated_at": state.updated_at,
            "version": state.version,
            "adoption": state.adoption,
            "stale_gates": list(state.stale_gates),
            "pending_approvals": [a["id"] for a in state.approvals if a["status"] == "pending"],
            "head_sha": state.head_sha,
            "last_reconciliation": state.recovery.get("last_reconciliation", []),
            "unit_tests_policy": unitpolicy.effective(state),
            "artifacts": list(state.artifacts),
            **({"repositories": state.repositories} if state.repositories is not None else {}),
        }

    def next_info(self, run_id: str) -> dict[str, Any]:
        state = self.store.load(run_id)
        current = state.current_state
        return {
            "run_id": state.run_id,
            "current_state": current,
            "status": state.status,
            "required_gates": list(machine.required_gates(current, state.requirements)),
            "required_approvals": list(machine.approvals_required(current, state.approval_requirements)),
            "allowed_next": {
                "passed": list(machine.allowed_next(current, "passed")),
                "failed": list(machine.allowed_next(current, "failed", multirepo=state.repositories is not None)),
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
