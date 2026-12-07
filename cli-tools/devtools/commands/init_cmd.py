from __future__ import annotations

import hashlib
import json
import os
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click
import yaml

from devtools.commands.run_cmd import _fail, runs_root
from devtools.runtime import catalog
from devtools.runtime.backlog import load_stack_resolutions
from devtools.runtime.baseline import (
    baseline_hash,
    load_baseline_commands,
    run_baseline,
)
from devtools.runtime.context import build_context, context_hash
from devtools.runtime.errors import DevkitRuntimeError, PolicyViolation
from devtools.runtime.evidence import build_evidence
from devtools.runtime.git import GitPort
from devtools.runtime.inventory import build_inventory
from devtools.runtime.migrate import init_config, migrate, set_mode
from devtools.runtime.plan import (
    LEGACY_SCHEMA_VERSION,
    freeze_test_cards,
    plan_hash,
    render_review_documents,
    validate_plan,
)
from devtools.runtime.projectconfig import LIFECYCLE_MODES, config_path, load_settings
from devtools.runtime.redact import find_secrets, redact
from devtools.runtime.service import RunService
from devtools.runtime.skillsource import (
    DEFAULT_ALLOWED_ORIGINS,
    GitHubSkillSource,
    LocalFallbackSource,
    SkillSourceUnavailable,
    resolve_for_run,
)
from devtools.runtime.stackdetect import detect_stacks
from devtools.runtime.stacks import PROFILES
from devtools.runtime.store import FileStateStore
from devtools.runtime.testcards import qa_policy
from devtools.runtime.workitem import (
    GitLabIssuesAdapter,
    ManualWorkItemAdapter,
    WorkItemUnavailable,
    check_stale,
    load_gitlab_config,
    load_provider_environment,
    resolve_work_item_id,
)

_project_option = click.option("--project-dir", type=click.Path(file_okay=False, path_type=Path),
                               default=Path("."), show_default=True)
_evidence_option = click.option("--evidence", is_flag=True, help="Imprime la evidencia del gate en JSON.")
_output_option = click.option("--output", type=click.Path(dir_okay=False, path_type=Path), default=None,
                              help="Escribe el artefacto JSON en esta ruta (relativa al proyecto).")


def _write(project_dir: Path, output: Path | None, payload: Any) -> str | None:
    if output is None:
        return None
    target = output if output.is_absolute() else project_dir / output
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        return target.resolve().relative_to(project_dir).as_posix()
    except ValueError:
        return str(target.resolve())


def _evidence(gate_id: str, passed: bool, tool: str, inputs_hash: str, started: datetime, summary: str,
              artifact: str | None) -> None:
    click.echo(json.dumps(build_evidence(gate_id, passed, tool, inputs_hash, started, datetime.now(timezone.utc),
                                         summary, artifact), indent=2))


def _read_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise click.ClickException(f"no se pudo leer {what} ({path}): {exc}") from exc


def _resolutions(values: tuple[str, ...]) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        module, sep, profile = value.partition("=")
        if not sep or not module or not profile:
            raise click.BadParameter(f"'{value}': usa <módulo>=<perfil>", param_hint="--resolve")
        result[module] = profile
    return result


@click.group(name="workitem")
def workitem() -> None:
    """Resolución de la US desde GitLab Issues (solo lectura) o desde un fichero manual."""


@workitem.command("resolve")
@_project_option
@click.option("--id", "explicit", default=None, help="US-123, #123 o 123. Si falta se deduce de la rama.")
@click.option("--env", default="default", show_default=True, help="Entorno de `.devkit/environments/<env>.yaml`.")
@click.option("--previous", type=click.Path(dir_okay=False, path_type=Path), default=None,
              help="work-item.json anterior para detectar cambios (plan stale).")
@click.option("--manual-file", type=click.Path(dir_okay=False, path_type=Path), default=None,
              help="US aportada a mano (Markdown con front matter: id, title, source, validated_by). "
                   "Sustituye a GitLab; sirve para Taiga, Jira u otro tracker.")
