"""Núcleo del área QA (Ola 5): plan de riesgo, trazabilidad, informe de ejecución, triage y regresión."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from devtools.runtime.errors import PolicyViolation, ValidationError
from devtools.runtime.redact import redact

SCHEMA_VERSION = 1
LAYERS = ("unit", "integration", "ui_component", "screenshot", "e2e")
CASE_STATUSES = ("passed", "failed", "skipped")
CLASSIFICATIONS = ("product_defect", "flaky_test", "environment", "invalid_test")
MAX_E2E_RATIO = 0.3  # los E2E se limitan a recorridos críticos
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")
_RISK_WORDS = re.compile(r"pago|auth|login|sesi[oó]n|permiso|dato|migra|seguridad|privacidad|offline|red\b", re.I)
_UI_WORDS = re.compile(r"pantalla|bot[oó]n|vista|formulario|ui\b|screen|button|layout|rotaci[oó]n", re.I)


def qa_dir(run_dir: Path) -> Path:
    path = Path(run_dir) / "qa"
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


# -- WP-07.2 / 07.3: plan de riesgo y selector de capa ------------------------------------

def select_layer(text: str, ui_touched: bool, critical: bool, approved: dict[str, str]) -> tuple[str, str]:
    """Capa mínima fiable cuyo framework ya está aprobado; nunca introduce uno nuevo."""
    wanted = ["e2e"] if critical else (["ui_component"] if ui_touched or _UI_WORDS.search(text) else [])
    for layer in [*wanted, "integration" if _RISK_WORDS.search(text) else "unit", "unit"]:
        if layer in approved:
            return layer, approved[layer]
    raise PolicyViolation("ningún framework de test aprobado para este caso: configura qa.approved_frameworks")


def _cases_from_cards(cards: list[dict[str, Any]], approved: dict[str, str],
                      units_by_ac: dict[str, list[str]]) -> list[dict[str, Any]]:
    cases = []
    for card in cards:
        layer = card["layer"]
        if layer not in approved:
            raise PolicyViolation(f"ficha {card['id']}: ningún framework aprobado para la capa {layer}")
        cases.append({"id": card["id"], "ac_refs": list(card["ac_refs"]), "title": str(card["title"])[:120],
                      "layer": layer, "framework": approved[layer], "critical": layer == "e2e",
                      "automation": card["automation"], "device": card["device"], "card": True,
                      "units": sorted({u for ac in card["ac_refs"] for u in units_by_ac.get(ac, [])})})
    return cases


def build_plan(acceptance: list[dict[str, str]], units: list[dict[str, Any]], approved: dict[str, str],
               ui_touched: bool, build_sha: str, cards: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Un caso por AC como mínimo; las fichas del plan de INIT son casos y los AC sin ficha se derivan.

    El riesgo sube con palabras sensibles y se justifica en el plan. `build_sha` es el hash del árbol
    probado: INT debe comprobar que no ha cambiado.
    """
    if not acceptance:
        raise ValidationError(["sin criterios de aceptación: no se puede planificar QA"])
    units_by_ac: dict[str, list[str]] = {}
    for unit in units:
        for ref in unit.get("ac_refs", []):
            units_by_ac.setdefault(str(ref), []).append(unit["id"])
    cases, risks = _cases_from_cards(cards or [], approved, units_by_ac), []
    carded = {ref for case in cases for ref in case["ac_refs"]}
    for ac in acceptance:
        ac_id, text = str(ac["id"]), str(ac.get("text", ""))
        risky = bool(_RISK_WORDS.search(text))
        if ac_id in carded:
            risks.append({"ac": ac_id, "level": "high" if risky else "normal", "why": "cubierto por fichas del plan"})
            continue
        layer, framework = select_layer(text, ui_touched, False, approved)
        cases.append({"id": f"TC-{ac_id}", "ac_refs": [ac_id], "title": text[:120], "layer": layer,
                      "framework": framework, "critical": risky, "units": units_by_ac.get(ac_id, [])})
        risks.append({"ac": ac_id, "level": "high" if risky else "normal",
                      "why": "toca datos, sesión, permisos o red" if risky else "comportamiento funcional estándar"})
    return {"schema_version": SCHEMA_VERSION, "build_sha": build_sha, "risks": risks, "cases": cases}


