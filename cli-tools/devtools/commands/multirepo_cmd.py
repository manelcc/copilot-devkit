from __future__ import annotations

import json
from pathlib import Path

import click

from devtools.commands.init_cmd import _project_option
from devtools.commands.run_cmd import _fail, runs_root
from devtools.commands.stack_cmd import _parse_resolutions
from devtools.runtime import learn, multirepo_gates, multirepo_integration
from devtools.runtime.errors import DevkitRuntimeError
from devtools.runtime.findings import DecisionStore
from devtools.runtime.multirepo import repository
from devtools.runtime.scope import changed_files
from devtools.runtime.store import FileStateStore


@click.group(name="multirepo")
def multirepo() -> None:
    """Gates y acciones por repositorio de un único run coordinado."""


@multirepo.command("gate")
@_project_option
@click.argument("run_id")
@click.argument("gate", type=click.Choice(sorted(multirepo_gates.LOCAL_GATES)))
@click.option("--repo", "repo_id", required=True, help="Identificador del repositorio del run.")
@click.option("--profile", default=None, help="Perfil de stack; se detecta si es único.")
@click.option("--resolve", multiple=True, metavar="MÓDULO=PERFIL", help="Resolución explícita de un stack ambiguo.")
@click.option("--findings", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=None)
@click.option("--input", "input_file", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=None)
@click.option("--gradle-java-wrapper", is_flag=True,
              help="Invoca por Java sin script; verificar manualmente que no haya otras personalizaciones.")
@click.option("--gradle-offline", is_flag=True,
              help="Añade --offline a Gradle y exige distribución local; requiere --gradle-java-wrapper.")
@click.option("--cleanup-generated-file", "cleanup_files", multiple=True, metavar="RUTA",
              help="Retira un único fichero generado durante el gate si no existía antes.")
def gate_cmd(project_dir: Path, run_id: str, gate: str, repo_id: str, profile: str | None,
             resolve: tuple[str, ...], findings: Path | None, input_file: Path | None,
             gradle_java_wrapper: bool, gradle_offline: bool, cleanup_files: tuple[str, ...]) -> None:
    """Ejecuta un gate en el worktree de un repositorio y persiste su resultado."""
    if len(cleanup_files) > 1:
        raise click.UsageError("--cleanup-generated-file admite una sola ruta")
    try:
        result = multirepo_gates.execute(
            FileStateStore(runs_root(project_dir.resolve())), run_id, repo_id, gate, profile, findings,
            resolutions=_parse_resolutions(resolve), input_file=input_file,
            gradle_java_wrapper=gradle_java_wrapper, gradle_offline=gradle_offline,
            cleanup_generated_file=cleanup_files[0] if cleanup_files else None,
        )
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] not in ("passed", "not_applicable"):
        raise SystemExit(1)


@multirepo.command("signals")
@_project_option
@click.argument("run_id")
@click.option("--repo", "repo_id", required=True)
def signals_cmd(project_dir: Path, run_id: str, repo_id: str) -> None:
    """Muestra los archivos y señales de conocimiento de un repositorio."""
    store = FileStateStore(runs_root(project_dir.resolve()))
    try:
        state = store.load(run_id)
        multirepo_gates._integrity(store, state)
        repo, checkout, _ = multirepo_gates._context(store, state, repo_id)
        files = changed_files(checkout, repo["base_sha"])
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps({"repo_id": repo_id, "changed_files": files, "signals": learn.signals_from_files(files)},
                          ensure_ascii=False, indent=2))


@multirepo.command("aggregate")
@_project_option
@click.argument("run_id")
@click.argument("gate", type=click.Choice(sorted(multirepo_gates.LOCAL_GATES | set(multirepo_integration._ACTION_KEYS))))
def aggregate_cmd(project_dir: Path, run_id: str, gate: str) -> None:
    """Emite la evidencia común solo si todos los resultados siguen vigentes."""
    store = FileStateStore(runs_root(project_dir.resolve()))
    try:
        state = store.load(run_id)
        result = (multirepo_gates.aggregate(store, state, gate) if gate in multirepo_gates.LOCAL_GATES
                  else multirepo_integration.aggregate(store, state, gate))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))


@multirepo.command("decision")
@_project_option
@click.argument("run_id")
@click.argument("finding_id")
@click.option("--repo", "repo_id", required=True)
@click.option("--decision", "choice", type=click.Choice(["fix", "accept_debt", "ignore"]), required=True)
@click.option("--justification", default="")
def decision_cmd(project_dir: Path, run_id: str, finding_id: str, repo_id: str, choice: str,
                 justification: str) -> None:
    """Registra una decisión D.5 en el historial del repositorio correspondiente."""
    store = FileStateStore(runs_root(project_dir.resolve()))
    try:
        with store.lock(run_id):
            state = store.load(run_id)
            repository(state, repo_id)
            saved = DecisionStore(store._dir(run_id) / "repositories" / repo_id).record(
                finding_id, choice, justification,
            )
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps({"repo_id": repo_id, "finding_id": finding_id, **saved}, ensure_ascii=False, indent=2))


