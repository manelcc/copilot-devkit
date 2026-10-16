from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click
import yaml

from devtools.commands.dev_cmd import _emit, _run_dir, _workdir
from devtools.commands.init_cmd import _evidence_option, _project_option
from devtools.commands.run_cmd import _fail, runs_root
from devtools.runtime import cardexec, catalog, gates, journey as journeys, qa, testcards
from devtools.runtime.devicerunner import runner_for
from devtools.runtime.errors import DevkitRuntimeError
from devtools.runtime.store import FileStateStore
from devtools.runtime.workspace import diff_hash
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


def _cards(path: Path, project_dir: Path, acceptance_ids: set[str] | None = None) -> list[dict[str, Any]]:
    """Fichas del plan de INIT validadas y con los flujos del catálogo expandidos; falla si no hay o son inválidas."""
    plan = qa.read_json(path, "plan con fichas")
    cards = plan.get("test_cards") if isinstance(plan, dict) else None
    ids = acceptance_ids if acceptance_ids is not None else {
        ref for c in cards or [] if isinstance(c, dict) for ref in c.get("ac_refs", []) if isinstance(ref, str)}
    try:
        flows = catalog.load_flows(project_dir)
    except catalog.CatalogError as exc:
        raise click.ClickException(str(exc)) from exc
    problems = testcards.validate_cards(cards, ids, flows)
    if problems or not cards:
        raise click.ClickException("fichas inválidas o ausentes:\n" + "\n".join(f"- {p}" for p in problems or ["sin test_cards"]))
    return testcards.expand_cards(cards, flows)


def _regression_cards(project_dir: Path, taken: set[str]) -> list[dict[str, Any]]:
    """Fichas de regresión del catálogo con flujos expandidos; las que repiten un id del plan se omiten."""
    try:
        flows, cards = catalog.load_flows(project_dir), catalog.load_cards(project_dir)
    except catalog.CatalogError as exc:
        raise click.ClickException(str(exc)) from exc
    chosen = [c for cid, c in cards.items() if cid not in taken]
    for card in chosen:
        problems = testcards.validate_cards([card], set(card["ac_refs"]), flows)
        if problems:
            raise click.ClickException(f"ficha de catálogo {card['id']} inválida:\n" + "\n".join(f"- {p}" for p in problems))
    return testcards.expand_cards(chosen, flows)


_framework_option = click.option("--framework", "frameworks", multiple=True, help="capa=framework aprobado.")


@click.group(name="qa")
def qa_group() -> None:
    """Área QA (Ola 5): plan de riesgo, trazabilidad, ejecución, triage y regresión."""


@qa_group.command("plan")
@click.argument("run_id")
@click.option("--acceptance", "acceptance_file", type=click.Path(dir_okay=False, path_type=Path), required=True)
@click.option("--build-sha", required=True)
@click.option("--ui", is_flag=True, help="El cambio toca UI.")
@click.option("--cards", "cards_file", type=click.Path(dir_okay=False, path_type=Path), default=None,
              help="Plan de INIT (JSON) con `test_cards`: sus fichas pasan a ser los casos de QA.")
