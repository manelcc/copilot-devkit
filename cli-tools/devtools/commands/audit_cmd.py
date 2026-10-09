from __future__ import annotations

import json
from pathlib import Path

import click

from devtools.runtime.repoaudit import audit_problems, audit_repo


@click.group(name="repo")
def repo() -> None:
    """Consolidación del repositorio DevKit."""


@repo.command("audit")
@click.option("--root", type=click.Path(file_okay=False, exists=True, path_type=Path), default=Path("."))
@click.option("--strict", is_flag=True, help="Sale con 1 si hay divergencias, duplicados o nombres sin prefijo.")
@click.option("--json", "as_json", is_flag=True)
def audit_cmd(root: Path, strict: bool, as_json: bool) -> None:
    """Compara `.github/{agents,skills}` con el origen y detecta artefactos sin prefijo `devkit-`."""
    report = audit_repo(root.resolve())
    problems = audit_problems(report)
    if as_json:
        click.echo(json.dumps({**report, "problems": problems}, ensure_ascii=False, indent=2))
    else:
        click.echo("\n".join(f"- {p}" for p in problems) or "Sin hallazgos.")
        click.echo(f"{len(problems)} hallazgos · {report['counts']}")
    if strict and problems:
        raise SystemExit(1)