@multirepo.command("commit")
@_project_option
@click.argument("run_id")
@click.option("--repo", "repo_id", required=True)
def commit_cmd(project_dir: Path, run_id: str, repo_id: str) -> None:
    """Confirma las unidades del repositorio y registra cada SHA en el run."""
    try:
        result = multirepo_integration.commit(FileStateStore(runs_root(project_dir.resolve())), run_id, repo_id)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))


@multirepo.command("push")
@_project_option
@click.argument("run_id")
@click.option("--repo", "repo_id", required=True)
@click.option("--remote", default="origin", show_default=True)
@click.option("--expected-remote-head", default=None, help="SHA esperado; vacío si la rama aún no existe.")
def push_cmd(project_dir: Path, run_id: str, repo_id: str, remote: str, expected_remote_head: str | None) -> None:
    """Publica sin force y reconcilia el SHA del repositorio."""
    try:
        result = multirepo_integration.push(
            FileStateStore(runs_root(project_dir.resolve())), run_id, repo_id, remote, expected_remote_head,
        )
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))


def _adapters_for_repo(project_dir: Path, run_id: str, repo_id: str, env: str):
    from devtools.commands.int_cmd import _adapters
    from devtools.runtime.github_api import env_provider

    store = FileStateStore(runs_root(project_dir.resolve()))
    repo = repository(store.load(run_id), repo_id)
    root = Path(repo["root"])
    provider = env_provider(root, env)
    if provider not in ("gitlab", "github"):
        raise click.ClickException(f"{repo_id}: la MR/PR requiere un proveedor GitLab o GitHub configurado")
    scm, ci = _adapters(root, env)
    return store, scm, ci, provider


@multirepo.command("mr")
@_project_option
@click.argument("run_id")
@click.option("--repo", "repo_id", required=True)
@click.option("--env", default="default", show_default=True)
@click.option("--target", default=None, help="Rama de destino; por defecto, la base congelada.")
@click.option("--title", required=True)
@click.option("--description-file", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True)
def mr_cmd(project_dir: Path, run_id: str, repo_id: str, env: str, target: str | None, title: str,
           description_file: Path) -> None:
    """Crea o reconcilia una MR/PR en borrador para el repositorio seleccionado."""
    try:
        store, scm, _, provider = _adapters_for_repo(project_dir, run_id, repo_id, env)
        description = description_file.read_text(encoding="utf-8")
        result = multirepo_integration.change_request(
            store, run_id, repo_id, scm, provider, env, title, description, target,
        )
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    except OSError as exc:
        raise click.ClickException(f"no se pudo leer la descripción: {exc}") from exc
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))


@multirepo.command("ci")
@_project_option
@click.argument("run_id")
@click.option("--repo", "repo_id", required=True)
@click.option("--env", default="default", show_default=True)
def ci_cmd(project_dir: Path, run_id: str, repo_id: str, env: str) -> None:
    """Registra el resultado de CI del SHA exacto de un repositorio."""
    try:
        store, scm, ci, provider = _adapters_for_repo(project_dir, run_id, repo_id, env)
        result = multirepo_integration.check_ci(store, run_id, repo_id, scm, ci, provider, env)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] != "done":
        raise SystemExit(1)


@multirepo.command("request-merge")
@_project_option
@click.argument("run_id")
@click.option("--repo", "repo_id", required=True)
def request_merge_cmd(project_dir: Path, run_id: str, repo_id: str) -> None:
    """Solicita aprobación humana ligada a la MR/PR y el SHA de un repositorio."""
    try:
        approval = multirepo_integration.request_merge(
            FileStateStore(runs_root(project_dir.resolve())), run_id, repo_id,
        )
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(approval, indent=2, ensure_ascii=False))


@multirepo.command("merge")
@_project_option
@click.argument("run_id")
@click.option("--repo", "repo_id", required=True)
@click.option("--env", default="default", show_default=True)
@click.option("--approval-id", required=True)
def merge_cmd(project_dir: Path, run_id: str, repo_id: str, env: str, approval_id: str) -> None:
    """Fusiona una sola MR/PR después de su aprobación y de verificar CI."""
    try:
        store, scm, ci, provider = _adapters_for_repo(project_dir, run_id, repo_id, env)
        result = multirepo_integration.merge(store, run_id, repo_id, scm, ci, provider, env, approval_id)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))