@_evidence_option
@_output_option
def workitem_resolve(project_dir: Path, explicit: str | None, env: str, previous: Path | None,
                     manual_file: Path | None, evidence: bool, output: Path | None) -> None:
    """Gate `work_item_resolved`: US inequívoca y accesible, con criterios de aceptación parseados."""
    started = datetime.now(timezone.utc)
    root = project_dir.resolve()
    git = GitPort(root)
    try:
        provenance: dict[str, str] | None = None
        if manual_file is not None:
            manual = ManualWorkItemAdapter(manual_file if manual_file.is_absolute() else root / manual_file)
            item = manual.fetch(resolve_work_item_id(explicit, None)[0] if explicit else None)
            provenance = manual.provenance()
            source = f"manual:{provenance['source']}"
        else:
            iid, source = resolve_work_item_id(explicit, git.branch() if git.available() else None)
            config = load_gitlab_config(root, env)
            adapter = GitLabIssuesAdapter(config, load_provider_environment(root, config, dict(os.environ)))
            item = adapter.fetch(iid)
    except WorkItemUnavailable as exc:
        raise click.ClickException(f"BLOCKED: {exc}") from exc
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    stale = check_stale(_read_json(previous, "el work item anterior") if previous else None, item)
    data = item.to_json()
    data["description"] = redact(data["description"])[0]
    data["title"] = redact(data["title"])[0]
    data["resolved_from"] = source
    if provenance:
        data["manual"] = provenance
    data["stale"] = stale
    ambiguities = [] if item.acceptance_criteria else ["la US no tiene criterios de aceptación parseables"]
    data["ambiguities"] = ambiguities
    artifact = _write(root, output, data)
    passed = not ambiguities and not stale["stale"]
    summary = (f"US {item.id}: {len(item.acceptance_criteria)} criterios"
               + (f"; work item manual ({provenance['source']}), validado por {provenance['validated_by']}"
                  if provenance else "")
               + (f"; {'; '.join(ambiguities)}" if ambiguities else "")
               + (f"; cambió desde la versión aprobada: {'; '.join(stale['reasons'])}" if stale["stale"] else ""))
    if evidence:
        _evidence("work_item_resolved", passed,
                  "devtools workitem resolve --manual-file" if provenance else "devtools workitem resolve",
                  item.content_hash, started, summary,
                  artifact)
    else:
        click.echo(json.dumps(data, indent=2, ensure_ascii=False))
    if not passed:
        raise SystemExit(1)


@click.group(name="baseline")
def baseline() -> None:
    """Línea base de build y tests antes de tocar código."""


@baseline.command("run")
@_project_option
@_evidence_option
@_output_option
def baseline_run(project_dir: Path, evidence: bool, output: Path | None) -> None:
    """Gate `baseline_report`: ejecuta `baseline.commands`; los fallos previos no se atribuyen al cambio."""
    started = datetime.now(timezone.utc)
    root = project_dir.resolve()
    try:
        commands = load_baseline_commands(root)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    report = run_baseline(root, commands)
    artifact = _write(root, output, report)
    summary = (f"{len(commands)} comandos; estado {report['status']}; fallos preexistentes: "
               f"{', '.join(report['preexisting_failures']) or 'ninguno'}"
               + ("; árbol con cambios sin confirmar" if report["dirty"] else ""))
    passed = report["status"] != "unusable"
    if evidence:
        _evidence("baseline_report", passed, "devtools baseline run", baseline_hash(report), started, summary, artifact)
    else:
        click.echo(json.dumps(report, indent=2, ensure_ascii=False))
    if not passed:
        raise SystemExit(1)


@click.group(name="context")
def context() -> None:
    """Contexto del proyecto con presupuesto y trazabilidad de fuentes."""


@context.command("build")
@_project_option
@click.option("--resolve", "resolve", multiple=True, metavar="MÓDULO=PERFIL")
@click.option("--target-profile", type=click.Choice(sorted(PROFILES)), default=None,
              help="Declara el perfil objetivo de un repositorio sin módulos detectados (bootstrap greenfield).")
