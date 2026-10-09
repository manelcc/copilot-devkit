from __future__ import annotations

import json
from pathlib import Path

import click

from devtools.runtime.evals import load_scenarios, run_scenarios

DEFAULT_DIR = Path("docs/agentic-architecture/evals")


@click.group(name="eval")
def eval_group() -> None:
    """Evaluaciones deterministas del ciclo agéntico (sin red ni modelo)."""


@eval_group.command("run")
@click.option("--dir", "directory", type=click.Path(file_okay=False, path_type=Path), default=DEFAULT_DIR,
              show_default=True)
@click.option("--area", default=None, help="Filtra por área (INIT, DEV, INT, QA, SEC, OBS).")
@click.option("--min-score", type=float, default=1.0, show_default=True, help="Puntuación mínima (0-1).")
@click.option("--json", "as_json", is_flag=True)
def run_cmd(directory: Path, area: str | None, min_score: float, as_json: bool) -> None:
    """Ejecuta los escenarios; sale con 1 si la puntuación baja del mínimo (puerta de regresión)."""
    if not directory.is_dir():
        raise click.ClickException(f"no existe el dataset: {directory}")
    report = run_scenarios(load_scenarios(directory), area)
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for item in report["results"]:
            click.echo(f"{'OK  ' if item['passed'] else 'FAIL'} {item['id']} ({item['area']}/{item['kind']})")
            for problem in item["problems"]:
                click.echo(f"     - {problem}")
        click.echo(f"puntuación: {report['score']:.2%} ({report['passed']}/{report['total']})")
    if report["total"] == 0 or report["score"] < min_score:
        raise SystemExit(1)