@_framework_option
@_project_option
@_evidence_option
def plan_cmd(run_id: str, acceptance_file: Path, build_sha: str, ui: bool, cards_file: Path | None,
             frameworks: tuple[str, ...], project_dir: Path, evidence: bool) -> None:
    """Genera `qa/test-plan.json` y `qa/traceability-matrix.json`; gate qa_plan."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    run_dir = _run_dir(root, run_id)
    try:
        acs = _acceptance(acceptance_file)
        units = UnitStore(run_dir).load() if UnitStore(run_dir).exists() else []
        approved = _approved(root, frameworks)
        cards = _cards(cards_file, root, {str(a["id"]) for a in acs}) if cards_file else None
        plan = qa.build_plan(acs, units, approved, ui, build_sha, cards)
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


@qa_group.command("tree-hash")
@click.argument("run_id")
@click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None)
@_project_option
def tree_hash_cmd(run_id: str, cwd: Path | None, project_dir: Path) -> None:
    """Hash del código bajo prueba (diff frente a HEAD): úsalo como `--build-sha` para ligar la QA a este código."""
    click.echo(diff_hash(_workdir(project_dir.resolve(), run_id, cwd), "HEAD"))


@qa_group.command("run-cards")
@click.argument("run_id")
@click.option("--cards", "cards_file", type=click.Path(dir_okay=False, path_type=Path), required=True,
              help="Plan de INIT (JSON) con `test_cards`.")
@click.option("--device", required=True, help="Id del dispositivo adb (emulador o físico).")
@click.option("--app-id", required=True, help="applicationId bajo prueba.")
@click.option("--build-sha", required=True, help="Hash del árbol probado (el de `git write-tree` o HEAD^{tree}).")
@click.option("--os", "os_name", required=True)
@click.option("--seed", default="0", show_default=True)
@click.option("--only", "only", multiple=True, help="Ejecuta solo estas fichas (repetible).")
@click.option("--assisted", is_flag=True, help="Ejecuta también las fichas con acción de usuario (debe estar presente).")
@click.option("--merge", "merge_file", type=click.Path(dir_okay=False, path_type=Path), default=None,
              help="Informe crudo con los casos ejecutados fuera (unit/integración): se añaden.")
@click.option("--trace-seconds", default=cardexec.DEFAULT_TRACE_S, show_default=True, type=click.IntRange(1, 60))
@click.option("--regression", is_flag=True, help="Añade las fichas de regresión del catálogo del proyecto.")
@_project_option
def run_cards_cmd(run_id: str, cards_file: Path, device: str, app_id: str, build_sha: str, os_name: str, seed: str,
                  only: tuple[str, ...], assisted: bool, merge_file: Path | None, trace_seconds: int,
                  regression: bool, project_dir: Path) -> None:
    """Ejecuta las fichas en el dispositivo, captura evidencias y escribe `qa/raw-report.json` y `qa/report.md`."""
    run_dir = _run_dir(project_dir.resolve(), run_id)
    cards = _cards(cards_file, project_dir.resolve())
    if regression:
        cards += _regression_cards(project_dir.resolve(), {c["id"] for c in cards})
    runnable, skipped = cardexec.select_cards(cards, only, assisted)
    qdir = qa.qa_dir(run_dir)

    def notify(instruction: str, timeout: int) -> None:
        click.echo(f"ACCIÓN DE USUARIO (máx. {timeout} s): {instruction}", err=True)

    try:
        executor = cardexec.CardExecutor(runner_for("android", None, qdir), device, app_id, qdir / "evidence",
                                         notify, trace_seconds=trace_seconds)
        cases = [executor.run(card) for card in runnable] + skipped
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if merge_file:
        known = {c["case_id"] for c in cases}
        cases += [c for c in qa.read_json(merge_file, "informe a fusionar").get("cases", [])
                  if c.get("case_id") not in known]
    report = qa.triage_report(cardexec.build_report(
        {"build_sha": build_sha, "os": os_name, "device": device, "seed": seed}, cases))
    qa.write_json(qdir / "raw-report.json", report)
    (qdir / "report.md").write_text(cardexec.render_markdown(report, run_id), encoding="utf-8")
    blocking = qa.blocking_failures(report)
    click.echo(json.dumps({"cases": len(cases), "blocking": blocking, "report": "qa/report.md",
                           "raw_report": "qa/raw-report.json"}))
    if blocking:
        raise SystemExit(1)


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
        (run_dir / "qa" / "report.md").write_text(cardexec.render_markdown(report, run_id), encoding="utf-8")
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


@qa_group.group("catalog")
def catalog_group() -> None:
    """Catálogo de pruebas del proyecto (`.devkit/testcards/`): flujos reutilizables y fichas de regresión."""


@catalog_group.command("list")
@_project_option
def catalog_list(project_dir: Path) -> None:
    """Lista flujos (con sus params) y fichas de regresión del catálogo."""
    try:
        flows, cards = catalog.load_flows(project_dir.resolve()), catalog.load_cards(project_dir.resolve())
    except catalog.CatalogError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps({
        "flows": [{"id": i, "title": f.get("title"), "params": f.get("params", [])} for i, f in flows.items()],
        "cards": [{"id": i, "title": c.get("title"), "automation": c.get("automation"), "ac_refs": c.get("ac_refs")}
                  for i, c in cards.items()]}, indent=2, ensure_ascii=False))


@catalog_group.command("add-flow")
@click.argument("flow_file", type=click.Path(dir_okay=False, exists=True, path_type=Path))
@click.option("--overwrite", is_flag=True)
@_project_option
def catalog_add_flow(flow_file: Path, overwrite: bool, project_dir: Path) -> None:
    """Registra un flujo reutilizable (login, crear reserva…) desde un JSON."""
    try:
        target = catalog.add_flow(project_dir.resolve(), qa.read_json(flow_file, "flujo"), overwrite)
    except (catalog.CatalogError, DevkitRuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Flujo registrado en {target}")


@catalog_group.command("promote")
@click.option("--plan", "plan_file", type=click.Path(dir_okay=False, exists=True, path_type=Path), required=True)
@click.option("--card", "card_id", required=True, help="Id de la ficha del plan a promover.")
@click.option("--as", "new_id", default=None, help="Id en el catálogo (por defecto, el mismo).")
@click.option("--overwrite", is_flag=True)
@_project_option
def catalog_promote(plan_file: Path, card_id: str, new_id: str | None, overwrite: bool, project_dir: Path) -> None:
    """Promueve una ficha del plan a regresión del proyecto. Pide antes el sí de la persona en el chat."""
    plan = qa.read_json(plan_file, "plan")
    card = next((c for c in plan.get("test_cards") or [] if isinstance(c, dict) and c.get("id") == card_id), None)
    if card is None:
        raise click.ClickException(f"el plan no tiene la ficha {card_id!r}")
    try:
        target = catalog.promote_card(project_dir.resolve(), card, new_id, overwrite)
    except catalog.CatalogError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Ficha promovida a regresión en {target}")