def validate_matrix(matrix: Any, ac_ids: list[str], approved: dict[str, str]) -> list[str]:
    """Todo AC con al menos un caso, capas y frameworks válidos, sin demasiado E2E."""
    if not isinstance(matrix, dict) or not isinstance(matrix.get("cases"), list) or not matrix["cases"]:
        return ["cases: debe ser una lista no vacía"]
    problems: list[str] = []
    seen: set[str] = set()
    covered: set[str] = set()
    for i, case in enumerate(matrix["cases"]):
        where = f"cases[{i}]"
        if not isinstance(case, dict):
            problems.append(f"{where}: debe ser un objeto")
            continue
        cid = case.get("id")
        if not isinstance(cid, str) or not _ID_RE.match(cid) or cid in seen:
            problems.append(f"{where}.id: obligatorio y único")
        else:
            seen.add(cid)
        if case.get("layer") not in LAYERS:
            problems.append(f"{where}.layer: uno de {list(LAYERS)}")
        elif approved and approved.get(case["layer"]) != case.get("framework"):
            problems.append(f"{where}.framework: '{case.get('framework')}' no está aprobado para {case['layer']}")
        refs = case.get("ac_refs")
        if not isinstance(refs, list) or not refs:
            problems.append(f"{where}.ac_refs: al menos un criterio")
        else:
            covered.update(str(r) for r in refs)
    problems += [f"{ac}: ningún caso lo cubre" for ac in ac_ids if ac not in covered]
    e2e = sum(1 for c in matrix["cases"] if isinstance(c, dict) and c.get("layer") == "e2e")
    if len(matrix["cases"]) >= 4 and e2e / len(matrix["cases"]) > MAX_E2E_RATIO:
        problems.append("demasiados casos E2E: limítalos a recorridos críticos")
    return problems


# -- WP-07.4/07.5/07.10: informe de ejecución -------------------------------------------------

_META = ("build_sha", "os", "device", "seed")


def validate_report(report: Any, matrix: dict[str, Any] | None = None) -> list[str]:
    if not isinstance(report, dict):
        return ["execution-report: debe ser un objeto"]
    problems = [f"{k}: obligatorio" for k in _META if not str(report.get(k, "")).strip()]
    cases = report.get("cases")
    if not isinstance(cases, list) or not cases:
        return problems + ["cases: debe ser una lista no vacía"]
    for i, case in enumerate(cases):
        where = f"cases[{i}]"
        if case.get("status") not in CASE_STATUSES:
            problems.append(f"{where}.status: uno de {list(CASE_STATUSES)}")
        if not case.get("case_id"):
            problems.append(f"{where}.case_id: obligatorio")
        if case.get("status") == "failed" and case.get("classification") not in CLASSIFICATIONS:
            problems.append(f"{where}: un fallo debe clasificarse ({list(CLASSIFICATIONS)})")
    if matrix is not None:
        done = {c.get("case_id") for c in cases}
        problems += [f"{c['id']}: no ejecutado" for c in matrix.get("cases", []) if c["id"] not in done]
    return problems


def pending_cases(matrix: dict[str, Any], previous: dict[str, Any] | None, build_sha: str) -> list[str]:
    """Casos por ejecutar: los ya hechos con el mismo SHA no se repiten."""
    done: set[str] = set()
    if previous and previous.get("build_sha") == build_sha:
        done = {c["case_id"] for c in previous.get("cases", []) if c.get("status") in ("passed", "failed")}
    return [c["id"] for c in matrix["cases"] if c["id"] not in done]


# -- WP-07.7: triage y flakiness --------------------------------------------------------------

_TRIAGE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("environment", re.compile(r"device (offline|not found)|emulator|adb: |no connected devices|simulator.*(unavailable|failed to boot)|"
                               r"timed out waiting for device|INSTALL_FAILED", re.I)),
    ("invalid_test", re.compile(r"no such element|selector|resource.?id.*not found|test compilation|cannot find symbol in test|"
                                r"nosuchelement|element not found", re.I)),
)


def classify_failure(log: str, attempts: list[str] | None = None) -> dict[str, str]:
    """`flaky_test` solo si hay resultados mixtos con la misma seed; un fallo consistente es defecto o entorno."""
    if attempts and "passed" in attempts and "failed" in attempts:
        return {"classification": "flaky_test", "reason": "resultado mixto con seed fija"}
    for name, pattern in _TRIAGE_RULES:
        match = pattern.search(log or "")
        if match:
            return {"classification": name, "reason": f"coincide con {name}: {match.group(0)[:50]!r}"}
    return {"classification": "product_defect", "reason": "fallo consistente sin causa de entorno ni de test"}


