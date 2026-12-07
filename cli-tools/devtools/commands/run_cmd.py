from __future__ import annotations

import getpass
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click

from devtools.runtime import machine, observability
from devtools.runtime.access import (
    OP_WRITE,
    PROTECTED_WRITE_ACTION,
    RULES_RELATIVE_PATH,
    AccessRules,
    is_unlockable,
    normalize_rel,
    protected_write_hash,
)
from devtools.runtime.errors import DevkitRuntimeError, TransitionError, ValidationError
from devtools.runtime.git import GitPort
from devtools.runtime.projectconfig import load_settings
from devtools.runtime.redact import redact
from devtools.runtime.service import RunService, is_protected_branch
from devtools.runtime.store import FileStateStore
from devtools.runtime.workspace import Workspace


def runs_root(project_dir: Path) -> Path:
    return Path(project_dir) / ".devkit" / "runs"


def _service(ctx: click.Context) -> RunService:
    project_dir = ctx.obj["project_dir"]
    return RunService(FileStateStore(runs_root(project_dir)), git=GitPort(project_dir))


def _fail(exc: DevkitRuntimeError) -> click.ClickException:
    if isinstance(exc, (ValidationError, TransitionError)):
        return click.ClickException("\n".join(f"- {p}" for p in exc.problems))
    return click.ClickException(str(exc))


def _emit(data: Any, as_json: bool, text: str) -> None:
    click.echo(json.dumps(data, ensure_ascii=False, indent=2) if as_json else text)


