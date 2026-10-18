from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import click

from devtools.runtime.backlog import load_stack_resolutions, save_stack
from devtools.runtime.capabilities import manifest_hash, resolve_capabilities
from devtools.runtime.evidence import build_evidence
from devtools.runtime.inventory import build_inventory, inventory_hash
from devtools.runtime.stackdetect import detect_stacks
from devtools.runtime.stacks import PROFILES


def _parse_resolutions(values: tuple[str, ...]) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        path, sep, profile = value.partition("=")
        if not sep or not path or not profile:
            raise click.BadParameter(f"'{value}': usa <ruta-del-módulo>=<perfil>", param_hint="--resolve")
        result[path] = profile
    return result


def _write_artifact(project_dir: Path, output: Path | None, payload: dict) -> str | None:
    if output is None:
        return None
    target = output if output.is_absolute() else project_dir / output
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        return target.resolve().relative_to(project_dir).as_posix()
    except ValueError:
        return str(target.resolve())


def _detect(project_dir: Path, resolve: tuple[str, ...]) -> dict:
    try:
        saved = load_stack_resolutions(project_dir)
        return detect_stacks(project_dir, {**saved, **_parse_resolutions(resolve)})
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc


def _detect_target(project_dir: Path, target_profile: str) -> dict:
    try:
        return detect_stacks(project_dir, target_profile=target_profile)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc


_project_option = click.option("--project-dir", type=click.Path(file_okay=False, path_type=Path),
                               default=Path("."), show_default=True)
_resolve_option = click.option("--resolve", "resolve", multiple=True, metavar="MÓDULO=PERFIL",
                               help="Decisión del usuario para un módulo ambiguo (repetible).")
_evidence_option = click.option("--evidence", is_flag=True, help="Imprime la evidencia del gate en JSON.")
_output_option = click.option("--output", type=click.Path(dir_okay=False, path_type=Path), default=None,
                              help="Escribe el artefacto JSON en esta ruta.")


def _emit_evidence(gate_id: str, passed: bool, tool: str, inputs_hash: str, started: datetime, summary: str,
                   artifact: str | None) -> None:
    click.echo(json.dumps(build_evidence(gate_id, passed, tool, inputs_hash, started,
                                         datetime.now(timezone.utc), summary, artifact), indent=2))


@click.group(name="stack")
def stack() -> None:
    """Registro de perfiles y detección de stack por módulo."""


@stack.command("profiles")
@click.option("--json", "as_json", is_flag=True)
def profiles_cmd(as_json: bool) -> None:
    """Lista los perfiles registrados."""
    if as_json:
        click.echo(json.dumps([{"id": p.id, "label": p.label, "languages": list(p.languages),
                                "orchestrator": p.orchestrator} for p in PROFILES.values()], indent=2))
        return
    for profile in PROFILES.values():
        click.echo(f"{profile.id:16} {profile.label} ({profile.orchestrator})")


@stack.command("detect")
@_project_option
@_resolve_option
@_evidence_option
@_output_option
@click.option("--json", "as_json", is_flag=True)
@click.option("--save", is_flag=True, help="Guarda los perfiles resueltos en `.devkit/project.yaml` (sección `stack`).")
@click.option("--target-profile", type=click.Choice(sorted(PROFILES)), default=None,
              help="Declara el perfil objetivo de un repositorio sin módulos detectados (bootstrap greenfield).")