@click.option("--include", "include", multiple=True, help="Fichero adicional a leer (repetible).")
@click.option("--budget", default=120_000, show_default=True, type=click.IntRange(1_000, 2_000_000))
@_evidence_option
@_output_option
def context_build(project_dir: Path, resolve: tuple[str, ...], target_profile: str | None,
                  include: tuple[str, ...], budget: int, evidence: bool, output: Path | None) -> None:
    """Gate `project_context`: registra qué ficheros se leyeron y cuáles se excluyeron (lo oculto no se lee)."""
    started = datetime.now(timezone.utc)
    root = project_dir.resolve()
    if target_profile and resolve:
        raise click.ClickException("--target-profile y --resolve no se pueden combinar")
    try:
        resolutions = {} if target_profile else load_stack_resolutions(root)
        resolutions.update(_resolutions(resolve))
        detection = detect_stacks(root, resolutions, target_profile)
        inventory = build_inventory(root, resolutions, target_profile)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    built = build_context(root, inventory, detection, list(include), budget)
    artifact = _write(root, output, built)
    passed = bool(built["sources"] or built["modules"])
    profiles = sorted({module["profile"] for module in built["modules"] if module["profile"]})
    summary = (f"{len(built['sources'])} fuentes, perfiles: {', '.join(profiles) or 'ninguno'}, "
               f"{built['budget']['used_bytes']}/{built['budget']['limit_bytes']} bytes; "
               f"{len(built['excluded'])} excluidas")
    if evidence:
        _evidence("project_context", passed, "devtools context build", context_hash(built), started, summary, artifact)
    else:
        click.echo(json.dumps(built, indent=2, ensure_ascii=False))
    if not passed:
        raise SystemExit(1)


@click.group(name="plan")
def plan() -> None:
    """Plan de implementación v3 con trazabilidad y guía educativa."""


def _flows(project_dir: Path) -> dict[str, Any]:
    try:
        return catalog.load_flows(project_dir)
    except catalog.CatalogError as exc:
        raise click.ClickException(str(exc)) from exc


def _load_plan_inputs(plan_file: Path, work_item_file: Path,
                      project_dir: Path = Path("."), *, allow_legacy: bool = False
                      ) -> tuple[dict[str, Any], dict[str, Any], list[str], dict[str, Any]]:
    plan_data = _read_json(plan_file, "el plan")
    item = _read_json(work_item_file, "el work item")
    criteria = [c["id"] for c in item.get("acceptance_criteria", []) if isinstance(c, dict) and "id" in c]
    flows = _flows(project_dir)
    return plan_data, item, validate_plan(plan_data, criteria, flows, allow_legacy=allow_legacy), flows


def _plan_revision(plan_data: dict[str, Any], flows: dict[str, Any]) -> dict[str, Any]:
    try:
        return freeze_test_cards(plan_data, flows)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc


_plan_option = click.option("--plan", "plan_file", required=True, type=click.Path(dir_okay=False, path_type=Path))
_item_option = click.option("--work-item", "work_item_file", required=True,
                            type=click.Path(dir_okay=False, path_type=Path), help="work-item.json de `workitem resolve`.")


@plan.command("validate")
@_project_option
@_plan_option
@_item_option
@_evidence_option
def plan_validate(project_dir: Path, plan_file: Path, work_item_file: Path, evidence: bool) -> None:
    """Valida la trazabilidad y, si existe, la guía educativa."""
    started = datetime.now(timezone.utc)
    plan_data, _item, problems, flows = _load_plan_inputs(plan_file, work_item_file, project_dir)
    revision = _plan_revision(plan_data, flows) if isinstance(plan_data, dict) and not problems else plan_data
    digest = plan_hash(revision) if isinstance(revision, dict) else plan_hash({})
    summary = ("matriz trazable; guía validada cuando está presente" if not problems
               else f"{len(problems)} problemas: " + "; ".join(problems[:5]))
    if evidence:
        _evidence("plan_traceability", not problems, "devtools plan validate", digest, started, summary, None)
    else:
        click.echo(f"{summary}\nplan_hash: {digest}" if not problems else "\n".join(f"- {p}" for p in problems))
    if problems:
        raise SystemExit(1)


