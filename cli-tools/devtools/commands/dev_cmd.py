from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click

from devtools.commands.init_cmd import (
    _evidence_option,
    _flows,
    _plan_revision,
    _project_option,
    _read_json,
)
from devtools.commands.run_cmd import _fail, runs_root
from devtools.runtime import manualevidence, unitpolicy
from devtools.runtime.access import (
    PROTECTED_WRITE_ACTION,
    RULES_RELATIVE_PATH,
    AccessRules,
)
from devtools.runtime.conventions import check_ui_conventions, load_ui_conventions
from devtools.runtime.devloop import DEFAULT_MAX_ITERATIONS, CorrectionJournal
from devtools.runtime.devsmoke import load_smoke_steps, run_device_smoke, touches_ui
from devtools.runtime.errors import DevkitRuntimeError, ValidationError
from devtools.runtime.evidence import build_evidence
from devtools.runtime.findings import DecisionStore, load_findings
from devtools.runtime.gaterun import GATES, load_gate_spec, run_gate
from devtools.runtime.gates import is_expired
from devtools.runtime.git import GitPort
from devtools.runtime.humanapproval import decision_actor, require_approval
from devtools.runtime.plan import plan_hash, validate_plan
from devtools.runtime.qualityhistory import QualityHistory
from devtools.runtime.redact import redact
from devtools.runtime.scope import changed_files, check_no_relaxation, check_scope
from devtools.runtime.service import RunService
from devtools.runtime.stackdetect import detect_stacks
from devtools.runtime.stacks import PROFILES
from devtools.runtime.staticcheck import (
    REQUIRED_REVIEW_CHECKS,
    analyze_base_report,
    analyze_diff_report,
    mark_baseline_findings,
    validate_review,
)
from devtools.runtime.store import FileStateStore
from devtools.runtime.units import UnitStore, units_from_plan, validate_units
from devtools.runtime.workitem import check_stale
from devtools.runtime.workspace import Workspace, diff_hash

EXIT_DEGRADED = 3


def _run_dir(root: Path, run_id: str) -> Path:
    path = runs_root(root) / run_id
    if not path.is_dir():
        raise click.ClickException(f"el run {run_id} no existe en {root}")
    return path


def _workdir(root: Path, run_id: str, cwd: Path | None) -> Path:
    state_path = runs_root(root) / run_id / "state.json"
    if state_path.is_file() and FileStateStore(runs_root(root)).load(run_id).repositories is not None:
        raise ValidationError(["un run multirrepositorio requiere los comandos `devtools multirepo` con --repo"])
    if cwd is not None:
        return cwd.resolve()
    workspace = Workspace(root, run_id)
    return workspace.path if workspace.exists() else root


def _run_service(root: Path) -> RunService:
    return RunService(FileStateStore(runs_root(root)), git=GitPort(root))


def _finding_exception_hash(finding_id: str, justification: str) -> str:
    digest = hashlib.sha256(f"{finding_id}\0{justification}".encode()).hexdigest()
    return f"sha256:{digest}"


def _base(root: Path, run_id: str, base: str | None) -> str:
    if base:
        return base
    try:
        return FileStateStore(runs_root(root)).load(run_id).head_sha or "HEAD"
    except DevkitRuntimeError:
        return "HEAD"


def _profile(root: Path, profile: str | None) -> str | None:
    if profile:
        if profile not in PROFILES:
            raise click.BadParameter(f"perfil desconocido '{profile}'", param_hint="--profile")
        return profile
    found = detect_stacks(root)["profiles"]
    return found[0] if len(found) == 1 else None


def _store_artifact(root: Path, run_dir: Path, name: str, payload: Any) -> str:
    target = run_dir / "artifacts" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target.resolve().relative_to(root.resolve()).as_posix()


def _emit(gate_id: str, passed: bool, tool: str, inputs_hash: str, started: datetime, summary: str,
          artifact: str | None, evidence: bool, detail: Any = None, status: str | None = None) -> None:
    if evidence:
        click.echo(json.dumps(build_evidence(gate_id, passed, tool, inputs_hash, started,
                                             datetime.now(timezone.utc), summary, artifact, status), indent=2))
    else:
        click.echo(summary)
        if detail:
            click.echo(json.dumps(detail, indent=2, ensure_ascii=False))
    if not passed:
        raise SystemExit(1)


def _hash_of(*parts: Any) -> str:
    import hashlib
    return "sha256:" + hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


@click.group(name="workspace")
def workspace() -> None:
    """Worktree aislado por run (WP-05.1)."""


@workspace.command("create")
@_project_option
@click.argument("run_id")
@click.option("--base", default="HEAD", show_default=True)
def workspace_create(project_dir: Path, run_id: str, base: str) -> None:
    """Crea `.devkit/runs/<run>/worktree` en la rama temporal `devkit/<run>`."""
    try:
        _run_dir(project_dir, run_id)
        _workdir(project_dir, run_id, None)
        click.echo(json.dumps(Workspace(project_dir, run_id).create(base), indent=2))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc


@workspace.command("status")
@_project_option
@click.argument("run_id")
def workspace_status(project_dir: Path, run_id: str) -> None:
    _workdir(project_dir, run_id, None)
    click.echo(json.dumps(Workspace(project_dir, run_id).status(), indent=2))


@workspace.command("remove")
@_project_option
@click.argument("run_id")
def workspace_remove(project_dir: Path, run_id: str) -> None:
    """Elimina el worktree y su rama temporal (idempotente)."""
    _workdir(project_dir, run_id, None)
    click.echo(json.dumps(Workspace(project_dir, run_id).remove(), indent=2))


@click.group(name="unit")
def unit() -> None:
    """Unidades de cambio del run (WP-05.2)."""


@click.group(name="dev")
def development() -> None:
    """Modo de implementación y traspaso entre programador e IA."""


@development.group(name="mode")
def dev_mode() -> None:
    """Selecciona o cambia el modo de ejecución del área DEV."""


@dev_mode.command("set")
@_project_option
@click.argument("run_id")
@click.argument("mode", type=click.Choice(["manual", "auto"]))
def dev_mode_set(project_dir: Path, run_id: str, mode: str) -> None:
    """Selecciona el modo en INIT.READY o registra un traspaso mientras DEV está en curso."""
    root = project_dir.resolve()
    units = UnitStore(_run_dir(root, run_id))
    try:
        state = _run_service(root).set_execution_mode(run_id, mode)
        if units.exists():
            units.set_open_owner("human" if mode == "manual" else "agent")
            unit_state = units.resume_point()
        else:
            unit_state = None
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    result = {
        "run_id": run_id,
        "current_state": state.current_state,
        "execution_mode": state.execution_mode,
        "resume_point": unit_state,
    }
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))


@unit.command("init")
@_project_option
@click.argument("run_id")
@click.option("--plan", "plan_file", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True)
@click.option("--owner", type=click.Choice(["agent", "human"]), default=None)
@click.option("--force", is_flag=True, help="Reemplaza unidades existentes.")
def unit_init(project_dir: Path, run_id: str, plan_file: Path, owner: str | None, force: bool) -> None:
    """Descompone el plan en unidades (una por cambio)."""
    run_dir = _run_dir(project_dir, run_id)
    state_path = runs_root(project_dir) / run_id / "state.json"
    selected_owner = owner or "agent"
    run_store = FileStateStore(runs_root(project_dir))
    state = run_store.load(run_id) if state_path.is_file() else None
    if owner is None and state is not None:
        selected_owner = "human" if state.execution_mode == "manual" else "agent"
    store = UnitStore(run_dir)
    if state is not None and state.repositories is not None:
        from devtools.runtime.multirepo import load_plan

        try:
            with run_store.lock(run_id):
                state = run_store.load(run_id)
                if state.status != "active" or state.current_state != "DEV.PREPARE":
                    raise ValidationError(["las unidades multirrepositorio se inicializan en DEV.PREPARE"])
                if force or store.exists():
                    raise ValidationError(["no se reemplazan unidades multirrepositorio sin revalidar el plan"])
                approved_plan = load_plan(run_store, state)
                supplied = _plan_revision(_read_json(plan_file, "el plan"), _flows(project_dir.resolve()))
                if plan_hash(supplied) != plan_hash(approved_plan):
                    raise ValidationError(["el plan indicado no coincide con el plan multirrepositorio fijado"])
                if not any(a.get("action") == "plan_approval" and a.get("params_hash") == state.multirepo_plan_hash
                           and a.get("status") == "consumed" for a in state.approvals):
                    raise ValidationError(["el plan multirrepositorio todavía no está aprobado"])
                selected_owner = owner or ("human" if state.execution_mode == "manual" else "agent")
                units = units_from_plan(approved_plan, selected_owner, set(state.repositories or {}))
                store.save(units)
        except DevkitRuntimeError as exc:
            raise _fail(exc) from exc
        click.echo(f"{len(units)} unidades: " + ", ".join(u["id"] for u in units))
        return
    if store.exists() and not force:
        raise click.ClickException("ya hay unidades; usa --force para reemplazarlas")
    try:
        units = units_from_plan(_read_json(plan_file, "el plan"), selected_owner,
                                set(state.repositories) if state is not None and state.repositories is not None else None)
        store.save(units)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"{len(units)} unidades: " + ", ".join(u["id"] for u in units))


@unit.command("list")
@_project_option
@click.argument("run_id")
def unit_list(project_dir: Path, run_id: str) -> None:
    try:
        store = UnitStore(_run_dir(project_dir, run_id))
        for u in store.load():
            repo = (f" repo={u['repo_id']} archivos={json.dumps(u['files'], ensure_ascii=False)}"
                    if u.get("repo_id") else "")
            click.echo(f"{u['id']:<8} {u['status']:<12} {u['owner']:<8} AC={','.join(u['ac_refs'])}{repo}")
        click.echo(f"siguiente: {json.dumps(store.resume_point(), ensure_ascii=False)}")
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc


@unit.command("set")
@_project_option
@click.argument("run_id")
@click.argument("unit_id")
@click.option("--status", type=click.Choice(["pending", "in_progress", "done", "blocked"]))
@click.option("--owner", type=click.Choice(["agent", "human", "skipped"]))
@click.option("--base", default=None, help="Con --status done: calcula el diff_hash de sus ficheros frente a esta base.")
@click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None)
def unit_set(project_dir: Path, run_id: str, unit_id: str, status: str | None, owner: str | None,
             base: str | None, cwd: Path | None) -> None:
    """Actualiza una unidad; al marcarla `done` se fija el hash de su diff."""
    try:
        store = UnitStore(_run_dir(project_dir, run_id))
        digest = None
        state_path = runs_root(project_dir) / run_id / "state.json"
        run_store = FileStateStore(runs_root(project_dir))
        state = run_store.load(run_id) if state_path.is_file() else None
        if state is not None and state.repositories is not None:
            from devtools.runtime.multirepo import files_hash, repository
            from devtools.runtime.multirepo_gates import _integrity

            with run_store.lock(run_id):
                state = run_store.load(run_id)
                if state.status != "active" or state.current_state != "DEV.IMPLEMENT":
                    raise ValidationError(["las unidades multirrepositorio se actualizan en DEV.IMPLEMENT"])
                _integrity(run_store, state)
                if owner == "skipped":
                    raise ValidationError(["una unidad multirrepositorio no se puede omitir sin replanificar"])
                if base is not None or cwd is not None:
                    raise ValidationError(["la base y el worktree de cada repositorio están fijados por el run"])
                if status == "done":
                    current = next((u for u in store.load() if u["id"] == unit_id), None)
                    if current is None:
                        raise ValidationError([f"unidad desconocida: {unit_id}"])
                    repo = repository(state, current["repo_id"])
                    digest = files_hash(Path(repo["checkout"]), current["repo_id"], repo["base_sha"], current["files"])
                updated = store.update(unit_id, status, owner, digest)
            click.echo(f"{updated['id']}: {updated['status']} ({updated['owner']}; {updated['repo_id']})")
            return
        if status == "done" and owner != "skipped":
            current = next((u for u in store.load() if u["id"] == unit_id), None)
            if current is None:
                raise ValidationError([f"unidad desconocida: {unit_id}"])
            digest = diff_hash(
                _workdir(project_dir, run_id, cwd),
                _base(project_dir, run_id, base),
                current["files"],
                external_root=project_dir,
            )
        updated = store.update(unit_id, status, owner, digest)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"{updated['id']}: {updated['status']} ({updated['owner']})")


@click.group(name="gate")
def gate() -> None:
    """Gates de calidad del área Development con evidencia (WP-05.4 a 05.7, 05.12)."""


def _unit_tests_not_applicable(root: Path, run_id: str) -> dict[str, Any] | None:
    """Instantánea congelada del run si declara unit_tests `not_applicable`; un estado ilegible implica `required`."""
    try:
        state = FileStateStore(runs_root(root)).load(run_id)
    except DevkitRuntimeError:
        return None
    return unitpolicy.effective(state) if unitpolicy.is_not_applicable(state) else None