def _current_branch(project_dir: Path) -> str:
    # symbolic-ref funciona también en un repo sin commits; falla con HEAD desacoplado.
    try:
        out = subprocess.run(
            ["git", "symbolic-ref", "--short", "-q", "HEAD"],
            cwd=project_dir, capture_output=True, text=True, check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise click.ClickException(
            "no se pudo determinar la rama actual (¿HEAD desacoplado o no es un repo git?); indícala con --branch"
        ) from exc
    return out.stdout.strip()


def _resolve_run_id(service: RunService, run_id: str | None) -> str:
    if run_id:
        return run_id
    try:
        return service.latest_open_run()
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc


def _status_text(s: dict[str, Any]) -> str:
    lines = [
        f"Run:        {s['run_id']}  (US {s['work_item']}, rama {s['branch']})",
        f"Estado:     {s['status']}",
        f"Posición:   {s['area']} / {s['step']}  (intento {s['attempt']})",
        f"Completados: {s['completed_steps']} steps",
        f"Último checkpoint seguro: {s['last_safe_checkpoint'] or '-'}",
    ]
    if s["open_blockers"]:
        lines.append(s["blocker_digest"])
        lines.append("Bloqueos abiertos:")
        lines += [f"  - [{b['code']}] {b['description']} ({b['state']})" for b in s["open_blockers"]]
    if s.get("adoption"):
        a = s["adoption"]
        lines.append(f"Adoptado en {a['area']} por {a['adopted_by']}: {a['reason']}")
        lines.append(f"  Steps previos SIN verificar: {len(a['unverified_steps'])}; evidencia exigida: "
                     f"{', '.join(a['required_evidence'])}")
    if s.get("stale_gates"):
        lines.append(f"Gates obsoletos (hay que repetirlos): {', '.join(s['stale_gates'])}")
    if s.get("repositories"):
        lines.append("Repositorios:")
        for repo_id, repo in s["repositories"].items():
            lines.append(f"  - {repo_id}: {repo['status']}; base {repo['base_sha']}; "
                         f"rama {repo.get('branch') or '-'}; checkout {repo.get('checkout') or '-'}")
    policy = s.get("unit_tests_policy") or {}
    if policy.get("policy") == "not_applicable":
        lines.append(f"Unit tests: NO APLICA (política {policy.get('source')}): {policy.get('reason')}")
    if s.get("pending_approvals"):
        lines.append(f"Aprobaciones pendientes: {', '.join(s['pending_approvals'])}")
    if s["pending_items"]:
        lines.append("Pendiente:")
        lines += [f"  - {item}" for item in s["pending_items"]]
    if s["resume_hint"]:
        lines.append(f"Para reanudar: {s['resume_hint']}")
    return "\n".join(lines)


@click.group(name="run")
@click.option(
    "--project-dir", type=click.Path(file_okay=False, path_type=Path), default=Path("."),
    show_default=True, help="Raíz del proyecto (contiene .devkit/).",
)
@click.pass_context
def run(ctx: click.Context, project_dir: Path) -> None:
    """Ejecuciones del ciclo agéntico: estado persistente, checkpoints y reanudación."""
    ctx.obj = {"project_dir": project_dir.resolve()}


@run.command("start")
@click.option("--us", "work_item", required=True, help="Identificador de la User Story.")
@click.option("--branch", default=None, help="Rama de trabajo (por defecto, la rama actual de git).")
@click.option("--create-branch", is_flag=True,
              help="INIT crea `feature/<us-key>[-<slug>]` desde --base y arranca el run en ella.")
@click.option("--base", default="develop", show_default=True, help="Rama local de partida con --create-branch.")
@click.option("--pre-branch", is_flag=True,
              help="Abre el run de INIT aunque la rama sea protegida (solo lectura); la rama se crea después con `run branch`.")
@click.option("--slug", default="", help="Descripción corta para el nombre de la rama (con --create-branch).")
@click.option("--us-key", default=None, help="Clave textual de la US (p. ej. US-05); no es el IID de GitLab.")
@click.option(
    "--area", type=click.Choice(sorted(machine.AREA_ALIASES)), default="initialization", show_default=True,
    help="Área en la que empezar. Distinta de initialization exige --adopt.",
)
@click.option("--adopt", is_flag=True, help="Entra en el área dando por hechos los steps previos (sin verificar).")
@click.option("--reason", default="", help="Motivo de la adopción (obligatorio con --adopt).")
@click.option("--mr", default=None, help="Merge request existente (áreas integration y qa).")
@click.option("--multi-repo", is_flag=True, help="Crea un run nuevo coordinado para varios repositorios.")
@click.option("--repo", "repo_ids", multiple=True,
              help="Repositorio de repository.repos que participa; repetible (por defecto, todos).")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def start_cmd(
    ctx: click.Context, work_item: str, branch: str | None, create_branch: bool, base: str, pre_branch: bool,
    slug: str, us_key: str | None, area: str, adopt: bool, reason: str, mr: str | None, multi_repo: bool,
    repo_ids: tuple[str, ...], as_json: bool,
) -> None:
    """Crea un run. Se niega en ramas protegidas o si el agente está desactivado."""
    from devtools.runtime import branching
    project_dir = ctx.obj["project_dir"]
    if create_branch and branch:
        raise click.ClickException("--create-branch y --branch son excluyentes")
    if create_branch and machine.AREA_ALIASES[area] != machine.AREA_ALIASES["initialization"]:
        raise click.ClickException("--create-branch solo se usa al empezar en initialization")
    if pre_branch and (create_branch or branch):
        raise click.ClickException("--pre-branch no se combina con --create-branch ni --branch")
    if repo_ids and not multi_repo:
        raise click.ClickException("--repo requiere --multi-repo")
    if multi_repo and (branch or create_branch or pre_branch or adopt or mr or
                       machine.AREA_ALIASES[area] != "INIT"):
        raise click.ClickException("--multi-repo inicia en INIT sin --branch, --create-branch ni adopción")
    created: str | None = None
    previous = ""
    try:
        settings = load_settings(project_dir)
        repositories = None
        if multi_repo:
            from devtools.runtime import unitpolicy
            from devtools.runtime.repositories import snapshot_repositories

            repositories = snapshot_repositories(project_dir, repo_ids, base)
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            for repo in repositories.values():
                repo_settings = load_settings(Path(repo["root"]))
                repo["unit_tests_policy"] = unitpolicy.build_snapshot(
                    repo_settings.unit_tests, repo_settings.config_hash, now,
                )
                repo["config_hash"] = repo_settings.config_hash
                repo["ui_conventions_gate"] = repo_settings.ui_conventions_gate
        if create_branch:
            previous = _current_branch(project_dir)
            created = branching.create_feature_branch(project_dir, us_key or work_item, slug, base)
        state = _service(ctx).start(
            work_item, created or branch or ("multirepo" if multi_repo else _current_branch(project_dir)), settings,
            area=machine.AREA_ALIASES[area], adopt=adopt, reason=reason, mr=mr, pre_branch=pre_branch,
            repositories=repositories,
        )
    except DevkitRuntimeError as exc:
        if created:
            branching.discard_branch(project_dir, created, previous)
        raise _fail(exc) from exc
    text = (f"Rama creada: {created} (desde {base})\n" if created else "") + f"Run creado: {state.run_id}\nPrimer step: {state.current_state}"
    if adopt:
        text += (f"\nADOPTADO: {len(state.adoption['unverified_steps'])} steps previos sin verificar; "
                 f"evidencia exigida: {', '.join(state.adoption['required_evidence'])}")
    _emit({"run_id": state.run_id, "current_state": state.current_state, "adoption": state.adoption,
           "branch": state.branch, "branch_created": bool(created),
           **({"repositories": state.repositories} if state.repositories is not None else {})}, as_json, text)


@run.group("repository")
def repository_group() -> None:
    """Ramas y worktrees de cada repositorio de un run multirrepositorio."""


@repository_group.command("request-branch")
@click.argument("run_id")
@click.argument("repo_id")
@click.option("--branch", required=True, help="Rama de trabajo propuesta para este repositorio.")
@click.option("--ttl-hours", type=click.IntRange(1, 168), default=24, show_default=True)
@click.pass_context
def repository_request_branch(ctx: click.Context, run_id: str, repo_id: str, branch: str, ttl_hours: int) -> None:
    from devtools.runtime.repositories import RepositoryCoordinator

    try:
        approval = RepositoryCoordinator(ctx.obj["project_dir"]).request_branch(run_id, repo_id, branch, ttl_hours)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(approval, ensure_ascii=False, indent=2))


