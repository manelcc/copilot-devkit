from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import click

from devtools.commands.run_cmd import _fail
from devtools.runtime.backlog import MAX_CANDIDATES, GitLabBacklog, load_backlog_config
from devtools.runtime.errors import DevkitRuntimeError, TransitionError, ValidationError
from devtools.runtime.evidence import build_evidence
from devtools.runtime.git import GitPort
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore
from devtools.runtime.workitem import (
    ManualWorkItemAdapter,
    WorkItemUnavailable,
    load_gitlab_config,
    load_provider_environment,
)

_project_option = click.option("--project-dir", type=click.Path(file_okay=False, path_type=Path),
                               default=Path("."), show_default=True)


def _adapter(project_dir: Path) -> tuple[GitLabBacklog, int]:
    config = load_backlog_config(project_dir.resolve())
    if config.provider != "gitlab":
        raise click.ClickException(f"el backlog de '{config.provider}' está pendiente: de momento solo gitlab")
    provider = load_gitlab_config(project_dir.resolve(), config.env)
    environment = load_provider_environment(project_dir.resolve(), provider, dict(os.environ))
    return GitLabBacklog(project_dir.resolve(), config, environment), config.candidates


@click.group(name="backlog")
def backlog() -> None:
    """Backlog del proyecto (configurado en `.devkit/project.yaml`, sección `backlog`)."""


@backlog.command("candidates")
@_project_option
@click.option("--limit", type=click.IntRange(1, MAX_CANDIDATES), default=None,
              help="Número de candidatas (por defecto `backlog.candidates`, 4).")
@click.option("--json", "as_json", is_flag=True)
def candidates_cmd(project_dir: Path, limit: int | None, as_json: bool) -> None:
    """Lista candidatas según backlog.candidate_order; no verifica dependencias. Solo lectura."""
    try:
        adapter, default = _adapter(project_dir)
        items = adapter.candidates(limit or default)
    except WorkItemUnavailable as exc:
        raise click.ClickException(f"BLOCKED: {exc}") from exc
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if as_json:
        click.echo(json.dumps(items, indent=2, ensure_ascii=False))
        return
    if not items:
        click.echo("No hay US candidatas.")
    for number, item in enumerate(items, 1):
        prio = f"P{item['priority']}" if item["priority"] != 99 else "sin prioridad"
        if item["rank"] != 9999:
            prio += f".{item['rank']:04d}"
        click.echo(f"{number}. #{item['id']} [{item['state']}] {item['title']} — {item['repo'] or 'sin repo'}, {prio}\n   {item['url']}")


