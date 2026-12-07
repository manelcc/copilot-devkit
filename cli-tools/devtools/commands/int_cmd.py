from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click

from devtools.commands.dev_cmd import _emit, _hash_of, _run_dir, _workdir
from devtools.commands.init_cmd import _evidence_option, _project_option
from devtools.commands.run_cmd import _fail, runs_root
from devtools.runtime import qa, scm_git
from devtools.runtime.cifailure import (
    DEFAULT_MAX_REPAIR_CYCLES,
    RepairJournal,
    classify,
)
from devtools.runtime.errors import DevkitRuntimeError, PolicyViolation
from devtools.runtime.git import GitPort
from devtools.runtime.github_api import (
    GitHubCi,
    GitHubScm,
    env_provider,
    load_github_config,
)
from devtools.runtime.gitlab_api import GitLabCi, GitLabScm
from devtools.runtime.mrtemplate import render_mr
from devtools.runtime.scope import check_no_relaxation
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore
from devtools.runtime.units import UnitStore
from devtools.runtime.workitem import load_gitlab_config, load_provider_environment
from devtools.runtime.workspace import diff_hash

DEFAULT_WAIT_SECONDS = 900
POLL_SECONDS = 15
TRANSPORT = None  # inyectable en tests; en producción se usa urllib


def _service(root: Path) -> RunService:
    return RunService(FileStateStore(runs_root(root)), git=GitPort(root))


def _require_single_repo(root: Path, run_id: str) -> None:
    store = FileStateStore(runs_root(root))
    if (store._dir(run_id) / "state.json").is_file() and store.load(run_id).repositories is not None:
        raise PolicyViolation("un run multirrepositorio requiere los comandos `devtools multirepo` con --repo")


def _adapters(root: Path, env: str) -> tuple[Any, Any]:
    try:
        if env_provider(root, env) == "github":
            gh = load_github_config(root, env)
            return GitHubScm(gh, dict(os.environ), TRANSPORT), GitHubCi(gh, dict(os.environ), TRANSPORT)
        config = load_gitlab_config(root, env)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    environment = load_provider_environment(root, config, dict(os.environ))
    return GitLabScm(config, environment, TRANSPORT), GitLabCi(config, environment, TRANSPORT)


_env_option = click.option("--env", default="dev", show_default=True, help="Entorno en .devkit/environments/.")
_cwd_option = click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None)


@click.group(name="integration")
def integration() -> None:
    """Integración: commits, push, MR/PR, CI y merge con aprobación explícita."""


@integration.group("commit")
def commit_group() -> None:
    """Commits agrupados por unidad, sin --amend ni force."""


@commit_group.command("plan")
@click.argument("run_id")
@_project_option
@_cwd_option
def commit_plan(run_id: str, project_dir: Path, cwd: Path | None) -> None:
    root = project_dir.resolve()
    units = UnitStore(_run_dir(root, run_id)).load()
    click.echo(json.dumps(scm_git.plan_commits(_workdir(root, run_id, cwd), units), indent=2, ensure_ascii=False))


