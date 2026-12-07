from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import click
import yaml

from devtools.commands.dev_cmd import _emit, _run_dir, _run_service, _workdir
from devtools.commands.init_cmd import (
    _evidence_option,
    _flows,
    _plan_revision,
    _project_option,
)
from devtools.commands.run_cmd import _fail, runs_root
from devtools.runtime import (
    cardexec,
    catalog,
    gates,
    manualevidence,
    multirepo,
    qa,
    testcards,
)
from devtools.runtime import journey as journeys
from devtools.runtime.baseline import (
    _resolve_executable,
    parse_commands,
    scrubbed_environment,
)
from devtools.runtime.devicerunner import runner_for
from devtools.runtime.errors import DevkitRuntimeError, PolicyViolation
from devtools.runtime.models import RunState
from devtools.runtime.plan import plan_hash
from devtools.runtime.redact import redact
from devtools.runtime.store import FileStateStore
from devtools.runtime.units import UnitStore
from devtools.runtime.workspace import diff_hash

SUITE_RELATIVE = Path("qa") / "regression" / "index.json"
PROMOTE_ACTION = "promote_regression"


def _run_state(root: Path, run_id: str) -> tuple[FileStateStore, RunState | None]:
    store = FileStateStore(runs_root(root))
    state = store.load(run_id) if (store._dir(run_id) / "state.json").is_file() else None
    return store, state


def _combined_tree_hash(store: FileStateStore, state: RunState) -> str:
    try:
        return multirepo.combined_tree_hash(store, state)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc


def _approved(project_dir: Path, overrides: tuple[str, ...]) -> dict[str, str]:
    """Frameworks aprobados por capa: `qa.approved_frameworks` del project.yaml o `--framework capa=nombre`."""
    approved: dict[str, str] = {}
    path = project_dir / ".devkit" / "project.yaml"
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        qa_config = data.get("qa") or {} if isinstance(data, dict) else {}
        if not isinstance(qa_config, dict):
            raise click.ClickException("qa debe ser un objeto en .devkit/project.yaml")
        section = qa_config.get("approved_frameworks") or {}
        if not isinstance(section, dict):
            raise click.ClickException("qa.approved_frameworks debe ser un objeto capa → framework")
        approved.update({str(k): str(v) for k, v in section.items()})
    for item in overrides:
        layer, sep, name = item.partition("=")
        if not sep or layer not in qa.LAYERS:
            raise click.BadParameter(f"usa capa=framework con capa en {list(qa.LAYERS)}", param_hint="--framework")
        approved[layer] = name
    return approved


def _approved_runners(project_dir: Path) -> set[str]:
    """Nombres de productores QA permitidos por el proyecto."""
    defaults = {"devkit-qa-android-card-runner", "devkit-qa-http-card-runner",
                "devkit-qa-command-runner", "devkit-qa-aggregator"}
    path = project_dir / ".devkit" / "project.yaml"
    if not path.is_file():
        return defaults
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    qa_config = data.get("qa") or {} if isinstance(data, dict) else {}
    configured = qa_config.get("approved_runners", []) if isinstance(qa_config, dict) else []
    if not isinstance(configured, list) or not all(isinstance(name, str) and name.strip() for name in configured):
        raise click.ClickException("qa.approved_runners debe ser una lista de identificadores de runner")
    return defaults | set(configured)


def _write_evidence(qdir: Path, case: dict[str, Any], relative: str, content: str) -> None:
    root = qdir.resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        raise click.ClickException(f"ruta de evidencia fuera de QA: {relative}")
    target.parent.mkdir(parents=True, exist_ok=True)
    safe_content = redact(content)[0]
    target.write_text(safe_content, encoding="utf-8")
    case.setdefault("artifacts", []).append(relative)
    case.setdefault("artifact_hashes", {})[relative] = hashlib.sha256(safe_content.encode()).hexdigest()


