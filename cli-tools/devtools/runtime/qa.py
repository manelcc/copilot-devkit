"""Núcleo del área QA (Ola 5): plan de riesgo, trazabilidad, informe de ejecución, triage y regresión."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from devtools.runtime import unitpolicy
from devtools.runtime.errors import DevkitRuntimeError, PolicyViolation, ValidationError
from devtools.runtime.redact import redact
from devtools.runtime.store import FileStateStore

SCHEMA_VERSION = 1
LAYERS = ("integration", "e2e")
CASE_STATUSES = ("passed", "failed", "pending_human", "skipped")
AUTOMATION_MODES = ("automated", "assisted", "manual")
CLASSIFICATIONS = ("product_defect", "flaky_test", "environment", "invalid_test")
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
    """Selecciona integración/E2E; los tests unitarios pertenecen exclusivamente a DEV."""
    wants_e2e = critical or ui_touched or bool(_UI_WORDS.search(text))
    wanted = ["e2e", "integration"] if wants_e2e else ["integration", "e2e"]
    for layer in wanted:
        if layer in approved:
            return layer, approved[layer]
    raise PolicyViolation(
        "ningún framework aprobado para integration/e2e; configura qa.approved_frameworks. "
        "Los tests unitarios y de componente se ejecutan en DEV")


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
                      "evidence": list(card.get("evidence", [])),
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
        layer, framework = select_layer(text, ui_touched, risky, approved)
        cases.append({"id": f"TC-{ac_id}", "ac_refs": [ac_id], "title": text[:120], "layer": layer,
                      "framework": framework, "critical": risky, "automation": "full",
                      "device": "any" if layer == "e2e" and ui_touched else "none",
                      "units": units_by_ac.get(ac_id, [])})
        risks.append({"ac": ac_id, "level": "high" if risky else "normal",
                      "why": "toca datos, sesión, permisos o red" if risky else "comportamiento funcional estándar"})
    return {"schema_version": SCHEMA_VERSION, "build_sha": build_sha, "risks": risks, "cases": cases}


def validate_matrix(matrix: Any, ac_ids: list[str], approved: dict[str, str]) -> list[str]:
    """Todo AC debe tener casos de integración/E2E con frameworks y modalidad válidos."""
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
        if case.get("automation") not in ("full", "assisted", "manual"):
            problems.append(f"{where}.automation: uno de ['full', 'assisted', 'manual']")
        refs = case.get("ac_refs")
        if not isinstance(refs, list) or not refs:
            problems.append(f"{where}.ac_refs: al menos un criterio")
        else:
            covered.update(str(r) for r in refs)
    problems += [f"{ac}: ningún caso lo cubre" for ac in ac_ids if ac not in covered]
    return problems


# -- WP-07.4/07.5/07.10: informe de ejecución -------------------------------------------------

_META = ("build_sha", "os", "device", "seed", "environment_id", "target_version", "producer", "runner_version")


def _validate_artifacts(case: dict[str, Any], where: str, evidence_root: Path | None) -> list[str]:
    problems: list[str] = []
    artifacts = case.get("artifacts")
    hashes = case.get("artifact_hashes")
    if not isinstance(artifacts, list) or not artifacts:
        return [f"{where}.artifacts: al menos una evidencia de ejecución obligatoria"]
    if not isinstance(hashes, dict):
        return [f"{where}.artifact_hashes: hash SHA-256 obligatorio por artefacto"]
    for artifact in artifacts:
        if not isinstance(artifact, str) or not artifact.strip():
            problems.append(f"{where}.artifacts: ruta inválida")
            continue
        expected = hashes.get(artifact)
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            problems.append(f"{where}.artifact_hashes: SHA-256 inválido o ausente para {artifact}")
            continue
        if evidence_root is None:
            problems.append(f"{where}: no se indicó el directorio raíz para validar evidencias")
            continue
        root = Path(evidence_root).resolve()
        path = (root / artifact).resolve()
        if not path.is_relative_to(root):
            problems.append(f"{where}.artifacts: ruta fuera del directorio de evidencias")
        elif not path.is_file():
            problems.append(f"{where}.artifacts: no existe {artifact}")
        else:
            try:
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as exc:
                problems.append(f"{where}.artifacts: no se pudo leer {artifact}: {exc}")
            else:
                if actual != expected:
                    problems.append(f"{where}.artifacts: hash incorrecto para {artifact}")
    return problems


def _unit_policy_state(run_dir: Path) -> Any:
    try:
        return FileStateStore(Path(run_dir).parent).load(Path(run_dir).name)
    except DevkitRuntimeError:
        return None  # sin estado legible se aplica el comportamiento conservador (required)


def _not_applicable_problems(state: Any, gate: Any) -> list[str]:
    snapshot = unitpolicy.effective(state)
    problems = []
    if not isinstance(gate, dict) or gate.get("status") != unitpolicy.NOT_APPLICABLE:
        problems.append("la política del run es unit_tests not_applicable pero DEV no registró ese estado")
    elif gate.get("policy_hash") != snapshot["policy_hash"] or gate.get("inputs_hash") != snapshot["policy_hash"]:
        problems.append("la evidencia unit_tests not_applicable no corresponde a la política congelada del run")
    if (state.gates.get(unitpolicy.GATE_ID) or {}).get("status") != unitpolicy.NOT_APPLICABLE:
        problems.append("el run no aceptó evidencia unit_tests not_applicable en DEV.GATES")
    return problems


def dev_unit_evidence_problems(run_dir: Path) -> list[str]:
    """Comprueba la evidencia unitaria de DEV según la política congelada del run.

    `required`: gate verde con el informe nativo conservado e íntegro. `not_applicable`: solo el registro
    autorizado por la política congelada, sin informe nativo.
    """
    state = _unit_policy_state(run_dir)
    if state is not None and state.repositories is not None:
        from .multirepo_gates import aggregate

        try:
            aggregate(FileStateStore(Path(run_dir).parent), state, "unit_tests")
        except (ValidationError, PolicyViolation) as exc:
            return [str(exc)]
        return []
    gate_path = Path(run_dir) / "artifacts" / "gates" / "unit_tests.json"
    if not gate_path.is_file():
        return ["falta la evidencia DEV.GATES unit_tests; QA no repite tests unitarios"]
    try:
        gate = json.loads(gate_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"no se pudo leer la evidencia unit_tests de DEV: {exc}"]
    if state is not None and unitpolicy.is_not_applicable(state):
        return _not_applicable_problems(state, gate)
    if not isinstance(gate, dict) or gate.get("status") != "passed":
        return ["la evidencia unit_tests de DEV no está en estado passed"]
    reports = gate.get("report_artifacts")
    if not isinstance(reports, list) or not reports:
        return ["DEV no conservó el informe nativo de unit_tests"]
    project_root = Path(run_dir).parents[2].resolve()
    problems = []
    for item in reports:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            problems.append("DEV report_artifacts: entrada inválida")
            continue
        path = (project_root / item["path"]).resolve()
        try:
            path.relative_to(project_root)
        except ValueError:
            problems.append("DEV report_artifacts: ruta fuera del proyecto")
            continue
        if not path.is_file():
            problems.append(f"falta el informe nativo DEV: {item['path']}")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != item.get("sha256"):
            problems.append(f"hash inválido del informe nativo DEV: {item['path']}")
    return problems


def validate_report(report: Any, matrix: dict[str, Any] | None = None,
                    evidence_root: Path | None = None,
                    approved_producers: set[str] | None = None) -> list[str]:
    if not isinstance(report, dict):
        return ["execution-report: debe ser un objeto"]
    problems = [f"{k}: obligatorio" for k in _META if not str(report.get(k, "")).strip()]
    producer = str(report.get("producer", ""))
    if approved_producers is not None and producer not in approved_producers:
        problems.append(f"producer: {producer!r} no está aprobado para QA")
    cases = report.get("cases")
    if not isinstance(cases, list) or not cases:
        return problems + ["cases: debe ser una lista no vacía"]
    seen: set[str] = set()
    for i, case in enumerate(cases):
        where = f"cases[{i}]"
        if not isinstance(case, dict):
            problems.append(f"{where}: debe ser un objeto")
            continue
        if case.get("status") not in CASE_STATUSES:
            problems.append(f"{where}.status: uno de {list(CASE_STATUSES)}")
        if not case.get("case_id"):
            problems.append(f"{where}.case_id: obligatorio")
        elif case["case_id"] in seen:
            problems.append(f"{where}.case_id: duplicado {case['case_id']}")
        else:
            seen.add(case["case_id"])
        if case.get("execution_mode") not in AUTOMATION_MODES:
            problems.append(f"{where}.execution_mode: uno de {list(AUTOMATION_MODES)}")
        if case.get("status") in ("pending_human", "skipped"):
            problems.append(f"{where}: el caso no se ejecutó; no puede cerrar QA")
        if case.get("status") in ("passed", "failed"):
            if not str(case.get("started_at", "")).strip() or not str(case.get("finished_at", "")).strip():
                problems.append(f"{where}: started_at y finished_at obligatorios")
            if case.get("execution_mode") == "manual":
                attestation = case.get("attestation")
                if not isinstance(attestation, dict) or not all(
                        str(attestation.get(k, "")).strip() for k in ("actor", "timestamp", "expected", "actual")):
                    problems.append(f"{where}.attestation: falta atestación humana estructurada")
            else:
                runner = case.get("runner")
                if not isinstance(runner, dict) or not all(
                        str(runner.get(k, "")).strip() for k in ("name", "version")):
                    problems.append(f"{where}.runner: falta identificación y versión del ejecutor")
                elif approved_producers is not None and runner.get("name") not in approved_producers:
                    problems.append(f"{where}.runner: {runner.get('name')!r} no está aprobado para QA")
            if case.get("execution_mode") == "assisted":
                actions = case.get("user_actions")
                if not str(case.get("human_participant", "")).strip() or not isinstance(actions, list) \
                        or not actions or any(not isinstance(action, dict) or action.get("outcome") != "confirmed"
                                              for action in actions):
                    problems.append(f"{where}: la intervención asistida requiere participante y acciones confirmadas")
            steps = case.get("steps")
            if not isinstance(steps, list) or not steps or any(
                    not isinstance(step, dict) or step.get("status") not in ("passed", "failed") for step in steps):
                problems.append(f"{where}.steps: resultado por paso obligatorio")
            problems.extend(_validate_artifacts(case, where, evidence_root))
        if case.get("status") == "failed" and case.get("classification") not in CLASSIFICATIONS:
            problems.append(f"{where}: un fallo debe clasificarse ({list(CLASSIFICATIONS)})")
    if matrix is not None:
        done = {c.get("case_id") for c in cases if isinstance(c, dict)}
        problems += [f"{c['id']}: no ejecutado" for c in matrix.get("cases", []) if c["id"] not in done]
        by_id = {c.get("case_id"): c for c in cases if isinstance(c, dict)}
        for planned in matrix.get("cases", []):
            result = by_id.get(planned.get("id"))
            if result and planned.get("automation") in ("full", "assisted", "manual"):
                wanted = {"full": "automated", "assisted": "assisted", "manual": "manual"}[planned["automation"]]
                if result.get("execution_mode") != wanted:
                    problems.append(f"{planned['id']}: modalidad {result.get('execution_mode')!r}, se esperaba {wanted!r}")
    return problems


def pending_cases(matrix: dict[str, Any], previous: dict[str, Any] | None, build_sha: str) -> list[str]:
    """Casos por ejecutar: los ya hechos con el mismo SHA no se repiten."""
    done: set[str] = set()
    if previous and previous.get("build_sha") == build_sha:
        done = {c["case_id"] for c in previous.get("cases", []) if c.get("status") == "passed"}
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
    """Todo caso fallido bloquea: flaky/entorno requieren resolución, no se pueden contar como QA verde."""
    return [c["case_id"] for c in report["cases"] if c.get("status") != "passed"]


# -- WP-07.8: defectos y propuesta de regresión ----------------------------------------------------

def assert_report_current(run_dir: Path, current_hash: str) -> None:
    """INT no debe integrar código distinto del que se probó: el informe se liga al hash del diff.

    Solo se exige cuando el informe usa un hash de contenido (`sha256:...`, de `qa tree-hash`).
    """
    path = Path(run_dir) / "qa" / "execution-report.json"
    if not path.is_file():
        return
    tested = str(read_json(path, "informe de QA").get("build_sha", ""))
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", tested):
        raise PolicyViolation("el informe QA no está ligado a un hash verificable; vuelve a ejecutar QA")
    if tested != current_hash:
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
