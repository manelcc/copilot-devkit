from __future__ import annotations

import hashlib
import json
from typing import Any

from devtools.runtime import manualguide, testcards
from devtools.runtime.errors import ValidationError
from devtools.runtime.manualguide import (
    LEGACY_SCHEMA_VERSION,
    check_language,
    require_text,
    validate_legacy_step,
    validate_tutorial,
    validate_tutorial_appendices,
    validate_tutorial_overview,
    validate_xcode_project_actions,
)

render_manual_implementation_plan = manualguide.render_manual_implementation_plan

SCHEMA_VERSION = 3
RISK_LEVELS = ("low", "medium", "high")
TEST_TYPES = ("unit", "integration", "e2e", "smoke", "manual")
_REQUIRED_TEXT = ("summary", "rollback")
EFFECTIVE_CARDS = "_devkit_effective_test_cards"


def plan_hash(plan: dict[str, Any]) -> str:
    """Hash canónico: lo que se aprueba es exactamente este contenido; cualquier cambio invalida la aprobación."""
    canonical = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


def freeze_test_cards(plan: dict[str, Any], flows: dict[str, Any]) -> dict[str, Any]:
    """Incluye en la revisión aprobada los pasos efectivos de los flujos referenciados."""
    if EFFECTIVE_CARDS in plan:
        raise ValidationError([f"{EFFECTIVE_CARDS}: campo reservado para la revisión aprobada"])
    cards = plan.get("test_cards")
    if not isinstance(cards, list) or not any(
        isinstance(card, dict) and isinstance(card.get("steps"), list)
        and any(isinstance(step, dict) and step.get("kind") == "use" for step in card["steps"])
        for card in cards
    ):
        return plan
    try:
        expanded = testcards.expand_cards(cards, flows)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError([f"no se pueden congelar los flujos de las fichas: {exc}"]) from exc
    return {**plan, EFFECTIVE_CARDS: expanded}


def _items(plan: dict[str, Any], key: str, problems: list[str]) -> list[dict[str, Any]]:
    value = plan.get(key)
    if not isinstance(value, list) or not value:
        problems.append(f"{key}: lista obligatoria y no vacía")
        return []
    clean = [v for v in value if isinstance(v, dict)]
    if len(clean) != len(value):
        problems.append(f"{key}: todos los elementos deben ser objetos")
    return clean


def _ids(items: list[dict[str, Any]], key: str, problems: list[str]) -> set[str]:
    seen: set[str] = set()
    for index, item in enumerate(items):
        ident = item.get("id")
        if not isinstance(ident, str) or not ident.strip():
            problems.append(f"{key}[{index}].id: obligatorio")
        elif ident in seen:
            problems.append(f"{key}: id duplicado {ident!r}")
        else:
            seen.add(ident)
    return seen


def _refs(item: dict[str, Any], field: str, where: str, valid: set[str], problems: list[str]) -> list[str]:
    refs = item.get(field)
    if not isinstance(refs, list) or not refs or not all(isinstance(r, str) for r in refs):
        problems.append(f"{where}.{field}: lista no vacía de ids")
        return []
    unknown = sorted(set(refs) - valid)
    if unknown:
        problems.append(f"{where}.{field}: referencias inexistentes {unknown}")
    return [r for r in refs if r in valid]


def _validate_optional_tutorial(plan: dict[str, Any], steps: list[dict[str, Any]], problems: list[str]) -> bool:
    has_tutorial = (
        "tutorial_overview" in plan or "tutorial_appendices" in plan
        or any("tutorial" in step for step in steps)
    )
    if has_tutorial:
        validate_tutorial_overview(plan, problems)
        validate_tutorial_appendices(plan, problems)
    return has_tutorial