@commit_group.command("run")
@click.argument("run_id")
@_project_option
@_cwd_option
@_evidence_option
def commit_run(run_id: str, project_dir: Path, cwd: Path | None, evidence: bool) -> None:
    """Un commit por unidad con cambios. Falla si hay cambios inesperados, secretos o binarios."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    work = _workdir(root, run_id, cwd)
    service = _service(root)
    units = UnitStore(_run_dir(root, run_id)).load()
    plan = scm_git.plan_commits(work, units)
    commits: list[dict[str, Any]] = []
    try:
        if plan["unexpected"]:
            raise PolicyViolation(f"cambios fuera de las unidades del plan: {plan['unexpected']}")
        for group in plan["groups"]:
            key = f"commit:{group['unit']}"
            existing = service.find_action(run_id, key)
            if existing:
                commits.append({"unit": group["unit"], "sha": existing["ref"], "duplicate": True})
                continue
            if not commits or all(c.get("duplicate") for c in commits):
                qa.assert_report_current(_run_dir(root, run_id), diff_hash(work, "HEAD"))
            if group["unit"] == scm_git.QUALITY_REPORTS_UNIT:
                message = f"docs(quality): {group['title']}"
            elif group["unit"] == scm_git.GRADLE_WRAPPER_UNIT:
                message = f"build(gradle): {group['title']}"
            else:
                message = f"feat({group['unit']}): {group['title'] or group['unit']}\n\nAC: {', '.join(group['ac_refs'])}"
            result = scm_git.commit_group(work, group, message)
            service.record_action(run_id, "commit", key, result["sha"], f"AC {group['ac_refs']}")
            commits.append({"unit": group["unit"], **result})
        passed, summary = True, f"{len(commits)} commit(s) registrados"
    except DevkitRuntimeError as exc:
        passed, summary = False, str(exc)
    _emit("commit_recorded", passed, "devtools-int-commit", _hash_of(commits, summary), started, summary, None,
          evidence, commits)
    if not passed:
        raise SystemExit(1)


@integration.command("push")
@click.argument("run_id")
@click.option("--branch", required=True)
@click.option("--remote", default="origin", show_default=True)
@click.option("--expected-remote-head", default=None, help="SHA esperado en el remoto (vacío = rama nueva).")
@_env_option
@_project_option
@_cwd_option
@_evidence_option
def push_cmd(run_id: str, branch: str, remote: str, expected_remote_head: str | None, env: str,
             project_dir: Path,
             cwd: Path | None, evidence: bool) -> None:
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    work = _workdir(root, run_id, cwd)
    service = _service(root)
    if env_provider(root, env) == "local":
        _emit("push_recorded", True, "devtools-int-push", _hash_of(branch, "local"), started,
              "proyecto local: sin remoto, push no aplica", None, evidence)
        return
    try:
        head = scm_git.run_git(work, "rev-parse", "HEAD").strip()
        key = f"push:{branch}:{head}"
        if service.find_action(run_id, key):
            passed, summary = True, f"push de {head[:8]} ya registrado"
        else:
            result = scm_git.push(work, remote, branch, expected_remote_head or None)
            service.record_action(run_id, "push", key, head, f"{remote}/{branch}")
            passed, summary = True, "push realizado" if result["pushed"] else "el remoto ya tenía el commit"
    except DevkitRuntimeError as exc:
        passed, summary = False, str(exc)
    _emit("push_recorded", passed, "devtools-int-push", _hash_of(branch, summary), started, summary, None, evidence)
    if not passed:
        raise SystemExit(1)


@integration.command("mr")
@click.argument("run_id")
@click.option("--branch", required=True)
@click.option("--target", default="develop", show_default=True)
@click.option("--title", required=True)
@click.option("--description-file", type=click.Path(dir_okay=False, path_type=Path), required=True)
@click.option("--protection", type=click.Choice(["off", "warn", "block"]), default="warn", show_default=True,
              help="Qué hacer si la rama destino no está protegida en el servidor.")
@_env_option
@_project_option
@_evidence_option
def mr_cmd(run_id: str, branch: str, target: str, title: str, description_file: Path, protection: str, env: str,
           project_dir: Path, evidence: bool) -> None:
    """Crea la MR en borrador o reutiliza la existente de esa rama (sin duplicados al reanudar)."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    service = _service(root)
    try:
        _require_single_repo(root, run_id)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if env_provider(root, env) == "local":
        _emit("mr_recorded", True, "devtools-int-mr", _hash_of(branch, "local"), started,
              "proyecto local: sin MR/PR; la integración se verifica con git en INT.MERGE", None, evidence)
        return
    try:
        scm, _ = _adapters(root, env)
        if protection != "off":
            info = scm.protection(target)
            if info["known"] and not info["protected"]:
                if protection == "block":
                    raise PolicyViolation(f"la rama {target} no está protegida en el servidor")
                click.echo(f"aviso: la rama {target} no está protegida en el servidor", err=True)
        description = description_file.read_text(encoding="utf-8")
        mr = scm.create_change_request(branch, target, title, description, draft=True)
        service.record_action(run_id, "mr", f"mr:{branch}", mr.id, mr.url)
        passed, summary = True, f"MR !{mr.id} {mr.url} (borrador={mr.draft})"
    except DevkitRuntimeError as exc:
        passed, summary = False, str(exc)
    _emit("mr_recorded", passed, "devtools-int-mr", _hash_of(branch, summary), started, summary, None, evidence)
    if not passed:
        raise SystemExit(1)