def _check_plan_output_paths(documents: dict[str, Path], plan_file: Path, work_item_file: Path) -> None:
    outputs = list(documents.values())
    reserved = (() if "manual_guide" in documents else
                (documents["implementation_plan"].parent / "PLAN DE IMPLEMENTACIÓN MANUAL.md",))
    for index, path in enumerate(outputs):
        for other in (*outputs[index + 1:], plan_file, work_item_file, *reserved):
            if (path.resolve() == other.resolve()
                    or (path.exists() and other.exists() and path.samefile(other))):
                raise click.ClickException(
                    f"las rutas de los documentos deben ser distintas entre sí y de las entradas: {path} / {other}"
                )


@plan.command("render")
@_project_option
@_plan_option
@_item_option
@click.option("--output", type=click.Path(dir_okay=False, path_type=Path), required=True)
@click.option("--json", "as_json", is_flag=True, help="Imprime hash, rutas, Markdown para el chat y avisos en JSON.")
@click.option("--check", is_flag=True, help="Verifica los documentos existentes sin modificarlos.")
def plan_render(project_dir: Path, plan_file: Path, work_item_file: Path, output: Path, as_json: bool,
                check: bool) -> None:
    """Genera o verifica el plan, las pruebas y, si existe, la guía manual."""
    plan_data, item, problems, flows = _load_plan_inputs(plan_file, work_item_file, project_dir, allow_legacy=True)
    if problems:
        raise click.ClickException("\n".join(f"- {p}" for p in problems))
    if plan_data.get("schema_version") == LEGACY_SCHEMA_VERSION and "implementation_steps" not in plan_data:
        raise click.ClickException("el plan v2 no incluye pasos manuales; prepara un plan v3 para generar la guía")

    documents = {}
    if plan_data.get("schema_version") == LEGACY_SCHEMA_VERSION or "tutorial_overview" in plan_data:
        documents["manual_guide"] = output.parent / "PLAN DE IMPLEMENTACIÓN MANUAL.md"
    documents["implementation_plan"] = output
    documents["test_plan"] = output.parent / "test-plan.md"
    _check_plan_output_paths(documents, plan_file, work_item_file)

    contents = render_review_documents(plan_data, item, flows)
    if check:
        for key, path in documents.items():
            try:
                actual = path.read_bytes()
            except FileNotFoundError as exc:
                raise click.ClickException(f"el documento no existe: {path}") from exc
            except OSError as exc:
                raise click.ClickException(f"no se pudo leer el documento {path}: {exc}") from exc
            if actual != contents[key].encode("utf-8"):
                raise click.ClickException(f"el documento no corresponde al plan y work item suministrados: {path}")
    else:
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise click.ClickException(f"no se pudo crear el directorio {output.parent}: {exc}") from exc
        for key, path in documents.items():
            try:
                path.write_text(contents[key], encoding="utf-8", newline="\n")
            except OSError as exc:
                raise click.ClickException(f"no se pudo escribir el documento {path}: {exc}") from exc

    warnings = []
    if "manual_guide" not in documents:
        warnings.append("Plan sin guía manual: solo puede continuar en modo auto.")
    if not plan_data.get("test_cards"):
        warnings.append("No hay fichas QA detalladas; el plan de pruebas solo recoge tests y smoke declarados.")
    if plan_data.get("schema_version") == LEGACY_SCHEMA_VERSION:
        warnings.append("Guía de formato anterior; para una guía educativa prepara y aprueba un plan v3.")
    paths = {key: path.resolve().as_posix() for key, path in documents.items()}
    labels = []
    if "manual_guide" in documents:
        labels.append(("manual_guide", "Guía de implementación manual"))
    labels.extend([
        ("implementation_plan", "Plan de implementación"),
        ("test_plan", "Plan de pruebas"),
    ])
    chat_markdown = "\n".join(
        ["### 📋 Documentos de INIT", ""]
        + [f"- [{label}](<{urllib.parse.quote(paths[key], safe='/: ')}>)" for key, label in labels]
    )
    if as_json:
        click.echo(json.dumps({
            "plan_hash": plan_hash(_plan_revision(plan_data, flows)), "documents": paths,
            "chat_markdown": chat_markdown, "warnings": warnings,
        }, ensure_ascii=False, indent=2))
        return
    click.echo(f"Plan {'verificado' if check else 'escrito'} en {paths['implementation_plan']}")
    click.echo(chat_markdown)
    for warning in warnings:
        click.echo(f"Aviso: {warning}")