@repository_group.command("create-branch")
@click.argument("run_id")
@click.argument("repo_id")
@click.option("--branch", required=True)
@click.option("--approval-id", required=True)
@click.pass_context
def repository_create_branch(ctx: click.Context, run_id: str, repo_id: str, branch: str, approval_id: str) -> None:
    from devtools.runtime.repositories import RepositoryCoordinator

    try:
        result = RepositoryCoordinator(ctx.obj["project_dir"]).create_branch(run_id, repo_id, branch, approval_id)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(result, ensure_ascii=False, indent=2))


@repository_group.command("list")
@click.argument("run_id")
@click.pass_context
def repository_list(ctx: click.Context, run_id: str) -> None:
    try:
        state = _service(ctx).get(run_id)
        if state.repositories is None:
            raise ValidationError(["este run no es multirrepositorio"])
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(state.repositories, ensure_ascii=False, indent=2))


@run.command("branch")
@click.argument("run_id", required=False)
@click.option("--slug", default="", help="Título corto de la US para el nombre de la rama.")
@click.option("--us-key", required=True, help="Clave textual de la US (p. ej. US-05), distinta del IID del tracker.")
@click.option("--base", default="develop", show_default=True, help="Rama local de partida.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def branch_cmd(ctx: click.Context, run_id: str | None, slug: str, us_key: str, base: str, as_json: bool) -> None:
    """INIT crea `feature/<us-key>-<slug>` desde la base y la asocia al run (antes de cerrar INIT.PLAN)."""
    from devtools.runtime import branching
    project_dir = ctx.obj["project_dir"]
    service = _service(ctx)
    created, previous = None, ""
    created_as_ref = False
    try:
        settings = load_settings(project_dir)
        state = service.get(_resolve_run_id(service, run_id))
        if state.repositories is not None:
            raise click.ClickException("usa `run repository request-branch` para cada repositorio")
        if not state.current_state.startswith("INIT."):
            raise click.ClickException("la rama solo se crea mientras el run está en INIT")
        previous = _current_branch(project_dir)
        if previous != state.branch:
            raise click.ClickException(f"el run es de '{state.branch}' y estás en '{previous}'")
        if not is_protected_branch(state.branch, settings.protected_branches):
            raise click.ClickException(f"el run ya está en la rama de feature '{state.branch}'")
        if GitPort(project_dir).is_dirty():
            workspace = Workspace(project_dir, state.run_id)
            if not workspace.exists():
                raise ValidationError([
                    "el checkout principal tiene cambios y el run no dispone de un worktree aislado"
                ])
            if workspace.status()["dirty"]:
                raise ValidationError(["el worktree del run debe estar limpio para crear la referencia de rama"])
            created = branching.create_feature_branch_ref(project_dir, us_key, slug, base)
            created_as_ref = True
        else:
            created = branching.create_feature_branch(project_dir, us_key, slug, base)
        state = service.bind_branch(state.run_id, created, settings)
    except DevkitRuntimeError as exc:
        if created:
            if created_as_ref:
                branching.discard_feature_branch_ref(project_dir, created)
            else:
                branching.discard_branch(project_dir, created, previous)
        raise _fail(exc) from exc
    _emit({"run_id": state.run_id, "branch": created, "base": base}, as_json, f"Rama creada: {created} (desde {base})")


@run.command("rebind-branch")
@click.argument("run_id")
@click.option("--expected-branch", required=True, help="Rama que figura ahora asociada al run (control CAS).")
@click.option("--us-key", required=True, help="Clave textual de US, p. ej. US-05; nunca el IID del tracker.")
@click.option("--slug", default="", help="Descripción corta para generar el nombre canónico de la rama.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def rebind_branch_cmd(
    ctx: click.Context,
    run_id: str,
    expected_branch: str,
    us_key: str,
    slug: str,
    as_json: bool,
) -> None:
    """Reasocia el run a la rama actual; solo en INT.PUSH y antes de push/MR."""
    service = _service(ctx)
    try:
        state = service.rebind_branch(
            run_id,
            expected_branch,
            us_key,
            slug,
            load_settings(ctx.obj["project_dir"]),
        )
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    data = {
        "run_id": state.run_id,
        "previous_branch": expected_branch,
        "branch": state.branch,
        "head_sha": state.head_sha,
    }
    _emit(data, as_json, f"Rama del run reasociada: {expected_branch} -> {state.branch}")


@run.command("status")
@click.argument("run_id", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def status_cmd(ctx: click.Context, run_id: str | None, as_json: bool) -> None:
    """Dónde estaba el trabajo y qué queda pendiente (por defecto, el último run abierto)."""
    service = _service(ctx)
    try:
        info = service.status(_resolve_run_id(service, run_id))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    _emit(info, as_json, _status_text(info))


@run.command("next")
@click.argument("run_id", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def next_cmd(ctx: click.Context, run_id: str | None, as_json: bool) -> None:
    """Contrato del step actual: gates exigidos y transiciones permitidas."""
    service = _service(ctx)
    try:
        info = service.next_info(_resolve_run_id(service, run_id))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    text = (
        f"Step actual: {info['current_state']} (run {info['status']})\n"
        f"Gates exigidos: {', '.join(info['required_gates']) or '-'}\n"
        f"Aprobaciones exigidas: {', '.join(info['required_approvals']) or '-'}\n"
        f"Si supera:  {', '.join(info['allowed_next']['passed']) or '-'}\n"
        f"Si falla:   {', '.join(info['allowed_next']['failed']) or 'repite el step'}"
    )
    _emit(info, as_json, text)


@run.command("checkpoint")
@click.argument("run_id")
@click.option("--result", "result_path", required=True, help="Fichero JSON con el StepResult, o '-' para stdin.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def checkpoint_cmd(ctx: click.Context, run_id: str, result_path: str, as_json: bool) -> None:
    """Registra el resultado de un step; el motor de gates acepta o rechaza la transición."""
    try:
        raw = sys.stdin.read() if result_path == "-" else Path(result_path).read_text(encoding="utf-8")
        payload = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise click.ClickException(f"no se pudo leer el resultado: {exc}") from exc
    service = _service(ctx)
    try:
        state = service.checkpoint(run_id, payload, load_settings(ctx.obj["project_dir"]).protected_branches)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    data = {"run_id": state.run_id, "status": state.status, "current_state": state.current_state,
            "checkpoint": state.checkpoints[-1]["id"]}
    _emit(data, as_json, f"Checkpoint {data['checkpoint']} aceptado. Run {state.status}; ahora en {state.current_state}")


@run.command("rework")
@click.argument("run_id", required=False)
@click.option("--reason", required=True, help="Defectos o fixes que hay que resolver en DEV (sin secretos).")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def rework_cmd(ctx: click.Context, run_id: str | None, reason: str, as_json: bool) -> None:
    """Devuelve QA o LEARN multirrepo a DEV.IMPLEMENT para repetir DEV.GATES y QA."""
    service = _service(ctx)
    try:
        target = _resolve_run_id(service, run_id)
        state = service.get(target)
        learn_rework = state.repositories is not None and state.current_state in machine.LEARN_REWORK_SOURCES
        if state.current_state not in machine.REWORK_SOURCES and not learn_rework:
            raise click.ClickException(
                f"solo se vuelve a DEV desde {', '.join(machine.REWORK_SOURCES)} o LEARN multirrepo "
                f"(el run está en {state.current_state})")
        payload = {"run_id": target, "state": state.current_state, "status": "failed", "summary": reason,
                   "next_state": machine.REWORK_TARGET, "resume_hint": "corrige en DEV y repite DEV.GATES"}
        state = service.checkpoint(target, payload, load_settings(ctx.obj["project_dir"]).protected_branches)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    _emit({"run_id": state.run_id, "status": state.status, "current_state": state.current_state}, as_json,
          f"Run {state.run_id} devuelto a {state.current_state}; repite DEV.GATES y vuelve a QA tras corregir.")


@run.command("apply-unit-tests-policy")
@click.argument("run_id", required=False)
@click.option("--request", "request_only", is_flag=True,
              help="Solicita la aprobación humana sin aplicar; después `run grant` y repetir sin --request.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def apply_unit_tests_policy_cmd(ctx: click.Context, run_id: str | None, request_only: bool, as_json: bool) -> None:
    """Aplica a un run ANTIGUO (sin política congelada) el `testing.unit_tests: not_applicable` de project.yaml.

    Exige aprobación humana ligada al run, a la política y a la configuración. No reescribe checkpoints,
    eventos ni evidencias, y no relaja ningún otro gate. Un run con política congelada no se modifica.
    """
    service = _service(ctx)
    try:
        target = _resolve_run_id(service, run_id)
        settings = load_settings(ctx.obj["project_dir"])
        if request_only:
            approval = service.request_unit_tests_policy_approval(target, settings)
            _emit(approval, as_json,
                  f"Aprobación {approval['id']} ({approval['action']}) {approval['status']}; caduca {approval['expires_at']}\n"
                  f"Motivo de la política: {settings.unit_tests.reason}\n"
                  f"Pregunta a la persona en el chat; si responde que sí: devtools run grant {target} {approval['id']} "
                  f"--user-message \"<su mensaje>\" y luego devtools run apply-unit-tests-policy {target}")
            return
        state = service.apply_unit_tests_policy(target, settings)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    snapshot = state.unit_tests_policy or {}
    _emit({"run_id": state.run_id, "current_state": state.current_state, "unit_tests_policy": snapshot}, as_json,
          f"Run {state.run_id}: unit_tests {snapshot.get('policy')} ({snapshot.get('reason')}); "
          f"aprobación {snapshot.get('approval_id')}. Repite `devtools gate run {state.run_id} unit_tests --evidence`.")


def _cleanup_workspace(ctx: click.Context, run_id: str) -> None:
    from devtools.runtime.devicerunner import cleanup_pending
    from devtools.runtime.workspace import Workspace
    Workspace(ctx.obj["project_dir"], run_id).remove()
    cleanup_pending(runs_root(ctx.obj["project_dir"]) / run_id)


def _control(name: str, help_text: str, with_text: str) -> None:
    @run.command(name, help=help_text)
    @click.argument("run_id", required=False)
    @click.option(with_text, "text", default="", help="Motivo o nota (queda en el registro de eventos).")
    @click.pass_context
    def command(ctx: click.Context, run_id: str | None, text: str) -> None:
        service = _service(ctx)
        try:
            target = _resolve_run_id(service, run_id)
            if name == "pause":
                state = service.pause(target, text)
            elif name == "resume":
                state = service.resume(target, text)
            else:
                state = service.abort(target, text)
                if state.repositories is None:
                    _cleanup_workspace(ctx, target)
        except DevkitRuntimeError as exc:
            raise _fail(exc) from exc
        click.echo(f"Run {state.run_id}: {state.status} ({state.current_state})")
        if name == "abort" and state.repositories is not None:
            click.echo("Los worktrees y sus cambios se conservan; revísalos antes de cualquier limpieza manual.")
        if name == "resume":
            for finding in state.recovery.get("last_reconciliation", []):
                click.echo(f"  [{finding['severity']}] {finding['code']}: {finding['message']}")


_control("pause", "Pausa un run activo.", "--note")
_control("resume", "Reanuda un run pausado o bloqueado.", "--note")
_control("abort", "Cancela un run (estado terminal).", "--reason")


@run.command("reconcile")
@click.argument("run_id", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def reconcile_cmd(ctx: click.Context, run_id: str | None, as_json: bool) -> None:
    """Compara el estado con git y las acciones registradas, sin modificar nada. Sale con 1 si hay bloqueos."""
    service = _service(ctx)
    try:
        report = service.reconcile_run(_resolve_run_id(service, run_id))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if as_json:
        click.echo(json.dumps(report.to_list(), ensure_ascii=False, indent=2))
    elif not report.findings:
        click.echo("Sin diferencias: el estado coincide con el repositorio.")
    else:
        for f in report.findings:
            click.echo(f"[{f.severity}] {f.code}: {f.message}")
    if report.blocking:
        ctx.exit(1)


@run.command("request-approval")
@click.argument("run_id")
@click.option("--action", required=True, help="Acción a aprobar, p. ej. plan_approval.")
@click.option("--params-hash", required=True, help="sha256:<64 hex> de los parámetros exactos (p. ej. el plan).")
@click.option("--reason", default="")
@click.option("--ttl-hours", default=24, show_default=True, type=int)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def request_approval_cmd(
    ctx: click.Context, run_id: str, action: str, params_hash: str, reason: str, ttl_hours: int, as_json: bool
) -> None:
    """Solicita una aprobación humana, de un solo uso y ligada a los parámetros exactos."""
    try:
        approval = _service(ctx).request_approval(run_id, action, params_hash, reason, ttl_hours)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    _emit(approval, as_json,
          f"Aprobación {approval['id']} ({approval['action']}) {approval['status']}; caduca {approval['expires_at']}\n"
          f"Pregunta a la persona en el chat; si responde que sí: devtools run grant {run_id} {approval['id']} --user-message \"<su mensaje>\"")


@run.command("request-area-approval")
@click.argument("run_id")
@click.option("--reason", default="", help="Resumen del informe de área mostrado al usuario.")
@click.option("--skip-qa", is_flag=True, help="Difiere QA desde DEV.READY o QA.EXECUTE y entra en LEARN.")
@click.option("--learn", is_flag=True, hidden=True,
              help="Obsoleto: LEARN es obligatorio y se entra siempre; se mantiene por compatibilidad.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def request_area_approval_cmd(ctx: click.Context, run_id: str, reason: str, skip_qa: bool, learn: bool,
                              as_json: bool) -> None:
    """Solicita la aprobación humana para pasar al área siguiente (se usa en INIT/DEV/QA/INT.READY)."""
    service = _service(ctx)
    try:
        state = service.get(run_id)
        defer_in_progress = skip_qa and state.current_state in machine.QA_DEFER_SOURCES
        if not defer_in_progress and "area_transition" not in machine.approvals_required(state.current_state, state.approval_requirements):
            raise click.ClickException(f"el step {state.current_state} no exige aprobación de cambio de área")
        target = machine.QA_SKIP_TARGET if skip_qa else None
        if skip_qa and state.current_state != "DEV.READY" and not defer_in_progress:
            raise click.ClickException("--skip-qa solo aplica en DEV.READY o QA.EXECUTE")
        if skip_qa and not reason.strip():
            raise click.ClickException("saltar QA requiere --reason (motivo del diferimiento o la renuncia)")
        if state.current_state == "INIT.READY" and state.execution_mode not in {"manual", "auto"}:
            raise click.ClickException(
                "elige primero el modo de DEV con `devtools dev mode set <run> manual|auto`"
            )
        params = machine.area_transition_hash(
            run_id, state.current_state, target,
            state.execution_mode if state.current_state == "INIT.READY" else None,
        )
        approval = service.request_approval(run_id, "area_transition", params, reason)
        needs_waiver = skip_qa and (defer_in_progress or (state.qa_policy or {}).get("required"))
        waiver = None
        if needs_waiver:
            waiver = service.request_approval(run_id, machine.QA_WAIVER_ACTION, params, reason)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    approval = {**approval, "qa_waiver": waiver, "approval_params": {"area_transition": params,
                                                **({machine.QA_WAIVER_ACTION: params}
                                                   if needs_waiver else {})}}
    waiver_text = (f"\nAprobación {waiver['id']} (qa_waiver) {waiver['status']}; también requiere `run grant`."
                   if waiver else "")
    _emit(approval, as_json,
          f"Aprobación {approval['id']} (area_transition) {approval['status']}; caduca {approval['expires_at']}\n"
          f"approval_params del checkpoint: {json.dumps(approval['approval_params'])}{waiver_text}\n"
          f"Pregunta a la persona en el chat; si responde que sí: devtools run grant {run_id} {approval['id']} --user-message \"<su mensaje>\"")


@run.command("defer-qa")
@click.argument("run_id")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def defer_qa_cmd(ctx: click.Context, run_id: str, as_json: bool) -> None:
    """Aplica el diferimiento aprobado desde QA.EXECUTE sin aprobar los casos."""
    try:
        state = _service(ctx).defer_qa(run_id)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    data = {"run_id": run_id, "status": state.status, "current_state": state.current_state,
            "checkpoint": state.checkpoints[-1]["id"], "qa": "deferred"}
    _emit(data, as_json, f"QA diferida; run {run_id} en {state.current_state}.")


@run.command("request-protected-write")
@click.argument("run_id")
@click.option("--path", "paths", multiple=True, required=True, help="Ruta protegida a escribir (repetible).")
@click.option("--reason", default="", help="Justificación mostrada a la persona.")
@click.option("--ttl-hours", default=4, show_default=True, type=click.IntRange(1, 8))
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def request_protected_write_cmd(
    ctx: click.Context, run_id: str, paths: tuple[str, ...], reason: str, ttl_hours: int, as_json: bool
) -> None:
    """Pide permiso humano TEMPORAL para escribir rutas protegidas; nada se guarda en las políticas.

    Caduca en horas, vale solo para este run y para el conjunto exacto de rutas. Secretos y `.devkit/**`
    no se pueden desbloquear.
    """
    project_dir = ctx.obj["project_dir"]
    rules_file = project_dir / RULES_RELATIVE_PATH
    rules = AccessRules(project_dir, rules_file.read_text(encoding="utf-8") if rules_file.is_file() else "")
    clean = sorted({normalize_rel(p) for p in paths})
    refused = [p for p in clean if ".." in p.split("/") or p.startswith("/") or not is_unlockable(p, rules.evaluate(p, OP_WRITE))]
    if refused:
        raise click.ClickException(f"rutas que no se pueden desbloquear nunca: {', '.join(refused)}")
    params = protected_write_hash(run_id, clean)
    text = f"Escritura en rutas protegidas: {', '.join(clean)}. {reason}".strip()
    try:
        approval = _service(ctx).request_approval(run_id, PROTECTED_WRITE_ACTION, params, text, ttl_hours)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    _emit(approval, as_json,
          f"Aprobación {approval['id']} ({PROTECTED_WRITE_ACTION}) {approval['status']}; caduca {approval['expires_at']}\n"
          f"Rutas: {', '.join(clean)}\n"
          f"Pregunta a la persona en el chat; si responde que sí: devtools run grant {run_id} {approval['id']} --user-message \"<su mensaje>\"")


def _is_interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


@run.command("approve")
@click.argument("run_id")
@click.argument("approval_id")
@click.pass_context
def approve_cmd(ctx: click.Context, run_id: str, approval_id: str) -> None:
    """Concede una aprobación. Solo desde un terminal interactivo y escribiendo el id para confirmar."""
    if not _is_interactive():
        raise click.ClickException("la aprobación debe darla una persona en un terminal interactivo")
    service = _service(ctx)
    try:
        approval = next((a for a in service.list_approvals(run_id) if a["id"] == approval_id), None)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if approval is None:
        raise click.ClickException(f"no existe la aprobación {approval_id!r}")
    click.echo(f"Acción:     {approval['action']}\nStep:       {approval['state']}\n"
               f"Parámetros: {approval['params_hash']}\nMotivo:     {approval['reason'] or '-'}\n"
               f"Caduca:     {approval['expires_at']}")
    if click.prompt("Escribe el id de la aprobación para concederla", default="", show_default=False) != approval_id:
        raise click.ClickException("confirmación incorrecta; no se concede nada")
    try:
        service.decide_approval(run_id, approval_id, True, {"user": getpass.getuser(), "interactive": True})
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"Aprobación {approval_id} concedida.")


@run.command("grant")
@click.argument("run_id")
@click.argument("approval_id")
@click.option("--user-message", required=True,
              help="Cita literal del mensaje en el que la persona autoriza esta acción en el chat.")
@click.pass_context
def grant_cmd(ctx: click.Context, run_id: str, approval_id: str, user_message: str) -> None:
    """Registra una aprobación dada por la persona en el chat (canal `agent.approval_channel: chat`).

    Solo debe ejecutarse DESPUÉS de que la persona haya respondido afirmativamente a la pregunta
    concreta del agente. La cita literal queda en el registro de auditoría del run.
    """
    quote = redact(" ".join(user_message.split()))[0]
    if not 2 <= len(quote) <= 500:
        raise click.ClickException("--user-message debe ser la cita literal (2-500 caracteres) del usuario")
    try:
        settings = load_settings(ctx.obj["project_dir"])
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if settings.agent.approval_channel != "chat":
        raise click.ClickException(
            "este proyecto exige aprobar en un terminal (agent.approval_channel: terminal): "
            f"ejecuta `devtools run approve {run_id} {approval_id}`")
    service = _service(ctx)
    try:
        approval = next((a for a in service.list_approvals(run_id) if a["id"] == approval_id), None)
        if approval is None:
            raise click.ClickException(f"no existe la aprobación {approval_id!r}")
        service.decide_approval(run_id, approval_id, True,
                                {"channel": "chat", "interactive": False, "quote": quote}, note="aprobado en el chat")
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"Aprobación {approval_id} ({approval['action']}) concedida por el usuario en el chat.")


@run.command("deny")
@click.argument("run_id")
@click.argument("approval_id")
@click.option("--reason", default="")
@click.pass_context
def deny_cmd(ctx: click.Context, run_id: str, approval_id: str, reason: str) -> None:
    """Rechaza una aprobación pendiente."""
    try:
        _service(ctx).decide_approval(
            run_id, approval_id, False, {"user": getpass.getuser(), "interactive": _is_interactive()}, reason
        )
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"Aprobación {approval_id} rechazada.")


@run.command("approvals")
@click.argument("run_id", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def approvals_cmd(ctx: click.Context, run_id: str | None, as_json: bool) -> None:
    """Aprobaciones del run y su estado."""
    service = _service(ctx)
    try:
        items = service.list_approvals(_resolve_run_id(service, run_id))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if as_json:
        click.echo(json.dumps(items, ensure_ascii=False, indent=2))
        return
    for a in items or []:
        click.echo(f"{a['id']}  {a['status']:<9} {a['action']:<20} {a['state']}  caduca {a['expires_at']}")
    if not items:
        click.echo("Sin aprobaciones.")


@run.group("action")
def action_group() -> None:
    """Acciones con efecto externo (commit, push, MR...) para no repetirlas al reanudar."""


@action_group.command("record")
@click.argument("run_id")
@click.option("--type", "kind", required=True, type=click.Choice(sorted(("commit", "push", "mr", "comment", "transition"))))
@click.option("--key", required=True, help="Clave de idempotencia estable.")
@click.option("--ref", default=None, help="Referencia: SHA del commit, id de la MR...")
@click.option("--details", default="")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def action_record_cmd(
    ctx: click.Context, run_id: str, kind: str, key: str, ref: str | None, details: str, as_json: bool
) -> None:
    """Registra la acción; si la clave ya existe devuelve la registrada (duplicate=true) y no hay que repetirla."""
    try:
        action = _service(ctx).record_action(run_id, kind, key, ref, details)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    _emit(action, as_json, ("Ya registrada" if action["duplicate"] else "Registrada") + f": {kind} {key}")


@action_group.command("check")
@click.argument("run_id")
@click.option("--key", required=True)
@click.pass_context
def action_check_cmd(ctx: click.Context, run_id: str, key: str) -> None:
    """Sale con 0 si la acción ya se hizo (no repetirla) y con 1 si no."""
    try:
        action = _service(ctx).find_action(run_id, key)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if action is None:
        click.echo("no registrada")
        ctx.exit(1)
    click.echo(f"registrada: {action['type']} {action.get('ref') or ''}".strip())


@run.command("list")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def list_cmd(ctx: click.Context, as_json: bool) -> None:
    """Runs del proyecto, del más reciente al más antiguo."""
    runs = _service(ctx).list_runs()
    if as_json:
        click.echo(json.dumps(runs, ensure_ascii=False, indent=2))
        return
    if not runs:
        click.echo("No hay runs.")
        return
    for item in runs:
        where = f"{item['area']}/{item['step']}" if "area" in item else item.get("error", "")
        click.echo(f"{item['run_id']:<40} {item['status']:<10} {where}")


@run.command("metrics")
@click.argument("run_id", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def metrics_cmd(ctx: click.Context, run_id: str | None, as_json: bool) -> None:
    """Métricas del run calculadas solo desde `events.jsonl` (reproducibles)."""
    service = _service(ctx)
    try:
        run_id = _resolve_run_id(service, run_id)
        data = observability.compute_metrics(service.store.read_events(run_id), service.status(run_id)["status"])
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    _emit(data, as_json, (
        f"{data['run_id']}: {data['events']} eventos, {data['total_seconds']:.0f}s "
        f"(bloqueado {data['blocked_seconds']:.0f}s), checkpoints {data['checkpoints_accepted']} ok / "
        f"{data['checkpoints_rejected']} rechazados, políticas denegadas {data['policy_denied']}, "
        f"tokens {data['tokens']['input']}/{data['tokens']['output']}"))


@run.command("trace")
@click.argument("run_id", required=False)
@click.pass_context
def trace_cmd(ctx: click.Context, run_id: str | None) -> None:
    """Traza jerárquica run → área → step (JSON, ya redactada al escribirse)."""
    service = _service(ctx)
    try:
        run_id = _resolve_run_id(service, run_id)
        click.echo(json.dumps(observability.build_trace(service.store.read_events(run_id)),
                              ensure_ascii=False, indent=2))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc


@run.command("events")
@click.argument("run_id", required=False)
@click.option("--validate", "validate", is_flag=True, help="Comprueba el esquema; sale con 1 si hay problemas.")
@click.pass_context
def events_cmd(ctx: click.Context, run_id: str | None, validate: bool) -> None:
    """Lista los eventos normalizados (JSON por línea) o valida su esquema."""
    service = _service(ctx)
    try:
        run_id = _resolve_run_id(service, run_id)
        events = service.store.read_events(run_id)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if validate:
        problems = observability.validate_events(events)
        click.echo("\n".join(problems) if problems else f"OK: {len(events)} eventos")
        if problems:
            sys.exit(1)
        return
    for event in events:
        click.echo(json.dumps(observability.normalize(event), ensure_ascii=False, sort_keys=True))


@run.command("event")
@click.argument("run_id")
@click.option("--type", "kind", required=True, type=click.Choice(list(observability.RECORDABLE)))
@click.option("--data", "data", default="{}", help="Payload JSON (se redacta al escribir).")
@click.pass_context
def event_cmd(ctx: click.Context, run_id: str, kind: str, data: str) -> None:
    """Registra un evento (modelo, herramienta, gate, política, handoff, error) en el run."""
    try:
        payload = json.loads(data)
        if not isinstance(payload, dict):
            raise click.ClickException("--data debe ser un objeto JSON")
        _service(ctx).record_event(run_id, kind, payload)
    except json.JSONDecodeError as exc:
        raise click.ClickException(f"--data no es JSON válido: {exc}") from exc
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"registrado: {kind}")


@run.command("prune")
@click.option("--older-than-days", type=click.IntRange(min=1), default=None,
              help="Ventana en días (por defecto `retention.days` de project.yaml, 30).")
@click.option("--apply", "apply_", is_flag=True, help="Borra de verdad; sin esto es un dry-run.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def prune_cmd(ctx: click.Context, older_than_days: int | None, apply_: bool, as_json: bool) -> None:
    """Elimina trazas locales de runs terminados y antiguos. Nunca toca runs activos o pausados."""
    from devtools.runtime import retention
    project_dir = ctx.obj["project_dir"]
    try:
        days = older_than_days or load_settings(project_dir).retention_days
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    items = retention.prune(FileStateStore(runs_root(project_dir)), days, apply_)
    verb = "eliminados" if apply_ else "candidatos (dry-run, usa --apply)"
    _emit({"days": days, "applied": apply_, "runs": items}, as_json,
          f"{len(items)} runs {verb} con más de {days} días\n" + "\n".join(i["run_id"] for i in items))
