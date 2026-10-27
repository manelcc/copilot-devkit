from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click
import yaml

from devtools.commands.dev_cmd import _base, _emit, _run_dir, _workdir
from devtools.commands.init_cmd import _evidence_option, _project_option
from devtools.commands.run_cmd import _fail, runs_root
from devtools.runtime import gates, learn
from devtools.runtime.capabilities import SearchRoots, _find_skill
from devtools.runtime.errors import DevkitRuntimeError
from devtools.runtime.scope import changed_files
from devtools.runtime.store import FileStateStore

_cwd_option = click.option("--cwd", type=click.Path(file_okay=False, path_type=Path), default=None,
                           help="Directorio de trabajo (por defecto el worktree del run).")
_base_option = click.option("--base", default=None, help="Rama o SHA base del diff (por defecto el HEAD del run).")


def _min_confidence(root: Path, override: float | None) -> float:
    if override is not None:
        return override
    path = root / ".devkit" / "project.yaml"
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        value = (data.get("knowledge") or {}).get("min_confidence") if isinstance(data, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1:
            return float(value)
    return learn.MIN_CONFIDENCE


def _kdir(root: Path, run_id: str) -> Path:
    return learn.knowledge_dir(_run_dir(root, run_id))


def _classification(root: Path, run_id: str) -> list[dict[str, Any]]:
    return learn.read_json(_kdir(root, run_id) / "knowledge-classification.json", "clasificación")["items"]


@click.group(name="learn")
def learn_group() -> None:
    """Área LEARN: conocimiento reutilizable (docs y skills) derivado del cambio."""


@learn_group.command("signals")
@click.argument("run_id")
@_project_option
@_cwd_option
@_base_option
def signals_cmd(run_id: str, project_dir: Path, cwd: Path | None, base: str | None) -> None:
    """Ficheros cambiados y pistas por tipo (dependencias, contratos, migraciones...) para redactar candidatos."""
    root = project_dir.resolve()
    work = _workdir(root, run_id, cwd)
    files = changed_files(work, _base(root, run_id, base))
    click.echo(json.dumps({"changed_files": files, "signals": learn.signals_from_files(files)},
                          indent=2, ensure_ascii=False))


@learn_group.command("harvest")
@click.argument("run_id")
@click.option("--candidates", "candidates_file", type=click.Path(dir_okay=False, path_type=Path), required=True,
              help="Lista JSON de candidatos {id, kind, title, summary, files}. Vacía si no hay conocimiento nuevo.")
@_project_option
@_cwd_option
@_base_option
@_evidence_option
def harvest_cmd(run_id: str, candidates_file: Path, project_dir: Path, cwd: Path | None, base: str | None,
                evidence: bool) -> None:
    """Valida los candidatos frente al diff y los guarda; gate knowledge_candidates."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    work = _workdir(root, run_id, cwd)
    try:
        candidates = learn.read_json(candidates_file, "candidatos")
        problems = learn.validate_candidates(candidates, changed_files(work, _base(root, run_id, base)))
    except DevkitRuntimeError as exc:
        candidates, problems = [], [str(exc)]
    if not problems:
        learn.write_json(_kdir(root, run_id) / "knowledge-candidates.json",
                         {"schema_version": learn.SCHEMA_VERSION, "items": candidates})
    summary = (f"{len(candidates)} candidato(s) de conocimiento" if candidates else "no_candidates: sin conocimiento nuevo"
               ) if not problems else f"candidatos inválidos: {problems}"
    _emit("knowledge_candidates", not problems, "devtools-learn-harvest", learn.digest(candidates), started,
          summary, "knowledge/knowledge-candidates.json" if not problems else None, evidence, problems)


@learn_group.command("classify")
@click.argument("run_id")
@click.option("--classification", "classification_file", type=click.Path(dir_okay=False, path_type=Path), required=True)
@click.option("--min-confidence", type=click.FloatRange(0, 1), default=None,
              help="Umbral para skills (por defecto `knowledge.min_confidence` del project.yaml o 0.7).")
@_project_option
@_evidence_option
def classify_cmd(run_id: str, classification_file: Path, min_confidence: float | None, project_dir: Path,
                 evidence: bool) -> None:
    """Valida la clasificación (tipo, destino, reutilización, duplicados); gate knowledge_classification."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    try:
        candidates = learn.read_json(_kdir(root, run_id) / "knowledge-candidates.json", "candidatos")["items"]
        items = learn.read_json(classification_file, "clasificación")
        roots = SearchRoots.default(root)
        names = {str(i.get("target", "")) for i in items if isinstance(i, dict) and i.get("type") in learn.SKILL_TYPES}
        existing = {n for n in names if _find_skill(n, roots.skills)}
        problems = learn.validate_classification(items, candidates, existing, _min_confidence(root, min_confidence))
    except DevkitRuntimeError as exc:
        items, problems = [], [str(exc)]
    if not problems:
        learn.write_json(_kdir(root, run_id) / "knowledge-classification.json",
                         {"schema_version": learn.SCHEMA_VERSION, "items": items})
    counts: dict[str, int] = {}
    for item in items if not problems else []:
        counts[item["type"]] = counts.get(item["type"], 0) + 1
    summary = f"clasificación válida: {counts or 'sin candidatos'}" if not problems else f"clasificación inválida: {problems}"
    _emit("knowledge_classification", not problems, "devtools-learn-classify", learn.digest(items), started,
          summary, "knowledge/knowledge-classification.json" if not problems else None, evidence, problems)


@learn_group.command("docs-check")
@click.argument("run_id")
@_project_option
@_cwd_option
@_base_option
@_evidence_option
def docs_check_cmd(run_id: str, project_dir: Path, cwd: Path | None, base: str | None, evidence: bool) -> None:
    """La doc clasificada está en el diff (o como parche de wiki) y sin enlaces rotos; gate docs_synced."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    work = _workdir(root, run_id, cwd)
    try:
        items = _classification(root, run_id)
        problems = learn.check_docs(work, items, changed_files(work, _base(root, run_id, base)),
                                    _kdir(root, run_id) / "docs-patch")
    except DevkitRuntimeError as exc:
        items, problems = [], [str(exc)]
    docs = [i for i in items if i.get("type") in learn.DOC_TYPES]
    summary = f"{len(docs)} cambio(s) documental(es) verificados" if not problems else f"docs incompletas: {problems}"
    _emit("docs_synced", not problems, "devtools-learn-docs", learn.digest(items), started, summary,
          None, evidence, problems)


@learn_group.command("skills-install")
@click.argument("run_id")
@click.option("--skill", required=True, help="project-skill clasificada con borrador en knowledge/skill-proposals/.")
@_project_option
@_cwd_option
def skills_install_cmd(run_id: str, skill: str, project_dir: Path, cwd: Path | None) -> None:
    """Instala en `.github/skills/` del worktree el borrador validado de una project-skill (viaja en el MR)."""
    root = project_dir.resolve()
    try:
        items = _classification(root, run_id)
        if not any(i.get("type") == "project-skill" and i.get("target") == skill for i in items):
            raise click.ClickException(f"'{skill}' no está clasificada como project-skill en este run")
        target = learn.install_project_skill(_kdir(root, run_id) / "skill-proposals", _workdir(root, run_id, cwd), skill)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"Skill instalada: {learn.project_skill_path(skill)} ({target})")


@learn_group.command("skills-check")
@click.argument("run_id")
@_project_option
@_cwd_option
@_base_option
@_evidence_option
def skills_check_cmd(run_id: str, project_dir: Path, cwd: Path | None, base: str | None, evidence: bool) -> None:
    """Valida los borradores y que las project-skill estén instaladas en el diff; gate skill_validated."""
    root = project_dir.resolve()
    started = datetime.now(timezone.utc)
    try:
        work = _workdir(root, run_id, cwd)
        items = _classification(root, run_id)
        problems = learn.check_skill_drafts(_kdir(root, run_id) / "skill-proposals", items, work,
                                            changed_files(work, _base(root, run_id, base)))
    except DevkitRuntimeError as exc:
        items, problems = [], [str(exc)]
    drafts = [i for i in items if i.get("type") in learn.SKILL_TYPES]
    summary = f"{len(drafts)} borrador(es) de skill válidos" if not problems else f"borradores inválidos: {problems}"
    _emit("skill_validated", not problems, "devtools-learn-skills", learn.digest(items), started, summary,
          None, evidence, problems)


@learn_group.command("promote-hash")
@click.argument("run_id")
@click.option("--skill", required=True)
@_project_option
def promote_hash_cmd(run_id: str, skill: str, project_dir: Path) -> None:
    """Hash de parámetros para solicitar la aprobación `promote_skill`."""
    click.echo(learn.promotion_params_hash(skill, _kdir(project_dir.resolve(), run_id) / "skill-proposals" / skill))


@learn_group.command("promote")
@click.argument("run_id")
@click.option("--skill", required=True, help="Skill de plataforma clasificada en el run.")
@click.option("--out", "out_dir", type=click.Path(file_okay=False, path_type=Path), default=None,
              help="Destino del paquete (por defecto .devkit/knowledge/promotions/).")
@_project_option
def promote_cmd(run_id: str, skill: str, out_dir: Path | None, project_dir: Path) -> None:
    """Empaqueta una skill de plataforma tras el merge verificado y con aprobación humana vigente.

    Solo prepara el paquete con su procedencia; abrir el MR en el repo DevKit lo hace una persona.
    """
    root = project_dir.resolve()
    try:
        state = FileStateStore(runs_root(root)).load(run_id)
        merge = state.merge_result or {}
        if merge.get("verified") is not True or merge.get("state") != "merged":
            raise click.ClickException("la skill solo se promueve tras el merge verificado del MR del run")
        items = _classification(root, run_id)
        if not any(i.get("type") == "platform-skill" and i.get("target") == skill for i in items):
            raise click.ClickException(f"'{skill}' no está clasificada como platform-skill en este run")
        proposals = _kdir(root, run_id) / "skill-proposals"
        granted = gates.find_approval(state, learn.PROMOTE_ACTION,
                                      learn.promotion_params_hash(skill, proposals / skill),
                                      datetime.now(timezone.utc))
        target = learn.promote_skill(
            proposals, out_dir or root / ".devkit" / "knowledge" / "promotions", skill,
            {"run_id": run_id, "work_item": state.work_item_id, "merge_sha": merge.get("head_sha"),
             "merge_url": merge.get("url")}, granted is not None)
    except DevkitRuntimeError as exc:
        raise _fail(exc) from exc
    click.echo(f"paquete listo: {target}")