@plan.command("approval-params")
@_plan_option
@_project_option
def plan_params(plan_file: Path, project_dir: Path) -> None:
    """Imprime `{"plan_approval": "<hash>"}` para el campo approval_params del checkpoint."""
    plan_data = _read_json(plan_file, "el plan")
    if not isinstance(plan_data, dict):
        raise click.ClickException("el plan debe ser un objeto JSON")
    click.echo(json.dumps({"plan_approval": plan_hash(_plan_revision(plan_data, _flows(project_dir.resolve())))}))


@plan.command("request-approval")
@_project_option
@click.argument("run_id")
@_plan_option
@_item_option
@click.option("--ttl-hours", default=24, show_default=True, type=int)
def plan_request_approval(project_dir: Path, run_id: str, plan_file: Path, work_item_file: Path, ttl_hours: int) -> None:
    """Solicita la aprobación humana del plan, ligada a su hash (sustituye al A.1.4 de chat)."""
    plan_data, item, problems, flows = _load_plan_inputs(plan_file, work_item_file, project_dir)
    if problems:
        raise click.ClickException("el plan no es trazable; corrígelo antes de pedir aprobación:\n"
                                   + "\n".join(f"- {p}" for p in problems))
    root = project_dir.resolve()
    service = RunService(FileStateStore(runs_root(root)), git=GitPort(root))
    revision = _plan_revision(plan_data, flows)
    digest = plan_hash(revision)
    try:
        state = service.get(run_id)
        if state.repositories is not None:
            from devtools.runtime.multirepo import save_plan

            save_plan(service.store, run_id, revision)
        approval = service.request_approval(run_id, "plan_approval", digest,
                                            f"Plan de la US {item.get('id')}: {item.get('title', '')}", ttl_hours)
        service.set_qa_policy(run_id, {**qa_policy(plan_data), "plan_hash": digest})
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"Aprobación {approval['id']} {approval['status']}; caduca {approval['expires_at']}\n"
               f"Pregunta a la persona en el chat; si responde que sí: devtools run grant {run_id} "
               f"{approval['id']} --user-message \"<su mensaje>\"")


def _allowed_origins(project_dir: Path) -> tuple[str, ...]:
    path = project_dir / ".devkit" / "project.yaml"
    extra: list[str] = []
    if path.is_file():
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            data = {}
        raw = (data.get("skills") or {}).get("allowed_origins", []) if isinstance(data, dict) else []
        extra = [o for o in raw if isinstance(o, str)] if isinstance(raw, list) else []
    return tuple(dict.fromkeys((*DEFAULT_ALLOWED_ORIGINS, *extra)))


@click.group(name="skills")
def skills() -> None:
    """Skills oficiales remotos fijados por run (ADR-011)."""


@skills.command("resolve")
@_project_option
@click.argument("run_id")
@click.option("--origin", default="github.com/android/skills", show_default=True)
@click.option("--refresh", is_flag=True, help="Actualiza la versión fijada y registra qué cambió.")
@click.option("--offline", is_flag=True, help="Usa la copia local (versión desconocida).")
@click.option("--materialize", is_flag=True, help="Descarga la documentación (sin scripts) a la caché del run.")
def skills_resolve(project_dir: Path, run_id: str, origin: str, refresh: bool, offline: bool,
                   materialize: bool) -> None:
    """Fija tag, SHA y hash del origen para el run. Scripts nuevos quedan pendientes de revisión humana."""
    root = project_dir.resolve()
    store = FileStateStore(runs_root(root))
    try:
        store.load(run_id)
        run_dir = runs_root(root) / run_id
        allowed = _allowed_origins(root)
        source = GitHubSkillSource(allowed)
        home = Path.home()
        fallback = LocalFallbackSource((root / ".github" / "skills", home / ".copilot" / "skills",
                                        home / ".claude" / "skills"))
        primary = fallback if offline else source
        result = resolve_for_run(run_dir, origin, primary, None if offline else fallback, allowed, refresh)
        if materialize and result["snapshot"]["source"] == "web" and not result["reused"]:
            snapshot = source.resolve(origin, result["snapshot"]["tag"])
            written = source.materialize(snapshot, run_dir / "skills-cache" / origin.replace("/", "_"))
            result["materialized_files"] = len(written)
    except PolicyViolation as exc:
        raise click.ClickException(f"DENEGADO: {exc}") from exc
    except SkillSourceUnavailable as exc:
        raise click.ClickException(f"BLOCKED: {exc}") from exc
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))
    if result["diff"]["requires_review"]:
        click.echo("REVISIÓN REQUERIDA: hay scripts nuevos; no los uses sin aprobación (R3).", err=True)
        raise SystemExit(2)


