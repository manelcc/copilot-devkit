"""Núcleo del área LEARN: detecta conocimiento reutilizable en el cambio, lo clasifica y valida
la documentación y las skills derivadas antes de que viajen en el MR (o se promuevan tras el merge)."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

import yaml

from devtools.runtime.errors import PolicyViolation, ValidationError
from devtools.runtime.redact import find_secrets

SCHEMA_VERSION = 1
KINDS = ("algorithm", "process", "integration", "contract", "pattern", "decision", "workaround", "config")
DOC_TYPES = ("doc-update", "new-doc", "adr")
SKILL_TYPES = ("project-skill", "platform-skill")
TYPES = (*DOC_TYPES, *SKILL_TYPES, "none")
MIN_CONFIDENCE = 0.7
WIKI_PREFIX = "wiki:"
PROMOTE_ACTION = "promote_skill"

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")
_SKILL_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{2,60}$")
_ABSOLUTE_USER_PATH = re.compile(r"(?:/Users/|/home/|[A-Za-z]:\\Users\\)")
_MD_LINK = re.compile(r"\[[^\]]*\]\(([^)\s#]+)(?:#[^)]*)?\)")
REQUIRED_SKILL_HEADINGS = tuple(f"## {s}" for s in (
    "Purpose", "When to use", "When NOT to use", "Inputs", "Steps", "Expected outputs", "Validation", "Examples"))

# Pistas por ruta: orientan al agente, no sustituyen su criterio al redactar los candidatos.
_SIGNAL_HINTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("dependency", re.compile(r"(build\.gradle(\.kts)?|libs\.versions\.toml|Package\.swift|Podfile|requirements.*\.txt|pyproject\.toml)$")),
    ("contract", re.compile(r"(openapi|swagger|\.proto$|schema.*\.json$|/api/|Api\.(kt|swift|java)$)", re.IGNORECASE)),
    ("migration", re.compile(r"(migration|/db/|\.sql$)", re.IGNORECASE)),
    ("config", re.compile(r"(\.ya?ml$|\.properties$|\.plist$|BuildConfig|Config\.(kt|swift|py)$)")),
    ("ci", re.compile(r"(\.gitlab-ci|\.github/workflows|azure-pipelines)")),
    ("docs_touched", re.compile(r"(^docs/|\.md$)")),
)


def knowledge_dir(run_dir: Path) -> Path:
    path = Path(run_dir) / "knowledge"
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path: Path, what: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError([f"no se pudo leer {what} ({path}): {exc}"]) from exc


def digest(payload: Any) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def min_confidence(project_dir: Path, override: float | None = None) -> float:
    if override is not None:
        return override
    path = Path(project_dir) / ".devkit" / "project.yaml"
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        value = (data.get("knowledge") or {}).get("min_confidence") if isinstance(data, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1:
            return float(value)
    return MIN_CONFIDENCE


def signals_from_files(files: list[str]) -> list[dict[str, Any]]:
    """Agrupa los ficheros cambiados por tipo de señal para guiar la búsqueda de candidatos."""
    grouped: dict[str, list[str]] = {}
    for name in files:
        for signal, pattern in _SIGNAL_HINTS:
            if pattern.search(name):
                grouped.setdefault(signal, []).append(name)
    return [{"signal": s, "files": sorted(f)} for s, f in sorted(grouped.items())]


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _secret_problems(where: str, item: Any) -> list[str]:
    return [f"{where}: contiene un posible secreto ({f.kind}); elimínalo antes de registrar conocimiento"
            for text in _strings(item) for f in find_secrets(text)][:1]


# -- HARVEST ---------------------------------------------------------------------------------

def validate_candidates(candidates: Any, changed_files: list[str]) -> list[str]:
    """Candidatos trazables al diff. Una lista vacía es válida: no todo cambio genera conocimiento."""
    if not isinstance(candidates, list):
        return ["knowledge-candidates: debe ser una lista"]
    problems: list[str] = []
    seen: set[str] = set()
    changed = set(changed_files)
    for i, cand in enumerate(candidates):
        where = f"candidates[{i}]"
        if not isinstance(cand, dict):
            problems.append(f"{where}: debe ser un objeto")
            continue
        cid = str(cand.get("id", ""))
        if not _ID_RE.match(cid):
            problems.append(f"{where}.id: identificador inválido")
        elif cid in seen:
            problems.append(f"{where}.id: duplicado ({cid})")
        seen.add(cid)
        if cand.get("kind") not in KINDS:
            problems.append(f"{where}.kind: uno de {list(KINDS)}")
        for key, limit in (("title", 120), ("summary", 600)):
            text = str(cand.get(key, "")).strip()
            if not text or len(text) > limit:
                problems.append(f"{where}.{key}: obligatorio, máximo {limit} caracteres")
        files = cand.get("files")
        if not isinstance(files, list) or not files:
            problems.append(f"{where}.files: lista no vacía de ficheros del diff")
        else:
            problems += [f"{where}.files: {f} no está en el diff del run"
                         for f in files if not isinstance(f, str) or f not in changed]
        problems += _secret_problems(where, cand)
    return problems


# -- CLASSIFY ---------------------------------------------------------------------------------

def _safe_relative(target: str) -> bool:
    path = Path(target)
    return bool(target) and not path.is_absolute() and ".." not in path.parts


def validate_classification(items: Any, candidates: list[dict[str, Any]], existing_skills: set[str],
                            min_confidence: float = MIN_CONFIDENCE) -> list[str]:
    """Cada candidato se clasifica una vez; una skill exige reutilización probada y no duplicar otra existente."""
    if not isinstance(items, list):
        return ["knowledge-classification: debe ser una lista"]
    problems: list[str] = []
    wanted = {str(c.get("id")) for c in candidates}
    done: list[str] = []
    for i, item in enumerate(items):
        where = f"classification[{i}]"
        if not isinstance(item, dict):
            problems.append(f"{where}: debe ser un objeto")
            continue
        cid = str(item.get("candidate_id", ""))
        done.append(cid)
        if cid not in wanted:
            problems.append(f"{where}.candidate_id: {cid!r} no es un candidato")
        kind = item.get("type")
        target = str(item.get("target", "")).strip()
        if kind not in TYPES:
            problems.append(f"{where}.type: uno de {list(TYPES)}")
            continue
        if kind == "none":
            if not str(item.get("reason", "")).strip():
                problems.append(f"{where}: 'none' exige reason (por qué no merece conocimiento)")
        elif kind in DOC_TYPES:
            if not (target.startswith(WIKI_PREFIX) and len(target) > len(WIKI_PREFIX)) and not _safe_relative(target):
                problems.append(f"{where}.target: ruta relativa del repo o 'wiki:<página>'")
        else:
            problems += _skill_classification_problems(where, item, kind, target, existing_skills, min_confidence)
        problems += _secret_problems(where, item)
    problems += [f"{c}: sin clasificar" for c in sorted(wanted - set(done))]
    problems += [f"{c}: clasificado más de una vez" for c in sorted({d for d in done if done.count(d) > 1})]
    return problems


def _skill_classification_problems(where: str, item: dict[str, Any], kind: str, target: str,
                                   existing: set[str], min_confidence: float) -> list[str]:
    problems: list[str] = []
    if not _SKILL_NAME_RE.match(target):
        problems.append(f"{where}.target: nombre de skill en kebab-case")
    elif kind == "platform-skill" and not target.startswith("devkit-"):
        problems.append(f"{where}.target: una skill de plataforma lleva prefijo devkit-")
    reuse = item.get("reuse_evidence")
    if not isinstance(reuse, list) or not any(isinstance(e, str) and e.strip() for e in reuse):
        problems.append(f"{where}.reuse_evidence: indica dónde más se reutilizaría (no se crean skills de un solo uso)")
    confidence = item.get("confidence")
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool) or not 0 <= confidence <= 1:
        problems.append(f"{where}.confidence: número entre 0 y 1")
    elif confidence < min_confidence:
        problems.append(f"{where}.confidence: {confidence} < umbral {min_confidence}; clasifica como 'none' o difiere")
    if target in existing and item.get("action") != "extend":
        problems.append(f"{where}.target: la skill '{target}' ya existe; usa action='extend' o elige otro nombre")
    return problems


# -- DOC_SYNC ---------------------------------------------------------------------------------

def check_docs(work_dir: Path, items: list[dict[str, Any]], changed_files: list[str], patch_dir: Path) -> list[str]:
    """Las ediciones de doc del repo deben estar en el diff; las de wiki remota, como parche para aprobación."""
    problems: list[str] = []
    changed = set(changed_files)
    for item in items:
        if item.get("type") not in DOC_TYPES:
            continue
        target = str(item["target"])
        if target.startswith(WIKI_PREFIX):
            page = re.sub(r"[^A-Za-z0-9._-]+", "-", target[len(WIKI_PREFIX):]).strip("-")
            if not (Path(patch_dir) / f"{page}.md").is_file():
                problems.append(f"{target}: falta el parche docs-patch/{page}.md (la wiki no se edita sin aprobación)")
            continue
        if target not in changed:
            problems.append(f"{target}: la doc comprometida no está en el diff del run")
            continue
        file = Path(work_dir) / target
        if not file.is_file():
            problems.append(f"{target}: el fichero no existe en el worktree")
        elif file.suffix == ".md":
            problems += _broken_links(file, Path(work_dir))
    return problems


def _broken_links(file: Path, root: Path) -> list[str]:
    text = file.read_text(encoding="utf-8", errors="replace")
    out = []
    for link in _MD_LINK.findall(text):
        if re.match(r"^[a-z][a-z0-9+.-]*:", link) or link.startswith("#"):
            continue
        base = root if link.startswith("/") else file.parent
        if not (base / link.lstrip("/")).exists():
            out.append(f"{file.relative_to(root).as_posix()}: enlace roto a {link}")
    return out


# -- SKILL_DRAFT -------------------------------------------------------------------------------

def _frontmatter(text: str) -> dict[str, Any] | None:
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    try:
        data = yaml.safe_load(parts[1])
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def validate_skill_draft(skill_dir: Path, kind: str) -> list[str]:
    """Borrador conforme a la plantilla de skills; sin secretos ni rutas absolutas de usuario."""
    skill_dir = Path(skill_dir)
    path = skill_dir / "SKILL.md"
    if not path.is_file():
        return [f"{skill_dir.name}: falta SKILL.md"]
    text = path.read_text(encoding="utf-8")
    problems: list[str] = []
    meta = _frontmatter(text)
    if meta is None:
        return [f"{skill_dir.name}: frontmatter YAML inválido o ausente"]
    if meta.get("name") != skill_dir.name:
        problems.append(f"{skill_dir.name}: 'name' debe coincidir con el directorio")
    if kind == "platform-skill" and not skill_dir.name.startswith("devkit-"):
        problems.append(f"{skill_dir.name}: una skill de plataforma lleva prefijo devkit-")
    if len(str(meta.get("description", "")).strip()) < 20:
        problems.append(f"{skill_dir.name}: description demasiado corta")
    if not meta.get("triggers"):
        problems.append(f"{skill_dir.name}: triggers obligatorios")
    if not meta.get("non_triggers"):
        problems.append(f"{skill_dir.name}: non_triggers obligatorios")
    overview = skill_dir / "references" / "overview.md"
    if not overview.is_file() or "```mermaid" not in overview.read_text(encoding="utf-8"):
        problems.append(f"{skill_dir.name}: falta references/overview.md con diagrama Mermaid")
    problems += [f"{skill_dir.name}: falta la sección '{h}'" for h in REQUIRED_SKILL_HEADINGS if h not in text]
    if _ABSOLUTE_USER_PATH.search(text):
        problems.append(f"{skill_dir.name}: contiene rutas absolutas de usuario")
    for finding in find_secrets(text):
        problems.append(f"{skill_dir.name}: posible secreto ({finding.kind}) en línea {finding.line}")
    return problems


PROJECT_SKILLS_DIR = ".github/skills"


def project_skill_path(name: str) -> str:
    return f"{PROJECT_SKILLS_DIR}/{name}"


def install_project_skill(proposals_dir: Path, work_dir: Path, name: str) -> Path:
    """Copia el borrador validado a `.github/skills/<name>/` del worktree para que viaje en el MR."""
    source = Path(proposals_dir) / name
    problems = validate_skill_draft(source, "project-skill")
    if problems:
        raise ValidationError(problems)
    target = Path(work_dir) / project_skill_path(name)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    return target


def check_skill_drafts(proposals_dir: Path, items: list[dict[str, Any]], work_dir: Path | None = None,
                       changed: list[str] | None = None) -> list[str]:
    """Toda skill clasificada tiene su borrador validado; las de proyecto además están instaladas en el diff del run."""
    problems: list[str] = []
    changed_set = set(changed or [])
    for item in items:
        if item.get("type") not in SKILL_TYPES:
            continue
        name = str(item["target"])
        problems += validate_skill_draft(Path(proposals_dir) / name, str(item["type"]))
        if item["type"] != "project-skill" or work_dir is None:
            continue
        installed = project_skill_path(name)
        if not (Path(work_dir) / installed / "SKILL.md").is_file():
            problems.append(f"{name}: la project-skill no está instalada en {installed}/")
        elif not any(f == installed or f.startswith(installed + "/") for f in changed_set):
            problems.append(f"{name}: la project-skill instalada no figura en el diff del run")
    return problems


def content_hash(skill_dir: Path) -> str:
    sha = hashlib.sha256()
    for file in sorted(p for p in Path(skill_dir).rglob("*") if p.is_file()):
        sha.update(file.relative_to(skill_dir).as_posix().encode())
        sha.update(file.read_bytes())
    return "sha256:" + sha.hexdigest()


# -- PROMOCIÓN (tras el merge) ---------------------------------------------------------------------

def promotion_params_hash(name: str, skill_dir: Path) -> str:
    return digest({"skill": name, "content": content_hash(skill_dir)})


def promote_skill(proposals_dir: Path, out_dir: Path, name: str, provenance: dict[str, Any],
                  approval_granted: bool) -> Path:
    """Empaqueta una skill de plataforma con su procedencia; requiere merge verificado y aprobación humana."""
    if not approval_granted:
        raise PolicyViolation("la promoción de una skill de plataforma requiere aprobación humana (promote_skill)")
    source = Path(proposals_dir) / name
    problems = validate_skill_draft(source, "platform-skill")
    if problems:
        raise ValidationError(problems)
    target = Path(out_dir) / name
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    write_json(target / "provenance.json", {**provenance, "content_hash": content_hash(source),
                                            "schema_version": SCHEMA_VERSION})
    return target
