from __future__ import annotations

import json
import os
from pathlib import Path

import click

from devtools.commands.run_cmd import _fail
from devtools.runtime.backlog import MAX_CANDIDATES, GitLabBacklog, load_backlog_config
from devtools.runtime.errors import DevkitRuntimeError
from devtools.runtime.workitem import WorkItemUnavailable, load_gitlab_config, load_provider_environment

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
    """Lista las US candidatas: las IN-PROGRESS primero y luego BACKLOG por prioridad. Solo lectura."""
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
        click.echo(f"{number}. #{item['id']} [{item['state']}] {item['title']} — {item['repo'] or 'sin repo'}, {prio}\n   {item['url']}")


@backlog.command("start")
@click.argument("us_id")
@_project_option
@click.option("--json", "as_json", is_flag=True)
def start_cmd(us_id: str, project_dir: Path, as_json: bool) -> None:
    """Mueve la US elegida de BACKLOG a IN-PROGRESS y verifica la respuesta. Idempotente."""
    try:
        adapter, _ = _adapter(project_dir)
        item = adapter.start(us_id.lstrip("#").removeprefix("US-"))
    except WorkItemUnavailable as exc:
        raise click.ClickException(f"BLOCKED: {exc}") from exc
    except (DevkitRuntimeError, ValueError) as exc:
        raise _fail(exc) if isinstance(exc, DevkitRuntimeError) else click.ClickException(f"id no válido: {us_id}") from exc
    if as_json:
        click.echo(json.dumps(item, indent=2, ensure_ascii=False))
    else:
        click.echo(f"US #{item['id']} {'movida a' if item['moved'] else 'ya estaba en'} IN-PROGRESS: {item['title']}")
