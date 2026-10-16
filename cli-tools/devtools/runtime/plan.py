from __future__ import annotations

import hashlib
import json
from typing import Any

from devtools.runtime import testcards

SCHEMA_VERSION = 2
RISK_LEVELS = ("low", "medium", "high")
TEST_TYPES = ("unit", "integration", "e2e", "smoke", "manual")
_REQUIRED_TEXT = ("summary", "rollback")


def plan_hash(plan: dict[str, Any]) -> str:
    """Hash canónico: lo que se aprueba es exactamente este contenido; cualquier cambio invalida la aprobación."""
    canonical = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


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


def validate_plan(plan: Any, acceptance_criteria: list[str], flows: dict[str, Any] | None = None) -> list[str]:
    """Matriz AC → cambio → test → riesgo completa. Devuelve los problemas (vacío = plan trazable)."""
    problems: list[str] = []
    if not isinstance(plan, dict):
        return ["el plan debe ser un objeto JSON"]
    if plan.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"schema_version: debe ser {SCHEMA_VERSION}")
    for key in _REQUIRED_TEXT:
        if not isinstance(plan.get(key), str) or not plan[key].strip():
            problems.append(f"{key}: obligatorio y no vacío")
    changes, tests, risks = (_items(plan, k, problems) for k in ("changes", "tests", "risks"))
    _ids(changes, "changes", problems)  # valida unicidad; los ids de cambios no se referencian después
    test_ids, risk_ids = _ids(tests, "tests", problems), _ids(risks, "risks", problems)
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
        for ac in _refs(test, "covers", where, ac_ids, problems):
            covered_by_test[ac].add(str(test.get("id")))
    for index, risk in enumerate(risks):
        where = f"risks[{index}]"
        if risk.get("level") not in RISK_LEVELS:
            problems.append(f"{where}.level: debe ser uno de {list(RISK_LEVELS)}")
        for key in ("description", "mitigation"):
            if not isinstance(risk.get(key), str) or not risk[key].strip():
                problems.append(f"{where}.{key}: obligatorio")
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
        lines += [f"### {change['id']}: {change.get('title', '')}", "",
                  f"- **Files affected**: {', '.join(f'`{f}`' for f in change['files'])}", ""]
    lines += ["## 4. Test Strategy", ""]
    lines += [f"- `{t['id']}` ({t['type']}): {t.get('title', '')}" for t in plan["tests"]]
    lines += ["", f"Smoke: {', '.join(map(str, plan['smoke']))}", "", "## 5. Risks", ""]
    lines += [f"- `{r['id']}` [{r['level']}] {r['description']} — mitigación: {r['mitigation']}" for r in plan["risks"]]
    lines += ["", "## 6. Rollback Plan", "", plan["rollback"], ""]
    cards_section = testcards.render_markdown(plan)
    return "\n".join(lines) + (("\n" + cards_section) if cards_section else "")
