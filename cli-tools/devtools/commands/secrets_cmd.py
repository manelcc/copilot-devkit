from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import click

from devtools.runtime.redact import redact, scan_paths


def _git_lines(project_dir: Path, *args: str) -> list[str]:
    try:
        done = subprocess.run(["git", *args], cwd=project_dir, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise click.ClickException("no se pudo consultar git; indica las rutas explícitamente") from exc
    return [line for line in done.stdout.splitlines() if line]


def _candidate_files(project_dir: Path, paths: tuple[str, ...], staged: bool, everything: bool) -> list[str]:
    if paths:
        return list(paths)
    if staged:
        return _git_lines(project_dir, "diff", "--cached", "--name-only", "--diff-filter=ACMR")
    if everything:
        return _git_lines(project_dir, "ls-files")
    changed = _git_lines(project_dir, "diff", "--name-only", "HEAD", "--diff-filter=ACMR")
    untracked = _git_lines(project_dir, "ls-files", "--others", "--exclude-standard")
    return [p for p in dict.fromkeys([*changed, *untracked]) if not p.startswith(".devkit/runs/")]


def _inputs_hash(project_dir: Path, files: list[str]) -> str:
    digest = hashlib.sha256()
    for rel in sorted(files):
        path = project_dir / rel
        content = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "missing"
        digest.update(f"{rel}\0{content}\n".encode())
    return "sha256:" + digest.hexdigest()


SECRETS_EXCEPTION_ACTION = "secrets_exception"
MAX_EXCEPTION_TTL_HOURS = 168  # misma cota que `decision request-exception` y las aprobaciones del run
_EXCEPTIONS_FILE = "secrets-exceptions.json"
_EXCEPTION_FIELDS = ("finding_id", "file", "line", "kind", "justification", "approved_by", "approval_id",
                     "approved_at", "expires_at")


def _finding_id(project_dir: Path, rel: str, kind: str, line: int) -> str:
    """Identidad del hallazgo ligada al contenido del fichero: si este cambia, el id cambia."""
    path = project_dir / rel
    content = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "missing"
    digest = hashlib.sha256(f"{rel}\0{kind}\0{line}\0{content}".encode()).hexdigest()
    return f"SEC-{digest[:24]}"


def _exception_params_hash(run_id: str, finding_id: str, justification: str) -> str:
    digest = hashlib.sha256(f"{SECRETS_EXCEPTION_ACTION}\0{run_id}\0{finding_id}\0{justification}".encode())
    return "sha256:" + digest.hexdigest()


def _run_dir_of(project_dir: Path, run_id: str) -> Path:
    from devtools.commands.dev_cmd import _run_dir
    return _run_dir(project_dir, run_id)


def _exceptions_path(run_dir: Path) -> Path:
    return run_dir / _EXCEPTIONS_FILE


def _load_exceptions(run_dir: Path) -> dict[str, dict[str, Any]]:
    path = _exceptions_path(run_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or any(not isinstance(v, dict) for v in data.values()):
            raise ValueError("debe ser un objeto de excepciones")
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise click.ClickException(f"{_EXCEPTIONS_FILE} ilegible: {exc}") from exc
    return data


def _active_exceptions(run_dir: Path) -> dict[str, dict[str, Any]]:
    now = datetime.now(timezone.utc)
    active = {}
    for finding_id, exc in _load_exceptions(run_dir).items():
        try:
            valid = (all(isinstance(exc.get(f), (str, int)) and str(exc[f]).strip() for f in _EXCEPTION_FIELDS)
                     and exc["finding_id"] == finding_id and datetime.fromisoformat(exc["expires_at"]) > now)
        except (TypeError, ValueError):
            valid = False
        if valid:
            active[finding_id] = exc
    return active


def _scan_with_ids(project_dir: Path, files: list[str]) -> tuple[Any, list[tuple[str, Any, str]]]:
    report = scan_paths(project_dir, files)
    return report, [(rel, f, _finding_id(project_dir, rel, f.kind, f.line)) for rel, f in report.findings]


def _scan_options(func):
    for option in reversed((
        click.argument("paths", nargs=-1),
        click.option("--staged", is_flag=True, help="Solo los ficheros en el índice de git."),
        click.option("--all", "everything", is_flag=True, help="Todos los ficheros versionados."),
    )):
        func = option(func)
    return func


@click.group(name="secrets")
@click.option("--project-dir", type=click.Path(file_okay=False, path_type=Path), default=Path("."), show_default=True)
@click.pass_context
def secrets(ctx: click.Context, project_dir: Path) -> None:
    """Detección de secretos (gate secrets_scan). Nunca imprime el valor encontrado."""
    ctx.obj = {"project_dir": project_dir.resolve()}


@secrets.command("scan")
@_scan_options
@click.option("--evidence", is_flag=True, help="Imprime la evidencia del gate `secrets_scan` en JSON.")
@click.option("--run-id", default=None,
              help="Aplica las excepciones aprobadas y vigentes de este run (por hallazgo exacto).")
@click.pass_context
def scan_cmd(ctx: click.Context, paths: tuple[str, ...], staged: bool, everything: bool, evidence: bool,
             run_id: str | None) -> None:
    """Analiza los cambios (por defecto: modificados y sin seguimiento). Sale con 1 si encuentra algo."""
    project_dir: Path = ctx.obj["project_dir"]
    started = datetime.now(timezone.utc)
    files = _candidate_files(project_dir, paths, staged, everything)
    report, identified = _scan_with_ids(project_dir, files)
    active = _active_exceptions(_run_dir_of(project_dir, run_id)) if run_id else {}
    remaining = [item for item in identified if item[2] not in active]
    excepted_items = [item for item in identified if item[2] in active]
    excepted = len(excepted_items)
    finished = datetime.now(timezone.utc)
    passed = not remaining
    detail = (f"{report.scanned} ficheros analizados, {len(remaining)} hallazgos, "
              f"{excepted} con excepción aprobada, {len(report.skipped)} omitidos")
    if excepted_items:
        details = ", ".join(f"{item[2]} hasta {active[item[2]]['expires_at']}" for item in excepted_items)
        detail += f"; excepciones: {details}"
    if evidence:
        click.echo(json.dumps({
            "gate_id": "secrets_scan",
            "status": "passed" if passed else "failed",
            "tool": "devtools secrets scan",
            "inputs_hash": _inputs_hash(project_dir, files),
            "started_at": started.isoformat(timespec="seconds"),
            "finished_at": finished.isoformat(timespec="seconds"),
            "exit_code": 0 if passed else 1,
            "summary": detail,
        }, indent=2))
    else:
        for rel, finding, finding_id in remaining:
            click.echo(f"{rel}:{finding.line}: {finding.kind} [{finding_id}]")
        for _, _, finding_id in identified:
            if finding_id in active:
                click.echo(f"excepción aprobada {finding_id} hasta {active[finding_id]['expires_at']}")
        click.echo(detail + " (binarios o muy grandes).")
    if not passed:
        ctx.exit(1)


def _find_exact(project_dir: Path, paths: tuple[str, ...], staged: bool, everything: bool,
                finding_id: str) -> tuple[str, Any]:
    _, identified = _scan_with_ids(project_dir, _candidate_files(project_dir, paths, staged, everything))
    match = next(((rel, f) for rel, f, fid in identified if fid == finding_id), None)
    if match is None:
        raise click.ClickException(f"{finding_id} no es un hallazgo actual del escaneo (¿cambió el fichero?)")
    return match


@secrets.command("request-exception")
@click.argument("run_id")
@click.argument("finding_id")
@_scan_options
@click.option("--justification", required=True,
              help="Por qué es un falso positivo verificado (nunca incluyas el valor).")
@click.option("--ttl-hours", default=72, show_default=True, type=click.IntRange(1, MAX_EXCEPTION_TTL_HOURS))
@click.pass_context
def request_exception_cmd(ctx: click.Context, run_id: str, finding_id: str, paths: tuple[str, ...], staged: bool,
                          everything: bool, justification: str, ttl_hours: int) -> None:
    """Solicita aprobación humana temporal para un falso positivo concreto. Un secreto real se rota, no se exceptúa."""
    from devtools.commands.dev_cmd import _run_service
    from devtools.runtime.errors import DevkitRuntimeError
    project_dir: Path = ctx.obj["project_dir"]
    _run_dir_of(project_dir, run_id)
    _find_exact(project_dir, paths, staged, everything, finding_id)
    reason = redact(justification.strip())[0]
    if len(reason) < 10:
        raise click.ClickException("la justificación debe tener al menos 10 caracteres")
    try:
        approval = _run_service(project_dir).request_approval(
            run_id, SECRETS_EXCEPTION_ACTION, _exception_params_hash(run_id, finding_id, reason), reason, ttl_hours)
    except DevkitRuntimeError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Aprobación {approval['id']} ({SECRETS_EXCEPTION_ACTION}) solicitada; caduca {approval['expires_at']}\n"
               f"Confirma con la persona que {finding_id} es un falso positivo y no un secreto real; si responde que sí: "
               f"devtools run grant {run_id} {approval['id']} --user-message \"<su mensaje>\"\n"
               f"Después: devtools secrets apply-exception {run_id} {finding_id} {approval['id']}")


@secrets.command("apply-exception")
@click.argument("run_id")
@click.argument("finding_id")
@click.argument("approval_id")
@_scan_options
@click.pass_context
def apply_exception_cmd(ctx: click.Context, run_id: str, finding_id: str, approval_id: str, paths: tuple[str, ...],
                        staged: bool, everything: bool) -> None:
    """Registra la excepción solo con aprobación humana concedida y ligada a este run y hallazgo exactos."""
    from devtools.commands.dev_cmd import _run_service
    from devtools.runtime.errors import DevkitRuntimeError
    from devtools.runtime.gates import is_expired
    project_dir: Path = ctx.obj["project_dir"]
    run_dir = _run_dir_of(project_dir, run_id)
    rel, finding = _find_exact(project_dir, paths, staged, everything, finding_id)
    service = _run_service(project_dir)
    try:
        approval = next((a for a in service.list_approvals(run_id) if a.get("id") == approval_id), None)
        state = service.get(run_id)
    except DevkitRuntimeError as exc:
        raise click.ClickException(str(exc)) from exc
    now = datetime.now(timezone.utc)
    if (approval is None or approval.get("action") != SECRETS_EXCEPTION_ACTION
            or approval.get("status") != "granted" or is_expired(approval, now)):
        raise click.ClickException("la aprobación no existe, no está concedida o ha caducado")
    reason = approval.get("reason", "")
    by = approval.get("decided_by") or {}
    approver = by.get("user") if by.get("interactive") is True else (
        f"chat:{by['quote']}" if by.get("channel") == "chat" and by.get("quote") else None)
    if (approval.get("state") != state.current_state
            or approval.get("params_hash") != _exception_params_hash(run_id, finding_id, reason)
            or not approver or not approval.get("decided_at")):
        raise click.ClickException("la aprobación no corresponde al hallazgo/run actual o no es una decisión humana")
    requested = datetime.fromisoformat(approval["requested_at"])
    expires = datetime.fromisoformat(approval["expires_at"])
    if expires - requested > timedelta(hours=MAX_EXCEPTION_TTL_HOURS):
        raise click.ClickException("la caducidad supera el máximo permitido")
    record = {"finding_id": finding_id, "file": rel, "line": finding.line, "kind": finding.kind,
              "justification": reason, "approved_by": str(approver), "approval_id": approval_id,
              "approved_at": approval["decided_at"], "expires_at": approval["expires_at"]}
    data = _load_exceptions(run_dir)
    data[finding_id] = record
    _exceptions_path(run_dir).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    click.echo(f"Excepción registrada para {finding_id} ({rel}:{finding.line} {finding.kind}); caduca {record['expires_at']}.")
