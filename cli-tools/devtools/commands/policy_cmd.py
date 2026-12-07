from __future__ import annotations

import json
import subprocess
from pathlib import Path

import click

from devtools.runtime.access import OP_READ, OP_WRITE, RULES_RELATIVE_PATH, AccessRules
from devtools.runtime.errors import DevkitRuntimeError
from devtools.runtime.projectconfig import load_settings

EXIT_REQUIRES_APPROVAL = 2
EXIT_DENIED = 3


def _read_rules_text(project_dir: Path, base_ref: str | None) -> str:
    """Las reglas deben leerse de la rama base para que el agente no pueda editarlas (03 §2.3b)."""
    if base_ref:
        spec = f"{base_ref}:{RULES_RELATIVE_PATH.as_posix()}"
        done = subprocess.run(["git", "show", spec], cwd=project_dir, capture_output=True, text=True, check=False)
        return done.stdout if done.returncode == 0 else ""
    path = project_dir / RULES_RELATIVE_PATH
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _load(ctx: click.Context, base_ref: str | None) -> AccessRules:
    project_dir: Path = ctx.obj["project_dir"]
    try:
        return AccessRules(project_dir, _read_rules_text(project_dir, base_ref))
    except DevkitRuntimeError as exc:
        raise click.ClickException(str(exc)) from exc


@click.group(name="policy")
@click.option(
    "--project-dir", type=click.Path(file_okay=False, path_type=Path), default=Path("."),
    show_default=True, help="Raíz del proyecto.",
)
@click.pass_context
def policy(ctx: click.Context, project_dir: Path) -> None:
    """Políticas del agente: reglas de acceso a ficheros e interruptor por proyecto."""
    ctx.obj = {"project_dir": project_dir.resolve()}


@policy.command("status")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def status_cmd(ctx: click.Context, as_json: bool) -> None:
    """Indica si el agente puede actuar en este proyecto. Sale con 3 si está desactivado."""
    try:
        settings = load_settings(ctx.obj["project_dir"])
    except DevkitRuntimeError as exc:
        raise click.ClickException(str(exc)) from exc
    data = {
        "enabled": settings.agent.enabled,
        "data_policy": settings.agent.data_policy,
        "protected_branches": list(settings.protected_branches),
    }
    click.echo(json.dumps(data, indent=2) if as_json else
               f"agente: {'activo' if data['enabled'] else 'DESACTIVADO'}; data_policy: {data['data_policy']}")
    if not settings.agent.enabled:
        ctx.exit(EXIT_DENIED)


@policy.command("check")
@click.argument("path")
@click.option("--op", type=click.Choice([OP_READ, OP_WRITE]), default=OP_WRITE, show_default=True)
@click.option("--base-ref", default=None, help="Lee las reglas de esta referencia git (p. ej. origin/develop).")
@click.option("--run-id", default=None, help="Registra la decisión como evento de política en este run.")
@click.pass_context
def check_cmd(ctx: click.Context, path: str, op: str, base_ref: str | None, run_id: str | None) -> None:
    """Decide si el agente puede leer o escribir PATH. Sale con 0 (permitido), 2 (aprobación) o 3 (denegado)."""
    decision = _load(ctx, base_ref).evaluate(path, op)
    click.echo(f"{decision.action}: {decision.reason}")
    if run_id:
        from devtools.commands.run_cmd import runs_root
        from devtools.runtime.service import RunService
        from devtools.runtime.store import FileStateStore
        RunService(FileStateStore(runs_root(ctx.obj["project_dir"]))).record_event(
            run_id, "policy", {"decision": decision.action, "path": path, "op": op, "reason": decision.reason})
    if decision.action == "deny":
        ctx.exit(EXIT_DENIED)
    if decision.action == "require_approval":
        ctx.exit(EXIT_REQUIRES_APPROVAL)


@policy.command("explain")
@click.argument("path")
@click.option("--base-ref", default=None)
@click.pass_context
def explain_cmd(ctx: click.Context, path: str, base_ref: str | None) -> None:
    """Muestra la regla que decide para lectura y escritura de PATH."""
    rules = _load(ctx, base_ref)
    for op in (OP_READ, OP_WRITE):
        decision = rules.evaluate(path, op)
        click.echo(f"{op:<6} -> {decision.action:<17} {decision.reason}")