@click.group(name="config")
def config() -> None:
    """Configuración efectiva del proyecto."""


@config.command("mode")
@_project_option
def config_mode(project_dir: Path) -> None:
    """Imprime `lifecycle.mode` (legacy|shadow|runtime); `legacy` si no está configurado."""
    try:
        click.echo(load_settings(project_dir.resolve()).lifecycle_mode)
    except DevkitRuntimeError as exc:
        raise click.ClickException("\n".join(getattr(exc, "problems", [str(exc)]))) from exc


@config.command("migrate")
@_project_option
@click.option("--write", is_flag=True, help="Escribe .devkit/project.yaml (por defecto solo lo muestra).")
@click.option("--force", is_flag=True, help="Fusiona con un project.yaml existente conservando sus claves.")
def config_migrate(project_dir: Path, write: bool, force: bool) -> None:
    """Genera `.devkit/project.yaml` desde `.github/devkit-project.config.md`."""
    try:
        text, written = migrate(project_dir.resolve(), write, force)
    except DevkitRuntimeError as exc:
        raise click.ClickException("\n".join(getattr(exc, "problems", [str(exc)]))) from exc
    click.echo(text)
    click.echo("escrito .devkit/project.yaml" if written else "(simulación: usa --write para escribirlo)")


@config.command("init")
@_project_option
@click.option("--write", is_flag=True, help="Escribe .devkit/project.yaml (por defecto solo lo muestra).")
def config_init(project_dir: Path, write: bool) -> None:
    """Crea un `.devkit/project.yaml` mínimo para el ciclo agentic (modo `runtime`)."""
    try:
        text, written = init_config(project_dir.resolve(), write)
    except DevkitRuntimeError as exc:
        raise click.ClickException("\n".join(getattr(exc, "problems", [str(exc)]))) from exc
    click.echo(text)
    click.echo("escrito .devkit/project.yaml" if written else "(simulación: usa --write para escribirlo)")


@config.command("set-mode")
@click.argument("mode", type=click.Choice(list(LIFECYCLE_MODES)))
@_project_option
def config_set_mode(mode: str, project_dir: Path) -> None:
    """Cambia `lifecycle.mode`; `legacy` revierte al ciclo por chat sin perder el resto de la configuración."""
    try:
        set_mode(project_dir.resolve(), mode)
    except DevkitRuntimeError as exc:
        raise click.ClickException("\n".join(getattr(exc, "problems", [str(exc)]))) from exc
    click.echo(f"lifecycle.mode = {mode}")


@config.command("validate")
@_project_option
@_evidence_option
def config_validate(project_dir: Path, evidence: bool) -> None:
    """Gate `config_valid`: `.devkit/project.yaml` y `baseline.commands` válidos y sin secretos."""
    started = datetime.now(timezone.utc)
    root = project_dir.resolve()
    problems: list[str] = []
    path = config_path(root)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if find_secrets(text):
        problems.append(f"{path.name} contiene un posible secreto; usa referencias a variables de entorno")
    for loader in (load_settings, load_baseline_commands):
        try:
            loader(root)
        except DevkitRuntimeError as exc:
            problems.extend(getattr(exc, "problems", [str(exc)]))
    summary = ("configuración válida" if not problems else f"{len(problems)} problemas: " + "; ".join(problems[:5]))
    if not path.is_file():
        summary += " (sin .devkit/project.yaml: valores por defecto)"
    digest = "sha256:" + hashlib.sha256(text.encode()).hexdigest()
    if evidence:
        _evidence("config_valid", not problems, "devtools config validate", digest, started, summary, None)
    else:
        click.echo(summary if not problems else "\n".join(f"- {p}" for p in problems))
    if problems:
        raise SystemExit(1)