def _record_unit_tests_not_applicable(root: Path, run_dir: Path, snapshot: dict[str, Any], evidence: bool) -> None:
    """Registra la omisión autorizada sin ejecutar comandos ni fabricar un informe de tests."""
    started = datetime.now(timezone.utc)
    report = {
        "schema_version": 1, "gate": unitpolicy.GATE_ID, "source": "policy", "status": "not_applicable",
        "reasons": [], "reason": snapshot["reason"], "policy": snapshot["policy"],
        "policy_hash": snapshot["policy_hash"], "config_hash": snapshot["config_hash"],
        "policy_source": snapshot["source"], "tool": "devtools-policy", "results": [], "details": {},
        "report_artifacts": [], "inputs_hash": snapshot["policy_hash"],
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    artifact = _store_artifact(root, run_dir, f"gates/{unitpolicy.GATE_ID}.json", report)
    summary = f"{unitpolicy.GATE_ID}: no aplica (política not_applicable): {snapshot['reason']}"
    _emit(unitpolicy.GATE_ID, True, "devtools-policy", snapshot["policy_hash"], started, summary, artifact,
          evidence, status=unitpolicy.NOT_APPLICABLE)


@gate.command("run")
@_project_option
@click.argument("run_id")
@click.argument("gate_id", type=click.Choice(GATES))
@click.option("--profile", default=None, help="Perfil de stack; por defecto, el detectado si es único.")
@click.option("--base", default=None)
@click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None)
@_evidence_option
def gate_run(project_dir: Path, run_id: str, gate_id: str, profile: str | None, base: str | None,
             cwd: Path | None, evidence: bool) -> None:
    """Ejecuta build, static_analysis, unit_tests o coverage (cobertura del código cambiado)."""
    root = project_dir.resolve()
    try:
        run_dir = _run_dir(root, run_id)
        if gate_id == unitpolicy.GATE_ID:
            snapshot = _unit_tests_not_applicable(root, run_id)
            if snapshot is not None:
                _record_unit_tests_not_applicable(root, run_dir, snapshot, evidence)
                return
        spec = load_gate_spec(root, gate_id, _profile(root, profile))
        if spec is None:
            raise click.ClickException(
                f"BLOCKED: sin comandos para '{gate_id}': decláralos en `gates.{gate_id}` de .devkit/project.yaml")
        workdir = _workdir(root, run_id, cwd)
        report = run_gate(workdir, _base(root, run_id, base), spec)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    copied_reports = []
    for index, item in enumerate(report.get("report_artifacts", []), start=1):
        source = (workdir / item["source"]).resolve()
        try:
            source.relative_to(workdir.resolve())
            text = source.read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            continue
        safe_text = redact(text)[0]
        name = f"{gate_id}-reports/{index:02d}-{source.name}"
        destination = run_dir / "artifacts" / "gates" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(safe_text, encoding="utf-8")
        relative = destination.resolve().relative_to(root).as_posix()
        copied_reports.append({"path": relative, "sha256": hashlib.sha256(safe_text.encode()).hexdigest()})
    report["report_artifacts"] = copied_reports
    artifact = _store_artifact(root, run_dir, f"gates/{gate_id}.json", report)
    passed = report["status"] == "passed"
    summary = f"{gate_id}: {'superado' if passed else 'fallido'} [{spec.source}]"
    if report["reasons"]:
        summary += " — " + "; ".join(report["reasons"])
    started = datetime.fromisoformat(report["started_at"])
    _emit(gate_id, passed, report["tool"], report["inputs_hash"], started, summary, artifact, evidence)


def _granted_protected_writes(root: Path, run_id: str) -> frozenset[str]:
    """Hashes de aprobaciones humanas vigentes para escribir rutas protegidas (temporales, nunca persistidas)."""
    now = datetime.now(timezone.utc)
    try:
        state = FileStateStore(runs_root(root)).load(run_id)
    except DevkitRuntimeError:
        return frozenset()
    return frozenset(
        a["params_hash"] for a in state.approvals
        if a.get("action") == PROTECTED_WRITE_ACTION and a.get("status") == "granted"
        and not is_expired(a, now)
    )


@gate.command("scope")
@_project_option
@click.argument("run_id")
@click.option("--plan", "plan_file", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True)
@click.option("--allow", multiple=True, help="Glob adicional permitido (p. ej. tests).")
@click.option("--profile", default=None)
@click.option("--base", default=None)
@click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None)
@_evidence_option
def gate_scope(project_dir: Path, run_id: str, plan_file: Path, allow: tuple[str, ...], profile: str | None,
               base: str | None, cwd: Path | None, evidence: bool) -> None:
    """Gate `scope`: el diff solo toca ficheros del plan y ninguna ruta protegida."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    try:
        run_dir = _run_dir(root, run_id)
        plan = _read_json(plan_file, "el plan")
        allowed = [f for c in plan.get("changes", []) for f in c.get("files", [])] + list(allow)
        rules_file = root / RULES_RELATIVE_PATH
        rules = AccessRules(root, rules_file.read_text(encoding="utf-8") if rules_file.is_file() else "")
        chosen = _profile(root, profile)
        # --profile solo puede añadir rutas protegidas: nunca reemplazar las de los stacks detectados.
        profile_ids = {*detect_stacks(root)["profiles"], *([chosen] if chosen else [])}
        protected = tuple(sorted({p for pid in profile_ids for p in PROFILES[pid].protected_paths}))
        workdir, base_ref = _workdir(root, run_id, cwd), _base(root, run_id, base)
        report = check_scope(workdir, base_ref, allowed, rules, protected, run_id,
                             _granted_protected_writes(root, run_id))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    artifact = _store_artifact(root, run_dir, "gates/scope.json", report)
    summary = (f"scope: {len(report['changed'])} ficheros cambiados; fuera de alcance: {len(report['out_of_scope'])}; "
               f"protegidos: {len(report['protected'])}")
    _emit("scope", report["passed"], "devtools gate scope", _hash_of(report["changed"], allowed, base_ref),
          started, summary, artifact, evidence, detail=report if not report["passed"] else None)


@gate.command("relaxation")
@_project_option
@click.argument("run_id")
@click.option("--base", default=None)
@click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None)
@_evidence_option
def gate_relaxation(project_dir: Path, run_id: str, base: str | None, cwd: Path | None, evidence: bool) -> None:
    """Gate `no_quality_relaxation`: ni configs de calidad, ni supresiones, ni umbrales a la baja."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    try:
        run_dir = _run_dir(root, run_id)
        workdir, base_ref = _workdir(root, run_id, cwd), _base(root, run_id, base)
        report = check_no_relaxation(workdir, base_ref)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    artifact = _store_artifact(root, run_dir, "gates/no_quality_relaxation.json", report)
    summary = f"no_quality_relaxation: {len(report['findings'])} intentos de relajar la calidad"
    _emit("no_quality_relaxation", report["passed"], "devtools gate relaxation", _hash_of(report, base_ref),
          started, summary, artifact, evidence, detail=report["findings"] or None)