@backlog.command("start")
@click.argument("us_id")
@_project_option
@click.option("--run-id", default=None, help="Registra el cambio confirmado en el run durante INIT.WORK_ITEM.")
@click.option("--evidence", "emit_evidence", is_flag=True, help="Imprime evidencia JSON para el checkpoint.")
@click.option("--json", "as_json", is_flag=True)
def start_cmd(us_id: str, project_dir: Path, run_id: str | None,
              emit_evidence: bool, as_json: bool) -> None:
    """Mueve la US elegida de BACKLOG a IN-PROGRESS y verifica la respuesta. Idempotente."""
    started = datetime.now(timezone.utc)
    try:
        if emit_evidence and not run_id:
            raise click.ClickException("--evidence requiere --run-id para vincular la transición al run")
        adapter, _ = _adapter(project_dir)
        service = (
            RunService(
                FileStateStore(project_dir.resolve() / ".devkit" / "runs"),
                git=GitPort(project_dir.resolve()),
            )
            if run_id else None
        )
        if service and run_id:
            state = service.get(run_id)
            expected_id = state.work_item_id.removeprefix("US-").lstrip("#")
            requested_id = us_id.lstrip("#").removeprefix("US-")
            if state.current_state != "INIT.WORK_ITEM":
                raise TransitionError(["el cambio del backlog para el run solo se admite durante INIT.WORK_ITEM"])
            if expected_id != requested_id:
                raise ValidationError([
                    f"la US #{requested_id} no coincide con la US #{expected_id} asociada al run"
                ])
        item = adapter.start(us_id.lstrip("#").removeprefix("US-"))
        if service and run_id:
            service.record_backlog_transition(
                run_id, item["id"], "gitlab", item["state"], item["labels"],
                adapter.backlog.label("in_progress"), adapter.backlog.label("backlog"),
            )
    except WorkItemUnavailable as exc:
        raise click.ClickException(f"BLOCKED: {exc}") from exc
    except (DevkitRuntimeError, ValueError) as exc:
        raise _fail(exc) if isinstance(exc, DevkitRuntimeError) else click.ClickException(f"id no válido: {us_id}") from exc
    if emit_evidence:
        digest = hashlib.sha256(
            f"gitlab\0{item['id']}\0{item['state']}\0{','.join(sorted(item['labels']))}".encode()
        ).hexdigest()
        click.echo(json.dumps(build_evidence(
            "backlog_in_progress", True, "devtools backlog start (GitLab)",
            f"sha256:{digest}", started, datetime.now(timezone.utc),
            f"GitLab confirmó la US #{item['id']} en IN-PROGRESS",
        ), indent=2, ensure_ascii=False))
        return
    if as_json:
        click.echo(json.dumps(item, indent=2, ensure_ascii=False))
    else:
        click.echo(f"US #{item['id']} {'movida a' if item['moved'] else 'ya estaba en'} IN-PROGRESS: {item['title']}")


@backlog.command("confirm")
@click.argument("us_id")
@_project_option
@click.option("--run-id", required=True, help="Run activo durante INIT.WORK_ITEM.")
@click.option("--confirm-in-progress", is_flag=True, required=True,
              help="Confirma que el usuario comprobó en GitLab que la US está en IN-PROGRESS.")
@click.option("--evidence", "emit_evidence", is_flag=True, required=True,
              help="Imprime evidencia JSON para el checkpoint.")
def confirm_cmd(us_id: str, project_dir: Path, run_id: str, confirm_in_progress: bool,
                emit_evidence: bool) -> None:
    """Registra una confirmación humana explícita cuando GitLab no está accesible."""
    started = datetime.now(timezone.utc)
    try:
        if not confirm_in_progress:
            raise click.ClickException("--confirm-in-progress es obligatorio")
        service = RunService(
            FileStateStore(project_dir.resolve() / ".devkit" / "runs"),
            git=GitPort(project_dir.resolve()),
        )
        state = service.record_backlog_user_confirmation(run_id, us_id)
    except (DevkitRuntimeError, ValueError) as exc:
        raise _fail(exc) if isinstance(exc, DevkitRuntimeError) else click.ClickException(f"id no válido: {us_id}") from exc

    transition = state.backlog_transition or {}
    digest = hashlib.sha256(
        f"gitlab\0{transition['work_item_id']}\0{transition['state']}\0user_confirmed".encode()
    ).hexdigest()
    click.echo(json.dumps(build_evidence(
        "backlog_in_progress", True, "confirmación explícita del usuario (GitLab no accesible)",
        f"sha256:{digest}", started, datetime.now(timezone.utc),
        f"El usuario confirmó que la US #{transition['work_item_id']} está en IN-PROGRESS; "
        "no verificado automáticamente por GitLab",
    ), indent=2, ensure_ascii=False))


@backlog.command("local-start")
@click.argument("us_id")
@_project_option
@click.option("--run-id", required=True, help="Run activo durante INIT.WORK_ITEM.")
@click.option("--manual-file", required=True, type=click.Path(dir_okay=False, path_type=Path),
              help="Historia Markdown local con front matter y estado IN-PROGRESS.")
@click.option("--evidence", "emit_evidence", is_flag=True, required=True,
              help="Imprime evidencia JSON para el checkpoint.")