def _docker_service_evidence(services: list[dict[str, str]], since: str, qdir: Path,
                             case: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Recoge estado, imagen y logs redactados de contenedores declarados; solo usa comandos Docker de lectura."""
    snapshots: list[dict[str, Any]] = []
    problems: list[str] = []
    docker = shutil.which("docker")
    if services and not docker:
        return [], ["docker no está disponible para recoger evidencia de servicios"]
    for service in services:
        name, container = service["name"], service["container"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", container):
            problems.append(f"identificador Docker inválido para el servicio {name}")
            continue
        inspect_code, inspect_output, inspect_error = _docker_read(
            [docker, "inspect", "--format={{json .State}}|{{.Config.Image}}", container], 20)
        logs_code, logs_output, logs_error = _docker_read(
            [docker, "logs", "--since", since, container], 30)
        state_image = redact((inspect_output or inspect_error).strip()[:20000])[0]
        logs_text = redact((logs_output + logs_error)[-100000:])[0]
        snapshots.append({"name": name, "container": container, "inspect_exit_code": inspect_code,
                          "logs_exit_code": logs_code, "state_image": state_image})
        _write_evidence(qdir, case, f"evidence/{case['case_id']}/docker-{name}-inspect.txt", state_image + "\n")
        _write_evidence(qdir, case, f"evidence/{case['case_id']}/docker-{name}-logs.txt", logs_text)
        if inspect_code != 0 or logs_code != 0:
            problems.append(f"no se pudo capturar estado/logs del contenedor {name}")
    return snapshots, problems


def _docker_read(argv: list[str], timeout: int) -> tuple[int, str, str]:
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                                stdin=subprocess.DEVNULL, check=False, errors="replace")
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return 124, stdout, stderr + "\nDocker evidence collection timed out"
    except OSError as exc:
        return 127, "", f"Docker evidence collection failed: {type(exc).__name__}"
    return result.returncode, result.stdout or "", result.stderr or ""


def _acceptance(path: Path) -> list[dict[str, str]]:
    data = qa.read_json(path, "criterios de aceptación")
    if not isinstance(data, list) or not all(isinstance(i, dict) and "id" in i for i in data):
        raise click.ClickException("los criterios deben ser una lista JSON de {id, text}")
    return data


def _cards_from_plan(plan: Any, flows: dict[str, Any],
                     acceptance_ids: set[str] | None = None) -> list[dict[str, Any]]:
    cards = plan.get("test_cards") if isinstance(plan, dict) else None
    ids = acceptance_ids if acceptance_ids is not None else {
        ref for c in cards or [] if isinstance(c, dict) for ref in c.get("ac_refs", []) if isinstance(ref, str)}
    problems = testcards.validate_cards(cards, ids, flows)
    if problems or not cards:
        raise click.ClickException("fichas inválidas o ausentes:\n" + "\n".join(f"- {p}" for p in problems or ["sin test_cards"]))
    expanded = testcards.expand_cards(cards, flows)
    problems = testcards.validate_cards(expanded, ids)
    if problems:
        raise click.ClickException("fichas expandidas inválidas:\n" + "\n".join(f"- {p}" for p in problems))
    return expanded


def _cards(path: Path, project_dir: Path, acceptance_ids: set[str] | None = None) -> list[dict[str, Any]]:
    """Fichas validadas con los flujos del catálogo expandidos."""
    return _cards_from_plan(qa.read_json(path, "plan con fichas"), _flows(project_dir), acceptance_ids)


def _check_cards_against_matrix(cards: list[dict[str, Any]], matrix: dict[str, Any]) -> None:
    planned = {case.get("id"): case for case in matrix.get("cases", []) if isinstance(case, dict)}
    for card in cards:
        case = planned.get(card["id"])
        if (not case or case.get("card") is not True or case.get("card_hash") != plan_hash(card)
                or case.get("step_hashes") != [plan_hash(step) for step in card["steps"]]):
            raise click.ClickException(f"{card['id']}: ficha o aserciones distintas del plan QA aprobado")


def _check_run_plan(store: FileStateStore, state: RunState | None, matrix: dict[str, Any],
                    *, require_approval: bool = True) -> None:
    try:
        problems = qa.run_plan_binding_problems(store, state, matrix, require_approval=require_approval)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if problems:
        raise click.ClickException("; ".join(problems))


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
        problems = qa.dev_unit_evidence_problems(run_dir)
        if problems:
            raise click.ClickException("\n".join(problems))
        store, state = _run_state(root, run_id)
        if state is not None and state.repositories is not None and build_sha != _combined_tree_hash(store, state):
            raise click.ClickException("build-sha no identifica los árboles actuales de todos los repositorios")
        acs = _acceptance(acceptance_file)
        units = UnitStore(run_dir).load() if UnitStore(run_dir).exists() else []
        approved = _approved(root, frameworks)
        multi_plan = multirepo.load_plan(store, state) if state is not None and state.repositories is not None else None
        policy = (getattr(state, "qa_policy", None) or {}) if state is not None else {}
        if not cards_file and ((multi_plan or {}).get("test_cards") or policy.get("cards")):
            raise click.ClickException("el plan aprobado contiene fichas; usa --cards con la revisión de INIT")
        cards, revision, revision_hash = None, None, None
        if cards_file:
            if state is None:
                raise click.ClickException("no se puede acreditar el plan aprobado sin estado del run")
            source = qa.read_json(cards_file, "plan con fichas")
            if not isinstance(source, dict):
                raise click.ClickException("el plan con fichas debe ser un objeto JSON")
            flows = _flows(root)
            cards = _cards_from_plan(source, flows, {str(a["id"]) for a in acs})
            revision = _plan_revision(source, flows)
            revision_hash = plan_hash(revision)
            if multi_plan is not None and revision_hash != state.multirepo_plan_hash:
                raise click.ClickException("las fichas o sus flujos no corresponden al plan multirrepositorio aprobado")
            if policy.get("plan_hash") and policy["plan_hash"] != revision_hash:
                raise click.ClickException("las fichas o sus flujos no corresponden a la revisión aprobada de INIT")
            if not any(item.get("action") == "plan_approval" and item.get("status") == "consumed"
                       and item.get("params_hash") == revision_hash for item in state.approvals):
                raise click.ClickException("el plan con fichas no tiene una aprobación consumida de INIT")
        plan = qa.build_plan(acs, units, approved, ui, build_sha, cards, init_plan_hash=revision_hash)
        problems = qa.validate_matrix(plan, [str(a["id"]) for a in acs], approved)
        if revision is not None:
            problems.extend(qa.plan_binding_problems(plan, revision, revision_hash))
            if state.repositories is None:
                qa.write_json(qa.qa_dir(run_dir) / "approved-plan.json", revision)
        qa.write_json(qa.qa_dir(run_dir) / "test-plan.json", plan)
        qa.write_json(qa.qa_dir(run_dir) / "traceability-matrix.json", plan)
    except click.ClickException:
        raise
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
    store, state = _run_state(root, run_id)
    if state is not None:
        _check_run_plan(store, state, matrix)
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
    store, state = _run_state(project_dir.resolve(), run_id)
    if state is not None and state.repositories is not None:
        if cwd is not None:
            raise click.ClickException("--cwd no aplica: QA debe identificar todos los repositorios")
        click.echo(_combined_tree_hash(store, state))
        return
    click.echo(diff_hash(_workdir(project_dir.resolve(), run_id, cwd), "HEAD"))


@qa_group.command("run-cards")
@click.argument("run_id")
@click.option("--cards", "cards_file", type=click.Path(dir_okay=False, path_type=Path), required=True,
              help="Plan de INIT (JSON) con `test_cards`.")
@click.option("--device", required=True, help="Id del dispositivo adb (emulador o físico).")
@click.option("--app-id", required=True, help="applicationId bajo prueba.")
@click.option("--build-sha", required=True, help="Hash del árbol probado (el de `git write-tree` o HEAD^{tree}).")
@click.option("--os", "os_name", required=True)
@click.option("--environment-id", required=True, help="Identificador del entorno objetivo (no incluir secretos).")
@click.option("--target-version", required=True, help="Versión de app/servicio/imagen bajo prueba.")
@click.option("--seed", default="0", show_default=True)
@click.option("--only", "only", multiple=True, help="Ejecuta solo estas fichas (repetible).")
@click.option("--assisted", is_flag=True, help="Ejecuta también las fichas con acción de usuario (debe estar presente).")
@click.option("--assisted-by", help="Identificador de la persona que estará presente (obligatorio con --assisted).")
@click.option("--merge", "merge_file", type=click.Path(dir_okay=False, path_type=Path), default=None,
              help="Informe nativo de otro runner QA aprobado, con procedencia y artefactos verificables.")
@click.option("--trace-seconds", default=cardexec.DEFAULT_TRACE_S, show_default=True, type=click.IntRange(1, 60))
@click.option("--regression", is_flag=True, help="Añade las fichas de regresión del catálogo del proyecto.")
@_project_option
def run_cards_cmd(run_id: str, cards_file: Path, device: str, app_id: str, build_sha: str, os_name: str,
                  environment_id: str, target_version: str, seed: str, only: tuple[str, ...], assisted: bool,
                  assisted_by: str | None, merge_file: Path | None, trace_seconds: int,
                  regression: bool, project_dir: Path) -> None:
    """Ejecuta las fichas en el dispositivo, captura evidencias y escribe `qa/raw-report.json` y `qa/report.md`."""
    root = project_dir.resolve()
    run_dir = _run_dir(root, run_id)
    store, state = _run_state(root, run_id)
    qdir = qa.qa_dir(run_dir)
    matrix = qa.read_json(qdir / "traceability-matrix.json", "matriz de trazabilidad")
    if build_sha != matrix.get("build_sha"):
        raise click.ClickException("build-sha distinto del árbol fijado en el plan de QA")
    if state is not None and state.repositories is not None and build_sha != _combined_tree_hash(store, state):
        raise click.ClickException("build-sha no identifica los árboles actuales de todos los repositorios")
    _check_run_plan(store, state, matrix)
    cards = _cards(cards_file, root)
    _check_cards_against_matrix(cards, matrix)
    if assisted and not assisted_by:
        raise click.ClickException("--assisted requiere --assisted-by con la persona presente")
    if assisted_by and not assisted:
        raise click.ClickException("--assisted-by solo se usa junto con --assisted")
    if regression:
        regression_cards = _regression_cards(root, {c["id"] for c in cards})
        _check_cards_against_matrix(regression_cards, matrix)
        cards += regression_cards
    runnable, skipped = cardexec.select_cards(cards, only, assisted)

    def notify(instruction: str, timeout: int) -> None:
        click.echo(f"ACCIÓN DE USUARIO (máx. {timeout} s): {instruction}", err=True)

    try:
        executor = cardexec.CardExecutor(runner_for("android", None, qdir), device, app_id, qdir / "evidence",
                                         notify, trace_seconds=trace_seconds, human_participant=assisted_by)
        cases = [executor.run(card) for card in runnable] + skipped
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    if merge_file:
        merged = qa.read_json(merge_file, "informe a fusionar")
        if not isinstance(merged, dict) or not isinstance(merged.get("cases"), list):
            raise click.ClickException("el informe a fusionar debe contener cases[]")
        if any(merged.get(key) != value for key, value in {
                "build_sha": build_sha, "environment_id": environment_id, "target_version": target_version}.items()):
            raise click.ClickException("el informe a fusionar pertenece a otro build o entorno")
        by_id = {case["case_id"]: case for case in cases}
        for imported in merged["cases"]:
            case_id = imported.get("case_id")
            current = by_id.get(case_id)
            replaceable = current is not None and current.get("status") in ("pending_human", "skipped")
            if current is None or (replaceable and imported.get("status") in ("passed", "failed")):
                by_id[case_id] = imported
        cases = list(by_id.values())
    current_matrix = qa.read_json(qdir / "traceability-matrix.json", "matriz de trazabilidad")
    if qa.digest(current_matrix) != qa.digest(matrix):
        raise click.ClickException("la matriz QA cambió durante la ejecución")
    current_state = store.load(run_id) if state is not None else None
    _check_run_plan(store, current_state, current_matrix)
    if current_state is not None and current_state.repositories is not None and build_sha != _combined_tree_hash(
        store, current_state,
    ):
        raise click.ClickException("el código cambió durante QA; repite la ejecución con el nuevo árbol")
    producer = "devkit-qa-aggregator" if merge_file else "devkit-qa-android-card-runner"
    report = qa.triage_report(cardexec.build_report(
        {"build_sha": build_sha, "os": os_name, "device": device, "seed": seed,
         "environment_id": environment_id, "target_version": target_version,
         "producer": producer, "runner_version": "0.1.0"}, cases))
    if matrix.get("init_plan_hash"):
        report.update(matrix_hash=qa.digest(matrix), init_plan_hash=matrix["init_plan_hash"])
    qa.write_json(qdir / "raw-report.json", report)
    qa.write_json(qdir / "environment.json", {
        "environment_id": environment_id, "target_version": target_version, "os": os_name,
        "device": device, "app_id": app_id, "build_sha": build_sha, "seed": seed,
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    (qdir / "report.md").write_text(cardexec.render_markdown(report, run_id), encoding="utf-8")
    blocking = qa.blocking_failures(report)
    click.echo(json.dumps({"cases": len(cases), "blocking": blocking, "report": "qa/report.md",
                           "raw_report": "qa/raw-report.json"}))
    if blocking:
        raise SystemExit(1)


@qa_group.command("run-http-cards")
@click.argument("run_id")
@click.option("--cards", "cards_file", type=click.Path(dir_okay=False, path_type=Path), required=True,
              help="Plan aprobado de INIT con fichas HTTP backend.")
@click.option("--base-url", required=True, help="Base URL del entorno QA; su host debe estar autorizado en project.yaml.")
@click.option("--build-sha", required=True)
@click.option("--environment-id", required=True)
@click.option("--target-version", required=True)
@click.option("--os", "os_name", default=platform.platform, show_default="current host")
@click.option("--seed", default="0", show_default=True)
@click.option("--merge", "merge_file", type=click.Path(dir_okay=False, path_type=Path), default=None,
              help="Informe de otro runner aprobado para completar una ejecución multirunner.")
@_project_option
def run_http_cards_cmd(run_id: str, cards_file: Path, base_url: str, build_sha: str, environment_id: str,
                       target_version: str, os_name: str, seed: str, merge_file: Path | None,
                       project_dir: Path) -> None:
    """Ejecuta fichas HTTP declarativas contra el entorno QA autorizado."""
    root = project_dir.resolve()
    run_dir = _run_dir(root, run_id)
    store, state = _run_state(root, run_id)
    if state is not None and state.repositories is not None and build_sha != _combined_tree_hash(store, state):
        raise click.ClickException("build-sha no identifica los árboles actuales de todos los repositorios")
    cards = _cards(cards_file, root)
    http_cards = [card for card in cards if all(step.get("kind") in ("http_request", "http_assert")
                                                for step in card["steps"])]
    if not http_cards or any(card.get("device") != "none" or card.get("automation") != "full"
                             for card in http_cards):
        raise click.ClickException("run-http-cards requiere fichas backend full con pasos HTTP y device: none")
    qdir = qa.qa_dir(run_dir)
    matrix = qa.read_json(qdir / "traceability-matrix.json", "matriz de trazabilidad")
    if build_sha != matrix.get("build_sha"):
        raise click.ClickException("build-sha distinto del árbol fijado en el plan de QA")
    _check_run_plan(store, state, matrix)
    _check_cards_against_matrix(cards, matrix)
    planned_ids = {case["id"] for case in matrix.get("cases", [])}
    if not {card["id"] for card in http_cards} <= planned_ids:
        raise click.ClickException("hay fichas HTTP que no pertenecen al plan de QA")
    config_path = root / ".devkit" / "project.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
    if config is not None and not isinstance(config, dict):
        raise click.ClickException(".devkit/project.yaml debe contener un objeto YAML")
    qa_config = (config or {}).get("qa") or {}
    http_config = qa_config.get("http") if isinstance(qa_config, dict) else None
    allowed_hosts = http_config.get("allowed_hosts") if isinstance(http_config, dict) else None
    if not isinstance(allowed_hosts, list) or not all(isinstance(host, str) and host.strip() for host in allowed_hosts):
        raise click.ClickException("configura qa.http.allowed_hosts como lista explícita de host[:puerto] en project.yaml")
    allowed_hosts = {host.strip().lower() for host in allowed_hosts}
    try:
        executor = cardexec.HttpCardExecutor(base_url, allowed_hosts, qdir / "evidence")
        cases = [executor.run(card) for card in http_cards]
    except PolicyViolation as exc:
        raise click.ClickException(str(exc)) from exc
    if merge_file:
        merged = qa.read_json(merge_file, "informe a fusionar")
        if not isinstance(merged, dict) or not isinstance(merged.get("cases"), list):
            raise click.ClickException("el informe a fusionar debe contener cases[]")
        if any(merged.get(key) != value for key, value in {
                "build_sha": build_sha, "environment_id": environment_id, "target_version": target_version}.items()):
            raise click.ClickException("el informe a fusionar pertenece a otro build o entorno")
        by_id = {case["case_id"]: case for case in cases}
        for imported in merged["cases"]:
            case_id = imported.get("case_id")
            current = by_id.get(case_id)
            replaceable = current is not None and current.get("status") in ("pending_human", "skipped")
            if case_id in planned_ids and (current is None or
                                           (replaceable and imported.get("status") in ("passed", "failed"))):
                by_id[case_id] = imported
        cases = list(by_id.values())
    current_matrix = qa.read_json(qdir / "traceability-matrix.json", "matriz de trazabilidad")
    if qa.digest(current_matrix) != qa.digest(matrix):
        raise click.ClickException("la matriz QA cambió durante la ejecución")
    current_state = store.load(run_id) if state is not None else None
    _check_run_plan(store, current_state, current_matrix)
    if current_state is not None and current_state.repositories is not None and build_sha != _combined_tree_hash(
        store, current_state,
    ):
        raise click.ClickException("el código cambió durante QA; repite la ejecución con el nuevo árbol")
    report = qa.triage_report(cardexec.build_report(
        {"build_sha": build_sha, "os": os_name, "device": "none", "seed": seed,
         "environment_id": environment_id, "target_version": target_version,
         "producer": "devkit-qa-http-card-runner", "runner_version": "0.1.0"}, cases))
    if matrix.get("init_plan_hash"):
        report.update(matrix_hash=qa.digest(matrix), init_plan_hash=matrix["init_plan_hash"])
    qa.write_json(qdir / "raw-report.json", report)
    qa.write_json(qdir / "environment.json", {
        "environment_id": environment_id, "target_version": target_version,
        "target": base_url, "os": os_name, "device": "none", "build_sha": build_sha, "seed": seed,
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    (qdir / "report.md").write_text(cardexec.render_markdown(report, run_id), encoding="utf-8")
    missing = planned_ids - {case["case_id"] for case in cases}
    blocking = sorted(set(qa.blocking_failures(report)) | missing)
    click.echo(json.dumps({"cases": len(cases), "blocking": blocking, "report": "qa/report.md",
                           "raw_report": "qa/raw-report.json"}))
    if blocking:
        raise SystemExit(1)


@qa_group.command("run-configured")
@click.argument("run_id")
@click.option("--build-sha", required=True)
@click.option("--environment-id", required=True)
@click.option("--target-version", required=True)
@click.option("--os", "os_name", default=platform.platform, show_default="current host")
@click.option("--device", "device_name", default="none", show_default=True,
              help="Target de una campana solo manual; no ejecuta pruebas ni conecta un dispositivo.")
@click.option("--manual-only", is_flag=True,
              help="Prepara una campaña totalmente manual sin usar qa.commands ni qa.services del proyecto.")
@click.option("--seed", default="0", show_default=True)
@_project_option
def run_configured_cmd(run_id: str, build_sha: str, environment_id: str, target_version: str, os_name: str,
                       device_name: str, manual_only: bool, seed: str, project_dir: Path) -> None:
    """Prepara una campaña manual; rechaza comandos sin oráculo acreditado."""
    root = project_dir.resolve()
    run_dir = _run_dir(root, run_id)
    store, state = _run_state(root, run_id)
    if state is not None and state.repositories is not None and build_sha != _combined_tree_hash(store, state):
        raise click.ClickException("build-sha no identifica los árboles actuales de todos los repositorios")
    qdir = qa.qa_dir(run_dir)
    matrix = qa.read_json(qdir / "traceability-matrix.json", "matriz de trazabilidad")
    if build_sha != matrix.get("build_sha"):
        raise click.ClickException("build-sha distinto del árbol fijado en el plan de QA")
    planned_cases = matrix.get("cases", [])
    if manual_only and any(case.get("automation") != "manual" for case in planned_cases):
        raise click.ClickException("--manual-only requiere que todos los casos planificados sean automation=manual")
    if device_name != "none" and (not device_name.strip() or any(
            case.get("automation") != "manual" for case in planned_cases)):
        raise click.ClickException("--device en run-configured solo identifica targets de campanas totalmente manuales")
    config_path = root / ".devkit" / "project.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
    if config is not None and not isinstance(config, dict):
        raise click.ClickException(".devkit/project.yaml debe contener un objeto YAML")
    qa_config = (config or {}).get("qa") or {}
    if not isinstance(qa_config, dict):
        raise click.ClickException("qa debe ser un objeto en .devkit/project.yaml")
    raw_commands = [] if manual_only else qa_config.get("commands", [])
    if not isinstance(raw_commands, list):
        raise click.ClickException("qa.commands debe ser una lista de comandos shell-free")
    command_specs: dict[str, Any] = {}
    safe_commands: list[dict[str, Any]] = []
    for index, item in enumerate(raw_commands):
        if not isinstance(item, dict) or not isinstance(item.get("case_id"), str):
            raise click.ClickException(f"qa.commands[{index}]: case_id obligatorio")
        case_id = item["case_id"]
        if case_id in command_specs:
            raise click.ClickException(f"qa.commands: comando duplicado para {case_id}")
        reports = item.get("reports", [])
        if not isinstance(reports, list) or not all(isinstance(path, str) for path in reports):
            raise click.ClickException(f"qa.commands[{index}].reports: lista de rutas relativas")
        for report in reports:
            if Path(report).is_absolute() or ".." in Path(report).parts:
                raise click.ClickException(f"qa.commands[{index}].reports: ruta relativa sin '..'")
        command_specs[case_id] = item
        safe_commands.append({key: value for key, value in item.items() if key in ("id", "argv", "timeout")})
    try:
        commands = parse_commands(safe_commands, "qa.commands")
    except DevkitRuntimeError as exc:
        raise click.ClickException(str(exc)) from exc
    command_by_case = dict(zip(command_specs, commands))
    cases_by_id = {case["id"]: case for case in matrix.get("cases", [])}
    unknown = sorted(set(command_by_case) - set(cases_by_id))
    if unknown:
        raise click.ClickException(f"qa.commands referencia casos no planificados: {unknown}")
    repo_workdirs: dict[str, Path] = {}
    if state is not None and state.repositories is not None:
        for case_id, spec in command_specs.items():
            repo_id = spec.get("repo_id")
            if not isinstance(repo_id, str):
                raise click.ClickException(f"{case_id}: qa.commands requiere repo_id en un run multirrepositorio")
            try:
                repo_workdirs[case_id] = Path(multirepo.repository(state, repo_id)["checkout"])
            except DevkitRuntimeError as exc:
                raise _fail(exc) from exc
    if command_specs:
        raise click.ClickException(
            "qa.commands no acredita un vínculo entre el comando y un oráculo aprobado; "
            "usa fichas ejecutables o una atestación manual válida")

    env = scrubbed_environment(dict(os.environ))
    services = [] if manual_only else qa_config.get("services", [])
    if not isinstance(services, list) or any(
            not isinstance(service, dict) or not isinstance(service.get("name"), str)
            or not isinstance(service.get("container"), str) for service in services):
        raise click.ClickException("qa.services debe ser una lista de {name, container}")
    started_report = datetime.now(timezone.utc)
    results: list[dict[str, Any]] = []
    for planned in planned_cases:
        case_id, mode = planned["id"], planned.get("automation")
        command = command_by_case.get(case_id)
        if command is None:
            status = "pending_human" if mode in ("assisted", "manual") else "skipped"
            pending = {"case_id": case_id, "ac_refs": planned["ac_refs"], "status": status,
                       "execution_mode": {"full": "automated", "assisted": "assisted",
                                          "manual": "manual"}.get(mode, "automated"),
                       "reason": "no hay comando configurado para este caso",
                       "steps": [], "artifacts": [], "artifact_hashes": {}}
            if planned.get("card") is True:
                pending["card_hash"] = planned.get("card_hash")
            results.append(pending)
            continue
        if mode != "full":
            raise click.ClickException(
                f"{case_id}: qa.commands solo ejecuta casos automation=full; assisted/manual requieren a una persona")
        started = datetime.now(timezone.utc)
        workdir = repo_workdirs[case_id] if state is not None and state.repositories is not None else root
        repo_id = command_specs[case_id].get("repo_id")
        executable = _resolve_executable(command.argv[0], workdir, env)
        if executable is None:
            done_outcome, exit_code, output = "not_runnable", None, f"ejecutable no encontrado: {command.argv[0]}"
        else:
            try:
                done = subprocess.run([executable, *command.argv[1:]], cwd=workdir, env=env, capture_output=True,
                                      text=True, timeout=command.timeout, stdin=subprocess.DEVNULL, errors="replace",
                                      check=False)
                done_outcome, exit_code = ("passed" if done.returncode == 0 else "failed"), done.returncode
                output = (done.stdout or "") + (done.stderr or "")
            except subprocess.TimeoutExpired as exc:
                partial = exc.stdout or ""
                if isinstance(partial, bytes):
                    partial = partial.decode(errors="replace")
                done_outcome, exit_code, output = "timeout", None, str(partial)
            except OSError as exc:
                done_outcome, exit_code, output = "not_runnable", None, f"no se pudo lanzar: {type(exc).__name__}"
        case: dict[str, Any] = {
            "case_id": case_id, "ac_refs": planned["ac_refs"],
            "status": "passed" if done_outcome == "passed" else "failed",
            "execution_mode": "automated",
            "runner": {"name": "devkit-qa-command-runner", "version": "0.1.0"},
            "started_at": started.isoformat(timespec="seconds"),
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "commands": [list(command.argv)], "steps": [{"index": 0,
                "status": "passed" if done_outcome == "passed" else "failed",
                "exit_code": exit_code, "duration_s": round((datetime.now(timezone.utc) - started).total_seconds(), 2)}],
            "artifacts": [], "artifact_hashes": {}}
        if state is not None and state.repositories is not None:
            case["repo_id"] = repo_id
        _write_evidence(qdir, case, f"evidence/{case_id}/command.log", output[-100000:])
        for report in command_specs[case_id].get("reports", []):
            source = (workdir / report).resolve()
            try:
                source.relative_to(workdir)
            except ValueError:
                raise click.ClickException(f"qa.commands report fuera del proyecto: {report}")
            if not source.is_file():
                case["status"] = "failed"
                case["steps"][0]["status"] = "failed"
                case["error"] = f"no se generó el informe declarado: {report}"
                continue
            content = source.read_text(encoding="utf-8", errors="replace")
            _write_evidence(qdir, case, f"evidence/{case_id}/{source.name}", content)
        snapshots, docker_problems = _docker_service_evidence(
            services, started.isoformat(timespec="seconds"), qdir, case)
        case["services"] = snapshots
        if docker_problems:
            case.update({"status": "failed", "classification": "environment", "error": "; ".join(docker_problems)})
            case["steps"][0]["status"] = "failed"
        elif case["status"] == "failed":
            case.update({"classification": "environment" if done_outcome in ("not_runnable", "timeout")
                         else "product_defect", "error": output[-1500:] or done_outcome})
        results.append(case)
    if state is not None and state.repositories is not None and build_sha != _combined_tree_hash(
        store, store.load(run_id),
    ):
        raise click.ClickException("el código cambió durante QA; repite la ejecución con el nuevo árbol")
    report = {
        "build_sha": build_sha, "os": os_name, "device": device_name, "seed": seed,
        "environment_id": environment_id, "target_version": target_version,
        "producer": "devkit-qa-command-runner", "runner_version": "0.1.0", "cases": results}
    if matrix.get("init_plan_hash"):
        report.update(matrix_hash=qa.digest(matrix), init_plan_hash=matrix["init_plan_hash"])
    qa.write_json(qdir / "raw-report.json", qa.triage_report(report))
    qa.write_json(qdir / "environment.json", {
        "environment_id": environment_id, "target_version": target_version,
        "target": None if manual_only else qa_config.get("target"),
        "os": os_name, "device": device_name, "build_sha": build_sha, "seed": seed,
        "services": [{"name": s["name"], "container": s["container"]} for s in services],
        "captured_at": started_report.isoformat(timespec="seconds")})
    (qdir / "report.md").write_text(cardexec.render_markdown(report, run_id), encoding="utf-8")
    blocking = qa.blocking_failures(report)
    click.echo(json.dumps({"cases": len(results), "blocking": blocking, "report": "qa/report.md",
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
    qdir = run_dir / "qa"
    matrix = qa.read_json(qdir / "traceability-matrix.json", "matriz")
    if report_file.resolve() != (qdir / "raw-report.json").resolve():
        raise click.ClickException("el informe debe ser el artefacto producido por un runner en qa/raw-report.json")
    report = qa.read_json(report_file, "informe")
    if isinstance(report, dict) and isinstance(report.get("cases"), list):
        report = qa.triage_report(report)
    problems = qa.validate_report(report, matrix, qdir, _approved_runners(root))
    environment_path = qdir / "environment.json"
    if not environment_path.is_file():
        problems.append("falta qa/environment.json con el target bajo prueba")
    else:
        environment = qa.read_json(environment_path, "entorno QA")
        for key in ("environment_id", "target_version", "build_sha"):
            if environment.get(key) != report.get(key):
                problems.append(f"environment.{key}: no coincide con el informe de ejecución")
    if report.get("build_sha") != matrix.get("build_sha"):
        problems.append("build_sha: no coincide con el árbol fijado en el plan QA")
    service = _run_service(root)
    state = service.get(run_id)
    try:
        problems.extend(qa.run_plan_binding_problems(service.store, state, matrix))
    except DevkitRuntimeError as exc:
        problems.append(f"no se puede verificar el plan QA aprobado: {exc}")
    if state.current_state == "QA.EXECUTE" and (
        state.repositories is not None or matrix.get("init_plan_hash")
        or any(case.get("card") is True for case in matrix.get("cases", []) if isinstance(case, dict))
    ):
        for gate in ("qa_plan", "qa_cases"):
            if (state.gates.get(gate) or {}).get("inputs_hash") != qa.digest(matrix):
                problems.append(f"{gate}: la matriz QA no coincide con la evidencia registrada")
    if state.repositories is not None and report.get("build_sha") != _combined_tree_hash(service.store, state):
        problems.append("build_sha: los repositorios cambiaron después de ejecutar QA")
    registered = {item.get("inputs_hash") for item in state.artifacts if item.get("kind") == "manual_attestation"}
    for case in report.get("cases", []):
        reference = (case.get("attestation") or {}).get("manual_record")
        if reference and reference not in registered:
            problems.append("atestacion QA sin registro del runtime")
    if not problems:
        verification = SimpleNamespace(status="passed", evidence=[SimpleNamespace(
            gate_id="qa_execution", inputs_hash=qa.digest(report), tool="devtools-qa-execute")])
        problems.extend(manualevidence.checkpoint_problems(service, state, verification, report, require_passed=False))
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
    if not problems:
        qa.write_json(qdir / "evidence-manifest.json", {
            "schema_version": 1,
            "build_sha": report["build_sha"],
            "environment_id": report["environment_id"],
            "target_version": report["target_version"],
            **({"init_plan_hash": report["init_plan_hash"], "matrix_hash": report["matrix_hash"]}
               if report.get("init_plan_hash") else {}),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "cases": [
                {
                    "case_id": case["case_id"],
                    "status": case["status"],
                    "execution_mode": case["execution_mode"],
                    **({"card_hash": case["card_hash"]} if case.get("card_hash") else {}),
                    "artifacts": [
                        {
                            "path": artifact,
                            "sha256": case["artifact_hashes"][artifact],
                            "size_bytes": (qdir / artifact).stat().st_size,
                        }
                        for artifact in case["artifacts"]
                    ],
                }
                for case in report["cases"]
            ],
        })
    _emit("qa_execution", passed, "devtools-qa-execute", qa.digest(report), started, summary,
          "qa/execution-report.json" if not problems else None, evidence)
    if not passed:
        raise SystemExit(1)


@qa_group.command("attest")
@click.argument("run_id")
@click.option("--case", "case_id", required=True)
@click.option("--actor", default=None, help="Nombre o identificador de quien ejecuta la prueba.")
@click.option("--expected", default=None, help="Resultado esperado según el caso.")
@click.option("--actual", default=None, help="Resultado observado por la persona.")
@click.option("--result", type=click.Choice(("passed", "failed")), default=None)
@click.option("--artifact", "artifacts", multiple=True, type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Captura o vídeo que documenta la ejecución; repetible.")
@click.option("--manual-report", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=None)
@click.option("--request-approval", is_flag=True)
@click.option("--approval-id", default=None)
@_project_option
def attest_cmd(run_id: str, case_id: str, actor: str | None, expected: str | None, actual: str | None,
               result: str | None, artifacts: tuple[Path, ...], project_dir: Path,
               manual_report: Path | None, request_approval: bool, approval_id: str | None) -> None:
    """Registra QA manual por aprobacion exacta o mediante el flujo interactivo existente."""
    root = project_dir.resolve()
    _, state = _run_state(root, run_id)
    if state is not None and state.repositories is not None:
        raise click.ClickException("la atestación QA manual multirrepositorio no está soportada; pausa y escala")
    qdir = _run_dir(root, run_id) / "qa"
    matrix = qa.read_json(qdir / "traceability-matrix.json", "matriz")
    if manual_report is not None:
        if request_approval == bool(approval_id) or any((actor, expected, actual, result, artifacts)):
            raise click.ClickException("usa --manual-report con --request-approval o --approval-id, sin resultados duplicados")
        try:
            service = _run_service(root)
            report = manualevidence.read_object(manual_report)
            workdir = _workdir(root, run_id, None)
            manualevidence.validate(report, manual_report.parent, service.get(run_id), workdir, matrix, "qa", case_id)
            manualevidence.validate_qa_context(report, qdir, matrix)
            if request_approval:
                approval = service.request_approval(run_id, manualevidence.ACTIONS["qa"], manualevidence.digest(report),
                    "Atestacion QA manual: " + json.dumps(report, ensure_ascii=False))
                click.echo(json.dumps({"approval": approval, "report": report}, ensure_ascii=False, indent=2))
                return
            record = service.attest_manual(run_id, manual_report, matrix, workdir, "qa", approval_id, case_id)
            click.echo(json.dumps({"case_id": case_id, "status": report["cases"][0]["result"], "record": record}))
            return
        except DevkitRuntimeError as exc:
            raise _fail(exc) from exc
    if request_approval or approval_id:
        raise click.ClickException("las opciones de aprobacion requieren --manual-report")
    if not all((actor, expected, actual, result, artifacts)):
        raise click.ClickException("el flujo terminal exige --actor, --expected, --actual, --result y --artifact")
    planned = next((case for case in matrix.get("cases", []) if case.get("id") == case_id), None)
    if not planned or planned.get("automation") != "manual":
        raise click.ClickException(f"{case_id}: solo se puede atestiguar manualmente una ficha automation=manual")
    report_path = qdir / "raw-report.json"
    report = qa.read_json(report_path, "informe crudo")
    case = next((item for item in report.get("cases", []) if item.get("case_id") == case_id), None)
    if case is None or case.get("status") != "pending_human":
        raise click.ClickException(f"{case_id}: no está pendiente de ejecución manual")
    if not click.confirm(
            f"¿Confirmas que {actor} ejecutó {case_id}? Esperado: {expected}. Observado: {actual}. Resultado: {result}",
            default=False):
        raise click.Abort()
    evidence_root = (qdir / "evidence").resolve()
    evidence_dir = (evidence_root / "manual" / case_id).resolve()
    if not evidence_dir.is_relative_to(evidence_root):
        raise click.ClickException("case id inválido para guardar evidencia manual")
    evidence_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    hashes: dict[str, str] = {}
    for index, source in enumerate(artifacts, start=1):
        if source.suffix.lower() not in {".png", ".jpg", ".jpeg", ".mp4"}:
            raise click.ClickException(f"{source.name}: solo se aceptan capturas PNG/JPG o vídeos MP4")
        destination = evidence_dir / f"{index:02d}{source.suffix.lower()}"
        shutil.copyfile(source, destination)
        relative = destination.relative_to(qdir).as_posix()
        copied.append(relative)
        hashes[relative] = hashlib.sha256(destination.read_bytes()).hexdigest()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    case.update({
        "status": result, "execution_mode": "manual", "started_at": now, "finished_at": now,
        "steps": [{"index": 0, "status": result, "expected": expected, "actual": actual}],
        "artifacts": copied, "artifact_hashes": hashes,
        "attestation": {"actor": actor, "timestamp": now, "expected": expected, "actual": actual}})
    if result == "failed":
        case.update({"classification": "product_defect", "error": actual})
    qa.write_json(report_path, report)
    (qdir / "report.md").write_text(cardexec.render_markdown(report, run_id), encoding="utf-8")
    click.echo(json.dumps({"case_id": case_id, "status": result, "artifacts": copied, "attested_by": actor}))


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
