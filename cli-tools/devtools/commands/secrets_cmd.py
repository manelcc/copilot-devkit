from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import click

from devtools.runtime.redact import scan_paths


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


@click.group(name="secrets")
@click.option("--project-dir", type=click.Path(file_okay=False, path_type=Path), default=Path("."), show_default=True)
@click.pass_context
def secrets(ctx: click.Context, project_dir: Path) -> None:
    """Detección de secretos (gate secrets_scan). Nunca imprime el valor encontrado."""
    ctx.obj = {"project_dir": project_dir.resolve()}


@secrets.command("scan")
@click.argument("paths", nargs=-1)
@click.option("--staged", is_flag=True, help="Solo los ficheros en el índice de git.")
@click.option("--all", "everything", is_flag=True, help="Todos los ficheros versionados.")
@click.option("--evidence", is_flag=True, help="Imprime la evidencia del gate `secrets_scan` en JSON.")
@click.pass_context
def scan_cmd(ctx: click.Context, paths: tuple[str, ...], staged: bool, everything: bool, evidence: bool) -> None:
    """Analiza los cambios (por defecto: modificados y sin seguimiento). Sale con 1 si encuentra algo."""
    project_dir: Path = ctx.obj["project_dir"]
    started = datetime.now(timezone.utc)
    files = _candidate_files(project_dir, paths, staged, everything)
    report = scan_paths(project_dir, files)
    finished = datetime.now(timezone.utc)
    passed = not report.findings
    if evidence:
        click.echo(json.dumps({
            "gate_id": "secrets_scan",
            "status": "passed" if passed else "failed",
            "tool": "devtools secrets scan",
            "inputs_hash": _inputs_hash(project_dir, files),
            "started_at": started.isoformat(timespec="seconds"),
            "finished_at": finished.isoformat(timespec="seconds"),
            "exit_code": 0 if passed else 1,
            "summary": f"{report.scanned} ficheros analizados, {len(report.findings)} hallazgos, "
                       f"{len(report.skipped)} omitidos",
        }, indent=2))
    else:
        for rel, finding in report.findings:
            click.echo(f"{rel}:{finding.line}: {finding.kind}")
        click.echo(f"{report.scanned} ficheros analizados, {len(report.findings)} hallazgos, "
                   f"{len(report.skipped)} omitidos (binarios o muy grandes).")
    if not passed:
        ctx.exit(1)