def triage_report(report: dict[str, Any]) -> dict[str, Any]:
    for case in report["cases"]:
        if case.get("status") == "failed" and case.get("classification") not in CLASSIFICATIONS:
            case.update(classify_failure(str(case.get("error", "")), list(case.get("attempt_results", []))))
    return report


def blocking_failures(report: dict[str, Any]) -> list[str]:
    """Los defectos de producto y los tests inválidos bloquean; flaky y entorno se registran sin ocultar el resto."""
    return [c["case_id"] for c in report["cases"]
            if c.get("status") == "failed" and c.get("classification") in ("product_defect", "invalid_test")]


# -- WP-07.8: defectos y propuesta de regresión ----------------------------------------------------

def assert_report_current(run_dir: Path, current_hash: str) -> None:
    """INT no debe integrar código distinto del que se probó: el informe se liga al hash del diff.

    Solo se exige cuando el informe usa un hash de contenido (`sha256:...`, de `qa tree-hash`).
    """
    path = Path(run_dir) / "qa" / "execution-report.json"
    if not path.is_file():
        return
    tested = str(read_json(path, "informe de QA").get("build_sha", ""))
    if tested.startswith("sha256:") and tested != current_hash:
        raise PolicyViolation(
            "el código cambió después de la QA (informe obsoleto): repite QA o aprueba saltarla desde DEV.READY")


def defect_markdown(case: dict[str, Any], report: dict[str, Any], run_id: str) -> str:
    steps = [f"{i}. `{cmd}`" for i, cmd in enumerate(case.get("commands", []), start=1)] or ["1. (sin comandos registrados)"]
    text = "\n".join([
        f"# Defecto: {case['case_id']}", "",
        f"- Run: `{run_id}` · build/SHA: `{report['build_sha']}`",
        f"- Entorno: {report['os']} · {report['device']} · seed `{report['seed']}`",
        f"- Clasificación: {case.get('classification')}", "", "## Pasos para reproducir", *steps, "",
        "## Resultado", str(case.get("error", ""))[:1500], "",
        "## Evidencias", *[f"- {a}" for a in case.get("artifacts", [])]])
    return redact(text + "\n")[0]


def propose_regression(matrix: dict[str, Any], report: dict[str, Any], existing: list[dict[str, Any]]) -> dict[str, Any]:
    """Casos verdes y no duplicados (misma capa y AC) frente a la regresión existente; marca recorridos críticos."""
    taken = {(e["layer"], tuple(sorted(e["ac_refs"]))) for e in existing}
    passed = {c["case_id"] for c in report["cases"] if c.get("status") == "passed"}
    proposed, duplicates = [], []
    for case in matrix["cases"]:
        key = (case["layer"], tuple(sorted(case["ac_refs"])))
        if case["id"] not in passed:
            continue
        (duplicates if key in taken else proposed).append(
            {"case_id": case["id"], "layer": case["layer"], "ac_refs": case["ac_refs"],
             "critical_journey": bool(case.get("critical"))})
    return {"schema_version": SCHEMA_VERSION, "build_sha": report["build_sha"], "proposed": proposed,
            "duplicates": duplicates}


def promote(suite_path: Path, proposal: dict[str, Any], case_ids: list[str], approval_granted: bool) -> list[str]:
    """Sin aprobación humana vigente nada entra en la suite de regresión."""
    if not approval_granted:
        raise PolicyViolation("la promoción a regresión requiere una aprobación humana vigente (promote_regression)")
    known = {p["case_id"]: p for p in proposal["proposed"]}
    unknown = [c for c in case_ids if c not in known]
    if unknown:
        raise ValidationError([f"{c}: no está en la propuesta" for c in unknown])
    existing = json.loads(suite_path.read_text(encoding="utf-8")) if suite_path.is_file() else []
    have = {(e["layer"], tuple(sorted(e["ac_refs"]))) for e in existing}
    added = []
    for cid in case_ids:
        item = known[cid]
        if (item["layer"], tuple(sorted(item["ac_refs"]))) not in have:
            existing.append({**item, "promoted_at_sha": proposal["build_sha"]})
            added.append(cid)
    write_json(suite_path, existing)
    return added
