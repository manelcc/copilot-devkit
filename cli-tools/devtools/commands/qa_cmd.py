from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click
import yaml

from devtools.commands.dev_cmd import _emit, _run_dir
from devtools.commands.init_cmd import _evidence_option, _project_option
from devtools.commands.run_cmd import _fail, runs_root
from devtools.runtime import gates, journey as journeys, qa
from devtools.runtime.devicerunner import runner_for
from devtools.runtime.errors import DevkitRuntimeError
from devtools.runtime.store import FileStateStore
from devtools.runtime.units import UnitStore

SUITE_RELATIVE = Path("qa") / "regression" / "index.json"
PROMOTE_ACTION = "promote_regression"


def _approved(project_dir: Path, overrides: tuple[str, ...]) -> dict[str, str]:
    """Frameworks aprobados por capa: `qa.approved_frameworks` del project.yaml o `--framework capa=nombre`."""
    approved: dict[str, str] = {}
    path = project_dir / ".devkit" / "project.yaml"
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        section = (data.get("qa") or {}).get("approved_frameworks") or {} if isinstance(data, dict) else {}
        approved.update({str(k): str(v) for k, v in section.items()})
    for item in overrides:
        layer, sep, name = item.partition("=")
        if not sep or layer not in qa.LAYERS:
            raise click.BadParameter(f"usa capa=framework con capa en {list(qa.LAYERS)}", param_hint="--framework")
        approved[layer] = name
    return approved


def _acceptance(path: Path) -> list[dict[str, str]]:
    data = qa.read_json(path, "criterios de aceptación")
    if not isinstance(data, list) or not all(isinstance(i, dict) and "id" in i for i in data):
        raise click.ClickException("los criterios deben ser una lista JSON de {id, text}")
    return data


_framework_option = click.option("--framework", "frameworks", multiple=True, help="capa=framework aprobado.")


@click.group(name="qa")
def qa_group() -> None:
    """Área QA (Ola 5): plan de riesgo, trazabilidad, ejecución, triage y regresión."""


@qa_group.command("plan")
@click.argument("run_id")
@click.option("--acceptance", "acceptance_file", type=click.Path(dir_okay=False, path_type=Path), required=True)
@click.option("--build-sha", required=True)
@click.option("--ui", is_flag=True, help="El cambio toca UI.")
@_framework_option
@_project_option
@_evidence_option
def plan_cmd(run_id: str, acceptance_file: Path, build_sha: str, ui: bool, frameworks: tuple[str, ...],
             project_dir: Path, evidence: bool) -> None:
    """Genera `qa/test-plan.json` y `qa/traceability-matrix.json`; gate qa_plan."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    run_dir = _run_dir(root, run_id)
    try:
        acs = _acceptance(acceptance_file)
        units = UnitStore(run_dir).load() if UnitStore(run_dir).exists() else []
        approved = _approved(root, frameworks)
        plan = qa.build_plan(acs, units, approved, ui, build_sha)
        problems = qa.validate_matrix(plan, [str(a["id"]) for a in acs], approved)
        qa.write_json(qa.qa_dir(run_dir) / "test-plan.json", plan)
        qa.write_json(qa.qa_dir(run_dir) / "traceability-matrix.json", plan)
    except DevkitRuntimeError as exc:
        problems, plan = [str(exc)], {"cases": []}
    summary = "plan QA completo: todos los AC con caso" if not problems else f"plan QA incompleto: {problems}"
    _emit("qa_plan", not problems, "devtools-qa-plan", qa.digest(plan), started, summary, "qa/test-plan.json", evidence)
    if problems:
        raise SystemExit(1)


@qa_group.command("cases")
@click.argument("run_id")
@click.option("--acceptance", "acceptance_file", type=click.Path(dir_okay=False, path_type=Path), required=True)
@_framework_option
@_project_option
@_evidence_option
def cases_cmd(run_id: str, acceptance_file: Path, frameworks: tuple[str, ...], project_dir: Path,
              evidence: bool) -> None:
    """Valida la matriz de trazabilidad (capas, frameworks aprobados, AC cubiertos); gate qa_cases."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    matrix = qa.read_json(_run_dir(root, run_id) / "qa" / "traceability-matrix.json", "matriz de trazabilidad")
    acs = [str(a["id"]) for a in _acceptance(acceptance_file)]
    problems = qa.validate_matrix(matrix, acs, _approved(root, frameworks))
    summary = f"{len(matrix.get('cases', []))} casos trazados" if not problems else "; ".join(problems)
    _emit("qa_cases", not problems, "devtools-qa-cases", qa.digest(matrix), started, summary, None, evidence)
    if problems:
        raise SystemExit(1)