@gate.command("conventions")
@_project_option
@click.argument("run_id")
@click.option("--base", default=None)
@click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None)
@_evidence_option
def gate_conventions(project_dir: Path, run_id: str, base: str | None, cwd: Path | None, evidence: bool) -> None:
    """Gate `ui_conventions`: layouts XML nuevos o modificados cumplen `conventions.android.ui` del proyecto."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    try:
        run_dir = _run_dir(root, run_id)
        conventions = load_ui_conventions(root)
        workdir, base_ref = _workdir(root, run_id, cwd), _base(root, run_id, base)
        report = (check_ui_conventions(workdir, base_ref, conventions) if conventions
                  else {"schema_version": 1, "findings": [], "blocking": False, "passed": True})
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    artifact = _store_artifact(root, run_dir, "gates/ui_conventions.json", report)
    summary = ("ui_conventions: " + (f"{len(report['findings'])} incumplimientos" if conventions
                                     else "sin convenciones declaradas en project.yaml"))
    _emit("ui_conventions", report["passed"], "devtools gate conventions", _hash_of(report, base_ref),
          started, summary, artifact, evidence, detail=report["findings"] or None)


@gate.command("plan-current")
@_project_option
@click.argument("run_id")
@click.option("--plan", "plan_file", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True)
@click.option("--work-item", "work_item_file", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              default=None, help="work-item.json recién resuelto.")
@click.option("--previous", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=None,
              help="work-item.json con el que se aprobó el plan.")
@_evidence_option
def gate_plan_current(project_dir: Path, run_id: str, plan_file: Path, work_item_file: Path | None,
                      previous: Path | None, evidence: bool) -> None:
    """Gate `plan_current` (PREPARE): plan aprobado y vigente, US sin cambios y unidades con AC."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    problems: list[str] = []
    try:
        run_dir = _run_dir(root, run_id)
        plan = _read_json(plan_file, "el plan")
        digest = plan_hash(_plan_revision(plan, _flows(root)))
        state = FileStateStore(runs_root(root)).load(run_id)
        approved = any(a.get("action") == "plan_approval" and a.get("params_hash") == digest
                       and a.get("status") in ("granted", "consumed") for a in state.approvals)
        if not approved:
            problems.append("el plan actual no coincide con ningún plan aprobado (hash distinto o sin aprobar)")
        git = GitPort(root)
        if state.head_sha and git.available() and git.head() and not git.is_ancestor(state.head_sha, git.head()):
            problems.append("HEAD ya no desciende del commit con el que arrancó el run")
        if work_item_file and previous:
            stale = check_stale(_read_json(previous, "el work item previo"), _read_work_item(work_item_file))
            problems.extend(f"US modificada: {r}" for r in stale["reasons"])
        store = UnitStore(run_dir)
        if not store.exists():
            problems.append("no hay unidades: ejecuta `devtools unit init`")
        else:
            current = _read_work_item(work_item_file) if work_item_file else None
            acs = ([c["id"] for c in current.acceptance_criteria] if current
                   else sorted({a for c in plan.get("changes", []) for a in c.get("acceptance_criteria", [])}))
            problems.extend(validate_units(store.load(), acs))
            if current:
                problems.extend(validate_plan(plan, acs, allow_legacy=approved))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    summary = "plan_current: plan vigente" if not problems else "plan_current: " + "; ".join(problems)
    _emit("plan_current", not problems, "devtools gate plan-current", digest, started, summary,
          None, evidence)


def _read_work_item(path: Path) -> Any:
    from devtools.runtime.workitem import WorkItem
    data = _read_json(path, "el work item")
    names = ("id", "title", "description", "acceptance_criteria", "updated_at", "url", "state", "labels")
    return WorkItem(**{k: data[k] for k in names if k in data})


@gate.command("smoke")
@_project_option
@click.argument("run_id")
@click.option("--base", default=None)
@click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None)
@click.option("--accept-degraded", is_flag=True,
              help="Acepta la degradación (sin CLI): la evidencia lo declara y queda en el informe.")