def validate_plan(plan: Any, acceptance_criteria: list[str], flows: dict[str, Any] | None = None,
                  *, allow_legacy: bool = False) -> list[str]:
    """Matriz AC → cambio → test → riesgo completa. Devuelve los problemas (vacío = plan trazable)."""
    problems: list[str] = []
    if not isinstance(plan, dict):
        return ["el plan debe ser un objeto JSON"]
    if EFFECTIVE_CARDS in plan:
        problems.append(f"{EFFECTIVE_CARDS}: campo reservado para la revisión aprobada")
    legacy = plan.get("schema_version") == LEGACY_SCHEMA_VERSION
    if plan.get("schema_version") != SCHEMA_VERSION and not (legacy and allow_legacy):
        problems.append(f"schema_version: debe ser {SCHEMA_VERSION}")
    for key in _REQUIRED_TEXT:
        if not isinstance(plan.get(key), str) or not plan[key].strip():
            problems.append(f"{key}: obligatorio y no vacío")
    changes, tests, risks = (_items(plan, k, problems) for k in ("changes", "tests", "risks"))
    change_ids = _ids(changes, "changes", problems)
    test_ids, risk_ids = _ids(tests, "tests", problems), _ids(risks, "risks", problems)
    implementation_steps = ([] if legacy and "implementation_steps" not in plan
                            else _items(plan, "implementation_steps", problems))
    has_tutorial = not legacy and _validate_optional_tutorial(plan, implementation_steps, problems)
    implementation_ids = _ids(implementation_steps, "implementation_steps", problems)
    ac_ids = set(acceptance_criteria)

    covered_by_change: dict[str, set[str]] = {ac: set() for ac in ac_ids}
    covered_by_test: dict[str, set[str]] = {ac: set() for ac in ac_ids}
    for index, change in enumerate(changes):
        where = f"changes[{index}]"
        if not isinstance(change.get("files"), list) or not change["files"]:
            problems.append(f"{where}.files: lista no vacía de rutas")
        for ac in _refs(change, "acceptance_criteria", where, ac_ids, problems):
            covered_by_change[ac].add(str(change.get("id")))
        _refs(change, "tests", where, test_ids, problems)
        _refs(change, "risks", where, risk_ids, problems)
    for index, test in enumerate(tests):
        where = f"tests[{index}]"
        if test.get("type") not in TEST_TYPES:
            problems.append(f"{where}.type: debe ser uno de {list(TEST_TYPES)}")
        if not legacy:
            require_text(test, "title", where, problems)
        for ac in _refs(test, "covers", where, ac_ids, problems):
            covered_by_test[ac].add(str(test.get("id")))
    for index, risk in enumerate(risks):
        where = f"risks[{index}]"
        if risk.get("level") not in RISK_LEVELS:
            problems.append(f"{where}.level: debe ser uno de {list(RISK_LEVELS)}")
        for key in ("description", "mitigation"):
            if not isinstance(risk.get(key), str) or not risk[key].strip():
                problems.append(f"{where}.{key}: obligatorio")
    previous_steps: set[str] = set()
    for index, step in enumerate(implementation_steps):
        where = f"implementation_steps[{index}]"
        change_id = step.get("change_id")
        if not isinstance(change_id, str) or change_id not in change_ids:
            problems.append(f"{where}.change_id: debe referenciar un cambio existente")
        for key in ("title", "file", "target", "rationale", "pattern"):
            require_text(step, key, where, problems)
        if legacy:
            validate_legacy_step(step, where, problems)
        else:
            for key in ("instructions", "declarations", "functions"):
                if key in step:
                    problems.append(f"{where}.{key}: en v3 usa tutorial.actions para evitar contenido duplicado")
            if has_tutorial:
                validate_tutorial(step, where, problems)
        if step.get("operation") not in ("create", "modify"):
            problems.append(f"{where}.operation: debe ser create o modify")
        check_language(step.get("code_language", ""), f"{where}.code_language", problems)
        change = next((item for item in changes if item.get("id") == change_id), None)
        if change and isinstance(step.get("file"), str):
            change_files = change.get("files")
            if isinstance(change_files, list) and step["file"] not in change_files:
                problems.append(f"{where}.file: debe aparecer en files del cambio {change_id}")
        references = step.get("test_refs")
        if (not isinstance(references, list) or not references
                or not all(isinstance(reference, str) for reference in references)):
            problems.append(f"{where}.test_refs: lista no vacía de ids de tests")
        else:
            unknown = sorted(set(references) - test_ids)
            if unknown:
                problems.append(f"{where}.test_refs: referencias inexistentes {unknown}")
        dependencies = step.get("depends_on", [])
        if not isinstance(dependencies, list) or not all(isinstance(dep, str) for dep in dependencies):
            problems.append(f"{where}.depends_on: debe ser una lista de ids de pasos")
        else:
            unknown = sorted(set(dependencies) - previous_steps)
            if unknown:
                problems.append(f"{where}.depends_on: deben referenciar pasos anteriores {unknown}")
        previous_steps.add(str(step.get("id")))
    if implementation_steps and not implementation_ids:
        problems.append("implementation_steps: debe contener al menos un paso")
    if not legacy:
        covered_changes = {step.get("change_id") for step in implementation_steps if isinstance(step.get("change_id"), str)}
        for change_id in sorted(change_ids - covered_changes):
            problems.append(f"{change_id}: ningún paso de implementación lo desarrolla")
        validate_xcode_project_actions(plan, problems)
    for ac in sorted(ac_ids):
        if not covered_by_change[ac]:
            problems.append(f"{ac}: ningún cambio lo implementa")
        if not covered_by_test[ac]:
            problems.append(f"{ac}: ningún test lo cubre")
    problems.extend(testcards.validate_cards(plan.get("test_cards"), ac_ids, flows))
    smoke = plan.get("smoke")
    if not isinstance(smoke, list) or not smoke:
        problems.append("smoke: al menos un test crítico")
    else:
        unknown = sorted(set(map(str, smoke)) - test_ids)
        if unknown:
            problems.append(f"smoke: referencias inexistentes {unknown}")
    return problems