@qa_group.command("pending")
@click.argument("run_id")
@click.option("--build-sha", required=True)
@_project_option
def pending_cmd(run_id: str, build_sha: str, project_dir: Path) -> None:
    """Casos aún por ejecutar con ese SHA (los hechos no se repiten)."""
    run_dir = _run_dir(project_dir.resolve(), run_id)
    matrix = qa.read_json(run_dir / "qa" / "traceability-matrix.json", "matriz")
    report_path = run_dir / "qa" / "execution-report.json"
    previous = qa.read_json(report_path, "informe") if report_path.is_file() else None
    click.echo(json.dumps(qa.pending_cases(matrix, previous, build_sha)))


@qa_group.command("execute")
@click.argument("run_id")
@click.option("--report", "report_file", type=click.Path(dir_okay=False, path_type=Path), required=True,
              help="Resultados crudos (build_sha, os, device, seed, cases[]).")
@_project_option
@_evidence_option
def execute_cmd(run_id: str, report_file: Path, project_dir: Path, evidence: bool) -> None:
    """Clasifica los fallos (triage), valida el informe frente a la matriz y lo guarda; gate qa_execution."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    run_dir = _run_dir(root, run_id)
    matrix = qa.read_json(run_dir / "qa" / "traceability-matrix.json", "matriz")
    report = qa.read_json(report_file, "informe")
    if isinstance(report, dict) and isinstance(report.get("cases"), list):
        report = qa.triage_report(report)
    problems = qa.validate_report(report, matrix)
    blocking = [] if problems else qa.blocking_failures(report)
    if not problems:
        qa.write_json(run_dir / "qa" / "execution-report.json", report)
        for case in report["cases"]:
            if case.get("status") == "failed":
                (qa.qa_dir(run_dir) / "defects").mkdir(exist_ok=True)
                (run_dir / "qa" / "defects" / f"{case['case_id']}.md").write_text(
                    qa.defect_markdown(case, report, run_id), encoding="utf-8")
    passed = not problems and not blocking
    summary = ("ejecución registrada sin bloqueos" if passed else
               f"informe inválido: {problems}" if problems else f"fallos bloqueantes: {blocking}")
    _emit("qa_execution", passed, "devtools-qa-execute", qa.digest(report), started, summary,
          "qa/execution-report.json" if not problems else None, evidence)
    if not passed:
        raise SystemExit(1)


@qa_group.group("regression")
def regression() -> None:
    """Propuesta y promoción a la suite de regresión (aprobación humana)."""


@regression.command("propose")
@click.argument("run_id")
@_project_option
@_evidence_option
def regression_propose(run_id: str, project_dir: Path, evidence: bool) -> None:
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    run_dir = _run_dir(root, run_id)
    matrix = qa.read_json(run_dir / "qa" / "traceability-matrix.json", "matriz")
    report = qa.read_json(run_dir / "qa" / "execution-report.json", "informe")
    suite = root / SUITE_RELATIVE
    existing = qa.read_json(suite, "suite de regresión") if suite.is_file() else []
    proposal = qa.propose_regression(matrix, report, existing)
    qa.write_json(run_dir / "qa" / "regression-proposal.json", proposal)
    summary = f"{len(proposal['proposed'])} caso(s) propuestos, {len(proposal['duplicates'])} duplicados descartados"
    _emit("regression_proposal", True, "devtools-qa-regression", qa.digest(proposal), started, summary,
          "qa/regression-proposal.json", evidence)


@regression.command("params-hash")
@click.argument("run_id")
@click.option("--case", "cases", multiple=True, required=True)
def regression_hash(run_id: str, cases: tuple[str, ...]) -> None:
    """Hash de parámetros para solicitar la aprobación `promote_regression`."""
    click.echo(qa.digest(sorted(cases)))


@regression.command("promote")
@click.argument("run_id")
@click.option("--case", "cases", multiple=True, required=True)
@_project_option
def regression_promote(run_id: str, cases: tuple[str, ...], project_dir: Path) -> None:
    """Añade casos a la suite solo con una aprobación humana vigente ligada a esos casos."""
    root = project_dir.resolve()
    try:
        state = FileStateStore(runs_root(root)).load(run_id)
        granted = gates.find_approval(state, PROMOTE_ACTION, qa.digest(sorted(cases)), datetime.now(timezone.utc))
        proposal = qa.read_json(_run_dir(root, run_id) / "qa" / "regression-proposal.json", "propuesta")
        added = qa.promote(root / SUITE_RELATIVE, proposal, list(cases), granted is not None)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"promovidos: {added}")


@qa_group.group("journey")
def journey_group() -> None:
    """Journeys (T3) y replay (T2)."""


@journey_group.command("parse")
@click.argument("file", type=click.Path(dir_okay=False, path_type=Path))
def journey_parse(file: Path) -> None:
    try:
        click.echo(json.dumps(journeys.parse_journey(file.read_text(encoding="utf-8")), indent=2, ensure_ascii=False))
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc


@journey_group.command("report")
@click.argument("file", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--results", type=click.Path(dir_okay=False, path_type=Path), required=True,
              help="JSON {action_id: {result, commands, artifacts}}.")
@click.option("--build-sha", required=True)
@click.option("--os", "os_name", required=True)
@click.option("--device", required=True)
@click.option("--seed", required=True)
def journey_report(file: Path, results: Path, build_sha: str, os_name: str, device: str, seed: str) -> None:
    """Convierte el resultado de un journey en un `execution-report.json`."""
    try:
        parsed = journeys.parse_journey(file.read_text(encoding="utf-8"))
        report = journeys.journey_to_report(parsed, qa.read_json(results, "resultados"),
                                            {"build_sha": build_sha, "os": os_name, "device": device, "seed": seed})
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(report, indent=2, ensure_ascii=False))


@journey_group.command("replay")
@click.argument("recorded", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--layout", "layout_file", type=click.Path(dir_okay=False, path_type=Path), default=None,
              help="JSON {selector: [x, y]} del `android layout`.")
def journey_replay(recorded: Path, layout_file: Path | None) -> None:
    layout: dict[str, Any] | None = qa.read_json(layout_file, "layout") if layout_file else None
    try:
        steps = journeys.build_replay(qa.read_json(recorded, "grabación"),
                                      {k: tuple(v) for k, v in layout.items()} if layout else None)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(steps, indent=2, ensure_ascii=False))


@qa_group.group("device")
def device_group() -> None:
    """Dispositivo efímero por run (Android: CLI android + adb; iOS: simctl)."""


@device_group.command("provision")
@click.argument("run_id")
@click.option("--platform", type=click.Choice(["android", "ios"]), required=True)
@click.option("--profile", required=True)
@_project_option
def device_provision(run_id: str, platform: str, profile: str, project_dir: Path) -> None:
    root = project_dir.resolve()
    try:
        device = runner_for(platform, None, qa.qa_dir(_run_dir(root, run_id))).provision(profile)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(device)


@device_group.command("teardown")
@click.argument("run_id")
@_project_option
def device_teardown(run_id: str, project_dir: Path) -> None:
    from devtools.runtime.devicerunner import cleanup_pending
    result = cleanup_pending(_run_dir(project_dir.resolve(), run_id))
    click.echo(json.dumps(result) if result else "sin dispositivo pendiente")