@click.option("--manual-report", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=None)
@click.option("--plan", "manual_plan", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=None)
@click.option("--request-approval", is_flag=True, help="Solicita aprobacion del contenido manual exacto.")
@click.option("--approval-id", default=None, help="Aprobacion humana del informe manual exacto.")
@_evidence_option
def gate_smoke(project_dir: Path, run_id: str, base: str | None, cwd: Path | None, accept_degraded: bool,
               evidence: bool, manual_report: Path | None, manual_plan: Path | None,
               request_approval: bool, approval_id: str | None) -> None:
    """Gate `device_smoke`: obligatorio si el cambio toca UI; sin CLI `android` se degrada y se registra."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    if manual_report is not None:
        if manual_plan is None or accept_degraded or request_approval == bool(approval_id):
            raise click.ClickException("smoke manual requiere --plan y exactamente --request-approval o --approval-id")
        try:
            service = _run_service(root)
            report = manualevidence.read_object(manual_report)
            plan = _plan_revision(manualevidence.read_object(manual_plan), _flows(root))
            workdir = _workdir(root, run_id, cwd)
            manualevidence.validate(report, manual_report.parent, service.get(run_id), workdir, plan, "smoke")
            if request_approval:
                approval = service.request_approval(run_id, manualevidence.ACTIONS["smoke"],
                    manualevidence.digest(report), "Atestacion smoke manual: " + json.dumps(report, ensure_ascii=False))
                click.echo(json.dumps({"approval": approval, "report": report}, ensure_ascii=False, indent=2))
                return
            record = service.attest_manual(run_id, manual_report, plan, workdir, "smoke", approval_id)
            native = {"schema_version": 1, "execution_mode": "manual", "manual_record": record,
                      "status": "passed" if all(case["result"] == "passed" for case in report["cases"]) else "failed"}
            _store_artifact(root, _run_dir(root, run_id), "gates/device_smoke.json", native)
            _emit("device_smoke", native["status"] == "passed", manualevidence.TOOL, record["inputs_hash"],
                  started, f"device_smoke manual: {native['status']}", record["uri"], evidence)
            return
        except DevkitRuntimeError as exc:
            raise _fail(exc) from exc
    if manual_plan or request_approval or approval_id:
        raise click.ClickException("las opciones manuales requieren --manual-report")
    try:
        run_dir = _run_dir(root, run_id)
        workdir, base_ref = _workdir(root, run_id, cwd), _base(root, run_id, base)
        files = changed_files(workdir, base_ref)
        steps, artifacts = load_smoke_steps(root)
        report = run_device_smoke(workdir, steps, artifacts, touches_ui(workdir, files))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    artifact = _store_artifact(root, run_dir, "gates/device_smoke.json", report)
    status = report["status"]
    summary = f"device_smoke: {status}" + (f" — {report['reason']}" if report.get("reason") else "")
    digest = _hash_of(files, [list(s.argv) for s in steps], base_ref)
    if status == "degraded" and not accept_degraded:
        click.echo(summary + " (usa --accept-degraded para registrarla como degradación aceptada)", err=True)
        raise SystemExit(EXIT_DEGRADED)
    if status == "degraded":
        summary = "device_smoke DEGRADADO aceptado: " + report["reason"]
    _emit("device_smoke", status in ("passed", "not_applicable", "degraded"), "devtools gate smoke", digest,
          started, summary, artifact, evidence)


@click.group(name="findings")
def findings() -> None:
    """Hallazgos de calidad con esquema común (WP-05.3)."""


@findings.command("convert")
@click.argument("report", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--source", type=click.Choice(["clean_code", "architecture", "diff_review"]), required=True)
@click.option("--output", type=click.Path(dir_okay=False, path_type=Path), default=None)
def findings_convert(report: Path, source: str, output: Path | None) -> None:
    """Convierte un informe md antiguo a findings.json (parser de compatibilidad)."""
    try:
        data = load_findings(report, source)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    text = json.dumps(data, indent=2, ensure_ascii=False)
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n", encoding="utf-8")
        click.echo(f"{len(data['findings'])} hallazgos → {output}")
    else:
        click.echo(text)


@findings.command("analyze")
@_project_option
@click.argument("run_id")
@click.option("--source", type=click.Choice(["clean_code", "architecture"]), required=True)
@click.option("--base", default=None, help="Ref base del diff (por defecto, el HEAD de inicio del run).")
@click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None)
@click.option("--output", type=click.Path(dir_okay=False, path_type=Path), default=None)
def findings_analyze(project_dir: Path, run_id: str, source: str, base: str | None, cwd: Path | None,
                     output: Path | None) -> None:
    """Detecta hallazgos analizando el código tocado y emite un findings.json (no depende del agente)."""
    root = project_dir.resolve()
    try:
        _run_dir(root, run_id)
        detected, analysis = analyze_diff_report(_workdir(root, run_id, cwd), _base(root, run_id, base), source)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    report_data = {"schema_version": 1, "source": source, "findings": detected, "analysis": analysis,
                   "review": {"reviewed_files": analysis["analyzed_files"], "checks": {
                       rule: {"status": "pending", "evidence": ""}
                       for rule in REQUIRED_REVIEW_CHECKS[source]}}}
    text = json.dumps(report_data, indent=2, ensure_ascii=False)
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n", encoding="utf-8")
        click.echo(f"{len(detected)} hallazgos → {output}")
    else:
        click.echo(text)


@findings.command("check")
@_project_option
@click.argument("run_id")
@click.argument("report", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--source", type=click.Choice(["clean_code", "architecture", "diff_review"]), required=True)
@click.option("--base", default=None, help="Ref base del diff analizado (por defecto, el HEAD de inicio del run).")
@click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None)
@_evidence_option
def findings_check(project_dir: Path, run_id: str, report: Path, source: str, base: str | None,
                   cwd: Path | None, evidence: bool) -> None:
    """Gate por fuente: analiza el código tocado, lo fusiona con lo declarado y evalúa.

    HIGH/MEDIUM nuevos o agravados bloquean; legacy sin regresión no bloquea. Las excepciones requieren
    aprobación humana vigente. LOW/smell necesitan decisión registrada.
    """
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    try:
        run_dir = _run_dir(root, run_id)
        declared = load_findings(report, source)
        workdir = _workdir(root, run_id, cwd)
        base_ref = _base(root, run_id, base)
        detected, analysis = analyze_diff_report(workdir, base_ref, source)
        baseline = analyze_base_report(workdir, base_ref, analysis["analyzed_files"], source)
        mark_baseline_findings(detected, baseline)
        history = QualityHistory(run_dir, source)
        declared["findings"] = history.classify_manual_baselines(
            declared["findings"], set(changed_files(workdir, base_ref)), base_ref
        )
        review_problems = validate_review(declared, source, analysis["analyzed_files"], workdir)
        decision_store = DecisionStore(run_dir)
        data, snapshot = history.record(declared["findings"], detected, decision_store.load(), base_ref,
                analysis["analyzed_files"], review_problems, decision_store.load_exceptions())
        data["review"] = declared.get("review")
        data["analysis"] = analysis
        outcome = snapshot["evaluation"]
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    outcome["analyzer_detected"] = len(detected)
    outcome["declared"] = len(declared["findings"])
    outcome["iteration"] = snapshot["iteration"]
    artifact = _store_artifact(root, run_dir, f"gates/{source}-findings.json", {**data, "evaluation": outcome})
    summary = (f"{source}: HIGH={outcome['counts']['HIGH']} MEDIUM={outcome['counts']['MEDIUM']} "
               f"LOW={outcome['counts']['LOW']} SMELL={outcome['counts']['SMELL']}; "
               f"bloqueantes={len(outcome['blocking'])}; sin decisión={len(outcome['pending_decisions'])}; "
               f"declarados={outcome['declared']}; detectados por analizador={len(detected)}; "
               f"ficheros analizados={len(analysis['analyzed_files'])}; iteración={snapshot['iteration']}; "
               f"revisión semántica={'completa' if not review_problems else 'incompleta'}; "
               f"historial={history.markdown_path.relative_to(root)}")
    if review_problems:
        summary += "; faltan: " + ", ".join(review_problems)
    _emit(source, outcome["passed"], f"devtools findings check ({source})", _hash_of(data["findings"]),
          started, summary, artifact, evidence, detail=outcome if not outcome["passed"] else None)


@click.group(name="decision")
def decision() -> None:
    """Decisiones D.5 y excepciones aprobadas sobre hallazgos de calidad."""


@decision.command("record")
@_project_option
@click.argument("run_id")
@click.argument("finding_id")
@click.option("--decision", "choice", type=click.Choice(["fix", "accept_debt", "ignore"]), required=True)
@click.option("--justification", default="", help="Obligatoria para accept_debt e ignore.")
def decision_record(project_dir: Path, run_id: str, finding_id: str, choice: str, justification: str) -> None:
    try:
        saved = DecisionStore(_run_dir(project_dir, run_id)).record(finding_id, choice, justification)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"{finding_id}: {saved['decision']}")


def _open_blocking_finding(run_dir: Path, finding_id: str) -> dict[str, Any]:
    for source in ("architecture", "clean_code", "diff_review"):
        path = run_dir / "artifacts" / "quality" / f"{source}-iterations.json"
        if not path.is_file():
            continue
        try:
            history = json.loads(path.read_text(encoding="utf-8"))
            latest = history["iterations"][-1]
        except (OSError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise click.ClickException(f"historial {source} ilegible: {exc}") from exc
        finding = next((item for item in latest["findings"] if item.get("id") == finding_id), None)
        if finding and finding.get("status") == "open" and finding.get("severity") in ("HIGH", "MEDIUM"):
            return finding
    raise click.ClickException(f"{finding_id} no es un finding HIGH/MEDIUM abierto del último análisis")


@decision.command("request-exception")
@_project_option
@click.argument("run_id")
@click.argument("finding_id")
@click.option("--justification", required=True)
@click.option("--ttl-hours", default=72, show_default=True, type=click.IntRange(1, 168))
def decision_request_exception(project_dir: Path, run_id: str, finding_id: str, justification: str,
                               ttl_hours: int) -> None:
    """Solicita aprobación humana temporal para aceptar deuda HIGH/MEDIUM de un finding exacto."""
    run_dir = _run_dir(project_dir, run_id)
    _open_blocking_finding(run_dir, finding_id)
    reason = justification.strip()
    if len(reason) < 10:
        raise click.ClickException("la justificación debe tener al menos 10 caracteres")
    try:
        approval = _run_service(project_dir).request_approval(
            run_id, "finding_exception", _finding_exception_hash(finding_id, reason), reason, ttl_hours)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"Aprobación {approval['id']} solicitada; caduca {approval['expires_at']}. "
               f"Si el canal es chat, pregunta a la persona y registra su respuesta con "
               f"`devtools run grant {run_id} {approval['id']} --user-message <cita>`; "
               f"para terminal, `devtools run approve {run_id} {approval['id']}`; "
               f"después aplica con `devtools decision apply-exception {run_id} {finding_id} {approval['id']}`.")


@decision.command("apply-exception")
@_project_option
@click.argument("run_id")
@click.argument("finding_id")
@click.argument("approval_id")
def decision_apply_exception(project_dir: Path, run_id: str, finding_id: str, approval_id: str) -> None:
    """Registra una excepción tras la aprobación humana del mismo finding, por terminal o chat."""
    run_dir = _run_dir(project_dir, run_id)
    _open_blocking_finding(run_dir, finding_id)
    service = _run_service(project_dir)
    try:
        approval = next((item for item in service.list_approvals(run_id) if item.get("id") == approval_id), None)
        state = service.get(run_id)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if (approval is None or approval.get("action") != "finding_exception"
            or approval.get("status") != "granted"):
        raise click.ClickException("la aprobación no existe, no está concedida o ha caducado")
    reason = approval.get("reason", "")
    try:
        require_approval(state, approval_id, "finding_exception", _finding_exception_hash(finding_id, reason),
                         datetime.now(timezone.utc))
        exception = {"justification": reason, "approved_by": decision_actor(approval), "approval_id": approval_id,
                     "approved_at": approval["decided_at"], "expires_at": approval["expires_at"],
                     "decided_by": approval["decided_by"]}
        DecisionStore(run_dir).record_exception(finding_id, exception)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"Excepción aprobada registrada para {finding_id}; caduca {exception['expires_at']}.")


@decision.command("list")
@_project_option
@click.argument("run_id")
def decision_list(project_dir: Path, run_id: str) -> None:
    try:
        store = DecisionStore(_run_dir(project_dir, run_id))
        click.echo(json.dumps({"decisions": store.load(), "exceptions": store.load_exceptions()},
                              indent=2, ensure_ascii=False))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc


@click.group(name="correction")
def correction() -> None:
    """Bucle de corrección con diario de decisiones (WP-05.9)."""


@correction.command("record")
@_project_option
@click.argument("run_id")
@click.option("--gate", "gate_id", required=True)
@click.option("--root-cause", required=True)
@click.option("--hypothesis", required=True)
@click.option("--change", required=True, help="Qué se cambió.")
@click.option("--evidence", "evidence_ref", required=True, help="Evidencia o artefacto que lo respalda.")
@click.option("--result", type=click.Choice(["passed", "failed"]), required=True)
@click.option("--max-iterations", type=int, default=DEFAULT_MAX_ITERATIONS, show_default=True)
def correction_record(project_dir: Path, run_id: str, gate_id: str, root_cause: str, hypothesis: str, change: str,
                      evidence_ref: str, result: str, max_iterations: int) -> None:
    try:
        journal = CorrectionJournal(_run_dir(project_dir, run_id), max_iterations)
        entry = journal.record(gate=gate_id, root_cause=root_cause, hypothesis=hypothesis, change=change,
                               evidence=evidence_ref, result=result)
        status = journal.status()
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"iteración {entry['n']}/{max_iterations}: {result}")
    if status["escalate"]:
        click.echo(f"ESCALAR: {status['reason']}")
        raise SystemExit(2)


@correction.command("status")
@_project_option
@click.argument("run_id")
@click.option("--max-iterations", type=int, default=DEFAULT_MAX_ITERATIONS, show_default=True)
def correction_status(project_dir: Path, run_id: str, max_iterations: int) -> None:
    try:
        click.echo(json.dumps(CorrectionJournal(_run_dir(project_dir, run_id), max_iterations).status(), indent=2,
                              ensure_ascii=False))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