def local_start_cmd(us_id: str, project_dir: Path, run_id: str, manual_file: Path,
                    emit_evidence: bool) -> None:
    """Registra estado IN-PROGRESS de una historia local tras verificar su front matter."""
    started = datetime.now(timezone.utc)
    root = project_dir.resolve()
    path = manual_file if manual_file.is_absolute() else root / manual_file
    try:
        adapter = ManualWorkItemAdapter(path)
        item = adapter.fetch(us_id.removeprefix("US-").lstrip("#"))
        provenance = adapter.provenance()
        if item.state.upper() != "IN-PROGRESS":
            raise ValidationError([f"{path.name}: el estado debe ser IN-PROGRESS"])
        service = RunService(FileStateStore(root / ".devkit" / "runs"), git=GitPort(root))
        state = service.get(run_id)
        expected_id = state.work_item_id.removeprefix("US-").lstrip("#")
        if state.current_state != "INIT.WORK_ITEM":
            raise TransitionError(["el cambio del backlog para el run solo se admite durante INIT.WORK_ITEM"])
        if item.id != expected_id:
            raise ValidationError(["la historia local no coincide con la US asociada al run"])
        service.record_local_backlog_transition(
            run_id, item.id, str(path), provenance["validated_by"], item.content_hash,
        )
    except WorkItemUnavailable as exc:
        raise click.ClickException(f"BLOCKED: {exc}") from exc
    except (DevkitRuntimeError, ValueError) as exc:
        raise _fail(exc) if isinstance(exc, DevkitRuntimeError) else click.ClickException(f"id no válido: {us_id}") from exc

    digest = hashlib.sha256(
        f"local\0{item.id}\0{item.state}\0{item.content_hash}\0{provenance['validated_by']}".encode()
    ).hexdigest()
    click.echo(json.dumps(build_evidence(
        "backlog_in_progress", True, "devtools backlog local-start",
        f"sha256:{digest}", started, datetime.now(timezone.utc),
        f"El backlog local confirma US-{item.id} en IN-PROGRESS; validado por {provenance['validated_by']}",
    ), indent=2, ensure_ascii=False))


@backlog.command("testing")
@click.argument("us_id")
@_project_option
@click.option("--run-id", required=True, help="Run en INT.MERGE con la fusión ya verificada.")
@click.option("--json", "as_json", is_flag=True)
def testing_cmd(us_id: str, project_dir: Path, run_id: str, as_json: bool) -> None:
    """Mueve la US de IN-PROGRESS a TESTING tras fusionar la MR/PR y lo registra en el run. Idempotente."""
    try:
        service = RunService(FileStateStore(project_dir.resolve() / ".devkit" / "runs"),
                             git=GitPort(project_dir.resolve()))
        item = move_to_testing(project_dir, service, run_id, us_id)
    except WorkItemUnavailable as exc:
        raise click.ClickException(f"BLOCKED: {exc}") from exc
    except (DevkitRuntimeError, ValueError) as exc:
        raise _fail(exc) if isinstance(exc, DevkitRuntimeError) else click.ClickException(f"id no válido: {us_id}") from exc
    if as_json:
        click.echo(json.dumps(item, indent=2, ensure_ascii=False))
    else:
        click.echo(f"US #{item['id']} {'movida a' if item['moved'] else 'ya estaba en'} TESTING: {item['title']}")


def move_to_testing(project_dir: Path, service: RunService, run_id: str, us_id: str) -> dict:
    """Mueve la US a TESTING en GitLab y registra la confirmación en el run (usado también por el merge)."""
    state = service.get(run_id)
    requested = us_id.lstrip("#").removeprefix("US-")
    if requested != state.work_item_id.removeprefix("US-").lstrip("#"):
        raise ValidationError([f"la US #{requested} no coincide con la US del run"])
    if not state.merge_result or state.merge_result.get("verified") is not True:
        raise TransitionError(["la US solo pasa a TESTING después de verificar la fusión de la MR/PR"])
    adapter, _ = _adapter(project_dir)
    item = adapter.finish(requested)
    service.record_backlog_testing(run_id, item["id"], item["labels"],
                                   adapter.backlog.label("in_progress"), adapter.backlog.label("testing"))
    return item