def render_markdown(plan: dict[str, Any], work_item: dict[str, Any]) -> str:
    """Plan legible por el revisor, con la misma estructura que `docs/plan-implementation/_TEMPLATE`."""
    lines = [f"# Implementation Plan — US-{work_item.get('id', '?')}", "",
             f"> {work_item.get('title', '')}", "", "## 1. Scope Summary", "", plan["summary"], "",
             "## 2. Matriz AC → cambio → test → riesgo", "",
             "| AC | Cambios | Tests | Riesgos |", "|---|---|---|---|"]
    for criterion in work_item.get("acceptance_criteria", []):
        ac = criterion["id"]
        changes = [c for c in plan["changes"] if ac in c.get("acceptance_criteria", [])]
        tests = sorted({t for c in changes for t in c.get("tests", [])}
                       | {t["id"] for t in plan["tests"] if ac in t.get("covers", [])})
        risks = sorted({r for c in changes for r in c.get("risks", [])})
        lines.append(f"| {ac}: {criterion['text']} | {', '.join(c['id'] for c in changes)} | "
                     f"{', '.join(tests)} | {', '.join(risks) or '-'} |")
    lines += ["", "## 3. Implementation Steps", ""]
    for change in plan["changes"]:
        lines += [f"### {change['id']}: {change.get('title', '')}", ""]
        if change.get("repo_id"):
            lines.append(f"- **Repository**: `{change['repo_id']}`")
        lines += [f"- **Files affected**: {', '.join(f'`{f}`' for f in change['files'])}", ""]
    lines += ["## 4. Test Strategy", ""]
    lines += [f"- `{t['id']}` ({t['type']}): {t.get('title', '')}" for t in plan["tests"]]
    lines += ["", f"Smoke: {', '.join(map(str, plan['smoke']))}", "", "## 5. Risks", ""]
    lines += [f"- `{r['id']}` [{r['level']}] {r['description']} — mitigación: {r['mitigation']}" for r in plan["risks"]]
    lines += ["", "## 6. Rollback Plan", "", plan["rollback"], ""]
    cards_section = testcards.render_markdown(plan)
    return "\n".join(lines) + (("\n" + cards_section) if cards_section else "")


def render_review_documents(plan: dict[str, Any], work_item: dict[str, Any],
                            flows: dict[str, Any]) -> dict[str, str]:
    documents = {}
    if plan.get("schema_version") == LEGACY_SCHEMA_VERSION or "tutorial_overview" in plan:
        documents["manual_guide"] = render_manual_implementation_plan(plan, work_item)
    documents["implementation_plan"] = render_markdown(plan, work_item)
    documents["test_plan"] = testcards.render_test_plan(plan, work_item, flows)
    return documents