def detect_cmd(project_dir: Path, resolve: tuple[str, ...], evidence: bool, output: Path | None, as_json: bool,
               save: bool, target_profile: str | None) -> None:
    """Detecta lenguaje y perfil por módulo (gate `stack_detection`). Sale con 1 si hay ambigüedad o no hay perfil."""
    started = datetime.now(timezone.utc)
    root = project_dir.resolve()
    if target_profile and resolve:
        raise click.ClickException("--target-profile y --resolve no se pueden combinar")
    if target_profile and save:
        raise click.ClickException("--target-profile no se guarda en project.yaml; conserva su evidencia en el run")
    result = _detect_target(root, target_profile) if target_profile else _detect(root, resolve)
    artifact = _write_artifact(root, output, result)
    passed = bool(result["modules"]) and not result["unresolved"]
    if save and passed:
        save_stack(root, {m["path"]: m["profile"] for m in result["modules"]}, result["markers_hash"])
    declared = f"; perfil objetivo declarado: {target_profile}" if target_profile else ""
    summary = (f"{len(result['modules'])} módulos, perfiles: {', '.join(result['profiles']) or 'ninguno'}; "
               f"sin resolver: {', '.join(result['unresolved']) or 'ninguno'}{declared}")
    if evidence:
        _emit_evidence("stack_detection", passed, "devtools stack detect", result["markers_hash"], started,
                       summary, artifact)
    elif as_json:
        click.echo(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        for module in result["modules"]:
            label = module["profile"] or f"sin resolver ({', '.join(module['candidates']) or 'sin candidatos'})"
            click.echo(f"{module['path']}: {label} [{module['confidence']}] — {'; '.join(module['evidence'])}")
        if not result["modules"]:
            click.echo("Sin señales de ningún stack: indica el perfil con --resolve o añade el módulo.")
        click.echo(summary)
    if not passed:
        raise SystemExit(1)


@click.group(name="project")
def project() -> None:
    """Descubrimiento del proyecto (INIT.DISCOVER)."""


@project.command("inventory")
@_project_option
@_resolve_option
@click.option("--target-profile", type=click.Choice(sorted(PROFILES)), default=None,
              help="Declara el perfil objetivo de un repositorio sin módulos detectados (bootstrap greenfield).")
@_evidence_option
@_output_option
def inventory_cmd(project_dir: Path, resolve: tuple[str, ...], target_profile: str | None, evidence: bool,
                  output: Path | None) -> None:
    """Genera `project-inventory.json` (gate `project_inventory`); no lee ni imprime contenido sensible."""
    started = datetime.now(timezone.utc)
    root = project_dir.resolve()
    if target_profile and resolve:
        raise click.ClickException("--target-profile y --resolve no se pueden combinar")
    try:
        inventory = build_inventory(root, _parse_resolutions(resolve), target_profile)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    artifact = _write_artifact(root, output, inventory)
    if evidence:
        profiles = sorted({module["profile"] for module in inventory["modules"] if module["profile"]})
        _emit_evidence("project_inventory", True, "devtools project inventory", inventory_hash(inventory), started,
                       f"{len(inventory['modules'])} módulos, perfiles: {', '.join(profiles) or 'ninguno'}, "
                       f"{len(inventory['ci'])} ficheros de CI", artifact)
    else:
        click.echo(json.dumps(inventory, indent=2, ensure_ascii=False))


@click.group(name="capabilities")
def capabilities() -> None:
    """Capability manifest por perfil y área."""


@capabilities.command("resolve")
@_project_option
@_resolve_option
@_evidence_option
@_output_option
@click.option("--profile", "profiles", multiple=True, help="Fuerza perfiles en vez de detectarlos.")
def resolve_cmd(project_dir: Path, resolve: tuple[str, ...], evidence: bool, output: Path | None,
                profiles: tuple[str, ...]) -> None:
    """Resuelve `capability-manifest.json` (gate `capability_manifest`). Falta de requerido → sale con 1."""
    started = datetime.now(timezone.utc)
    root = project_dir.resolve()
    chosen = list(profiles)
    if not chosen:
        detection = _detect(root, resolve)
        if detection["unresolved"] or not detection["profiles"]:
            raise click.ClickException(
                "stack sin resolver (" + (", ".join(detection["unresolved"]) or "sin módulos")
                + "); ejecuta `devtools stack detect` y usa --resolve")
        chosen = detection["profiles"]
    try:
        manifest = resolve_capabilities(root, chosen)
    except KeyError as exc:
        raise click.ClickException(exc.args[0]) from exc
    artifact = _write_artifact(root, output, manifest)
    passed = manifest["status"] == "ready"
    summary = (f"perfiles {', '.join(manifest['profiles'])}; faltan {len(manifest['missing_required'])} requeridos; "
               f"{len(manifest['degraded'])} capacidades opcionales degradadas")
    if evidence:
        _emit_evidence("capability_manifest", passed, "devtools capabilities resolve", manifest_hash(manifest),
                       started, summary, artifact)
    else:
        click.echo(json.dumps(manifest, indent=2, ensure_ascii=False))
    if not passed:
        for item in manifest["missing_required"]:
            click.echo(f"BLOCKED {item['area']}: falta {item['kind']} {item['name']} → {item['action']}", err=True)
        raise SystemExit(1)