@integration.command("merge")
@click.argument("run_id")
@click.option("--branch", required=True)
@click.option("--target", default="develop", show_default=True)
@click.option("--approved-sha", required=True, help="SHA exacto de la MR/PR que el usuario aprobó en el chat.")
@click.option("--user-approved", is_flag=True, required=True,
              help="La persona confirmó explícitamente en el chat que autoriza esta fusión.")
@_env_option
@_project_option
@_evidence_option
def merge_cmd(run_id: str, branch: str, target: str, approved_sha: str, user_approved: bool, env: str,
              project_dir: Path, evidence: bool) -> None:
    """Fusiona una MR/PR tras consentimiento por chat y verifica el estado remoto."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    service = _service(root)
    try:
        state = service.get(run_id)
        if state.repositories is not None:
            raise PolicyViolation("un run multirrepositorio requiere `devtools multirepo merge --repo`")
        if state.status != "active" or state.current_state != "INT.MERGE":
            raise PolicyViolation("el merge solo se permite en un run activo situado en INT.MERGE")
        if not user_approved:
            raise PolicyViolation("se requiere un sí explícito del usuario antes de fusionar")
        if branch != state.branch:
            raise PolicyViolation("la rama indicada no coincide con la rama del run")
        provider = env_provider(root, env)
        if provider == "local":
            result = scm_git.merge_local(_workdir(root, run_id, None), branch, target, approved_sha)
            service.record_merge_result(run_id, "local", f"local-{approved_sha[:12]}", f"local:{target}",
                                       branch, target, approved_sha, user_approved)
            service.record_action(run_id, "merge", f"merge:{branch}:{approved_sha}", approved_sha,
                                  f"user-approved-in-chat; local; {branch}->{target}; sha={approved_sha}")
            _emit("merge_verified", True, "devtools-int-merge",
                  _hash_of("local", branch, target, approved_sha, "user-approved"), started,
                  f"{branch} integrada en {target} (local, verificado con git; {result['sha'][:12]})", None, evidence)
            return
        if provider not in ("gitlab", "github"):
            raise PolicyViolation(f"proveedor SCM no soportado para merge: {provider}")
        mr_action = service.find_action(run_id, f"mr:{branch}")
        if mr_action is None or not mr_action.get("ref"):
            raise PolicyViolation("no hay una MR/PR registrada para esta rama; completa antes el step INT.MR")
        if not str(mr_action["ref"]).isdigit():
            raise PolicyViolation("el identificador registrado de la MR/PR no es válido")

        scm, ci = _adapters(root, env)
        change_request = scm.get_change_request(str(mr_action["ref"]))
        if change_request.source_branch != branch or change_request.target_branch != target:
            raise PolicyViolation(
                f"la MR/PR apunta de {change_request.source_branch} a {change_request.target_branch}, "
                f"no de {branch} a {target}"
            )
        if not change_request.head_sha or change_request.head_sha != approved_sha:
            raise PolicyViolation(
                "el SHA actual de la MR/PR no coincide con el SHA aprobado; "
                "revisa CI y solicita aprobación de nuevo"
            )
        pipeline = ci.pipeline_for_sha(branch, change_request.head_sha)
        if pipeline is None or pipeline.status != "success":
            raise PolicyViolation(f"CI no está verde para el SHA aprobado {change_request.head_sha[:12]}")
        merged = scm.merge_change_request(str(mr_action["ref"]), approved_sha)
        if (
            merged.state != "merged" or merged.source_branch != branch or merged.target_branch != target
            or merged.head_sha != approved_sha
        ):
            raise PolicyViolation("el proveedor no confirmó una fusión de la MR/PR esperada")

        service.record_merge_result(
            run_id, provider, merged.id, merged.url, merged.source_branch, merged.target_branch,
            merged.head_sha, user_approved,
        )
        service.record_action(
            run_id, "merge", f"merge:{branch}:{approved_sha}", merged.id,
            f"user-approved-in-chat; {merged.url}; {branch}->{target}; sha={approved_sha}",
        )
        summary = f"MR/PR {merged.id} integrada en {target} para {approved_sha[:12]} (verificado por API)"
        summary += _move_story_to_testing(root, service, run_id)
        _emit(
            "merge_verified", True, "devtools-int-merge",
            _hash_of(provider, merged.id, branch, target, approved_sha, "user-approved"),
            started, summary, merged.url, evidence,
        )
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc


def _move_story_to_testing(root: Path, service: RunService, run_id: str) -> str:
    """Tras el merge la US pasa a TESTING; si GitLab falla el merge sigue válido y el gate INT.MERGE lo reclamará."""
    from devtools.commands.backlog_cmd import move_to_testing

    state = service.get(run_id)
    if not (state.backlog_transition or {}).get("verified"):
        return ""
    try:
        item = move_to_testing(root, service, run_id, state.work_item_id)
    except Exception as exc:  # noqa: BLE001 - el merge ya ocurrió: se informa y se puede reintentar
        click.echo(f"AVISO: no se pudo mover la US a TESTING ({exc}); reintenta con `devtools backlog testing`", err=True)
        return "; US pendiente de mover a TESTING"
    return f"; US #{item['id']} en TESTING"


@integration.group("ci")
def ci_group() -> None:
    """Estado, fallos y reintento del pipeline, correlados por SHA."""


def _pipeline(root: Path, env: str, branch: str, sha: str):
    _, ci = _adapters(root, env)
    return ci, ci.pipeline_for_sha(branch, sha)


@ci_group.command("status")
@click.option("--branch", required=True)
@click.option("--sha", required=True)
@click.option("--wait", "wait_seconds", type=int, default=0, help="Espera hasta N segundos a que termine.")
@_env_option
@_project_option
@_evidence_option
def ci_status(branch: str, sha: str, wait_seconds: int, env: str, project_dir: Path, evidence: bool) -> None:
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    if env_provider(root, env) == "local":
        _emit("ci_green", True, "devtools-int-ci", _hash_of(branch, sha, "local"), started,
              "proyecto local: sin CI remota; rigen los gates de DEV", None, evidence)
        return
    deadline = time.monotonic() + wait_seconds
    try:
        while True:
            _, pipeline = _pipeline(root, env, branch, sha)
            if pipeline is not None and pipeline.finished or time.monotonic() >= deadline:
                break
            time.sleep(POLL_SECONDS)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if pipeline is None:
        summary, passed = f"sin pipeline para {sha[:8]}", False
    else:
        summary, passed = f"pipeline {pipeline.id}: {pipeline.status}", pipeline.status == "success"
    _emit("ci_green", passed, "devtools-int-ci", _hash_of(branch, sha, summary), started, summary, None, evidence)
    if not passed:
        raise SystemExit(1)


@ci_group.command("failures")
@click.option("--branch", required=True)
@click.option("--sha", required=True)
@click.option("--changed-file", "changed", multiple=True)
@_env_option
@_project_option
def ci_failures(branch: str, sha: str, changed: tuple[str, ...], env: str, project_dir: Path) -> None:
    """Jobs fallidos con su clasificación; las trazas salen redactadas y son datos no fiables."""
    root = project_dir.resolve()
    try:
        ci, pipeline = _pipeline(root, env, branch, sha)
        if pipeline is None:
            raise click.ClickException(f"sin pipeline para {sha[:8]}")
        out = [{"job": j.name, "stage": j.stage, **classify(j.name, j.stage, j.log, list(changed)), "log_tail": j.log[-1500:]}
               for j in ci.failed_jobs(pipeline.id)]
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(out, indent=2, ensure_ascii=False))


@ci_group.command("retry")
@click.argument("run_id")
@click.option("--branch", required=True)
@click.option("--sha", required=True)
@_env_option
@_project_option
def ci_retry(run_id: str, branch: str, sha: str, env: str, project_dir: Path) -> None:
    """Un reintento por SHA y causa transitoria; no se reintenta dos veces el mismo pipeline."""
    root = project_dir.resolve()
    service = _service(root)
    key = f"ci-retry:{sha}"
    try:
        _require_single_repo(root, run_id)
        if service.find_action(run_id, key):
            raise PolicyViolation("ya se reintentó el pipeline de este SHA: escalar en lugar de repetir")
        ci, pipeline = _pipeline(root, env, branch, sha)
        if pipeline is None:
            raise click.ClickException(f"sin pipeline para {sha[:8]}")
        result = ci.retry_pipeline(pipeline.id)
        service.record_action(run_id, "comment", key, None, f"retry {pipeline.id}")
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"reintento lanzado: pipeline {result.id} ({result.status})")


@integration.group("repair")
def repair_group() -> None:
    """Bucle acotado de CI_REPAIR con diario."""


@repair_group.command("record")
@click.argument("run_id")
@click.option("--job", "gate", required=True)
@click.option("--root-cause", required=True)
@click.option("--hypothesis", required=True)
@click.option("--change", required=True)
@click.option("--evidence-text", "evidence_text", required=True)
@click.option("--result", type=click.Choice(["passed", "failed"]), required=True)
@click.option("--max-cycles", type=int, default=DEFAULT_MAX_REPAIR_CYCLES, show_default=True)
@_project_option
def repair_record(run_id: str, gate: str, root_cause: str, hypothesis: str, change: str, evidence_text: str,
                  result: str, max_cycles: int, project_dir: Path) -> None:
    root = project_dir.resolve()
    try:
        _require_single_repo(root, run_id)
        entry = RepairJournal(_run_dir(root, run_id), max_cycles).record(
            gate=gate, root_cause=root_cause, hypothesis=hypothesis, change=change, evidence=evidence_text,
            result=result)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"ciclo {entry['n']} registrado ({entry['result']})")


@repair_group.command("status")
@click.argument("run_id")
@click.option("--max-cycles", type=int, default=DEFAULT_MAX_REPAIR_CYCLES, show_default=True)
@click.option("--base", default="HEAD~1", show_default=True)
@click.option("--check-no-relaxation", "check_relax", is_flag=True,
              help="Verifica que la reparación no relaja CI, umbrales ni tests.")
@_project_option
@_cwd_option
@_evidence_option
def repair_status(run_id: str, max_cycles: int, base: str, check_relax: bool, project_dir: Path, cwd: Path | None,
                  evidence: bool) -> None:
    """Gate repair_verified: el último ciclo pasó, sin escalado ni relajación de calidad."""
    root = project_dir.resolve()
    try:
        _require_single_repo(root, run_id)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    started = datetime.now(timezone.utc)
    status = RepairJournal(_run_dir(root, run_id), max_cycles).status()
    problems = []
    if check_relax:
        problems = check_no_relaxation(_workdir(root, run_id, cwd), base)["findings"]
    passed = status["resolved"] and not status["escalate"] and not problems
    summary = (f"reparación {'verificada' if passed else 'no verificada'}: {status['iterations']}/{status['limit']} "
               f"ciclos" + (f"; {status['reason']}" if status["reason"] else "")
               + (f"; relajación detectada: {len(problems)}" if problems else ""))
    _emit("repair_verified", passed, "devtools-int-repair", _hash_of(status["summary"], problems), started, summary,
          None, evidence, status)
    if not passed:
        raise SystemExit(1)


@integration.command("render-mr")
@click.argument("run_id")
@click.option("--branch", required=True)
@click.option("--validation", multiple=True)
@click.option("--decision", multiple=True)
@click.option("--risk", multiple=True)
@click.option("--work-item", default=None)
@_project_option
@_cwd_option
def render_mr_cmd(run_id: str, branch: str, validation: tuple[str, ...], decision: tuple[str, ...],
                  risk: tuple[str, ...], work_item: str | None, project_dir: Path, cwd: Path | None) -> None:
    """Renderizador v2 de compatibilidad; el flujo normal INT usa devkit-mr-description-generator."""
    root = project_dir.resolve()
    state = FileStateStore(runs_root(root)).load(run_id)
    head = scm_git.run_git(_workdir(root, run_id, cwd), "rev-parse", "HEAD").strip()
    units = UnitStore(_run_dir(root, run_id)).load()
    plan = getattr(state, "plan_hash", None)
    click.echo(render_mr(run_id, branch, head, plan, units, list(validation), list(decision), list(risk),
                         work_item=work_item), nl=False)
