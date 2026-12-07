"""Fichas de prueba del plan (INIT): ejecutables en QA y reutilizables como regresión.

Una ficha es un caso trazable a AC con pasos declarativos. Los pasos `user_action` describen la
interacción manual (p. ej. acercar una tarjeta NFC) junto con la señal que confirma que ocurrió.
"""
from __future__ import annotations

import json
import re
from typing import Any

# `unit` no es una capa de ficha: los tests unitarios son el gate de calidad de DEV.
LAYERS = ("integration", "e2e")
AUTOMATION = ("full", "assisted", "manual")
# `any`: emulador o dispositivo físico, se elige al ejecutar.
DEVICES = ("none", "any", "emulator", "physical")
STEP_KINDS = ("action", "assert", "user_action", "use", "http_request", "http_assert")
MAX_FLOW_DEPTH = 3
INPUT_ACTIONS = ("tap", "swipe", "text", "keyevent")
ACTIONS = ("launch", "tap", "swipe", "text", "keyevent", "layout", "wait", "capture")
ASSERTS = ("layout_contains", "layout_absent", "logcat_contains", "logcat_absent", "screen_matches")
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
HTTP_ASSERTS = ("status", "json_present", "json_absent", "json_equals")
EVIDENCE = ("logcat", "screenshot", "layout", "trace")
SIGNAL_SOURCES = ("logcat", "layout")
MAX_USER_ACTION_TIMEOUT_S = 600
MAX_HTTP_TIMEOUT_S = 60
_ENV_REFERENCE = re.compile(r"env:[A-Za-z_][A-Za-z0-9_]*")


def _text(item: dict[str, Any], key: str, where: str, problems: list[str]) -> None:
    if not isinstance(item.get(key), str) or not item[key].strip():
        problems.append(f"{where}.{key}: obligatorio")


def _check_step(step: Any, where: str, problems: list[str], flows: dict[str, Any] | None = None) -> str | None:
    if not isinstance(step, dict):
        problems.append(f"{where}: debe ser un objeto")
        return None
    kind = step.get("kind")
    if "description" in step and not isinstance(step["description"], str):
        problems.append(f"{where}.description: debe ser texto")
    if kind not in STEP_KINDS:
        problems.append(f"{where}.kind: debe ser uno de {list(STEP_KINDS)}")
    elif kind == "action" and step.get("do") not in ACTIONS:
        problems.append(f"{where}.do: debe ser uno de {list(ACTIONS)}")
    elif kind == "action" and step["do"] in INPUT_ACTIONS and not step.get("args"):
        problems.append(f"{where}.args: '{step['do']}' necesita argumentos (coordenadas, texto o tecla)")
    elif kind == "action" and step["do"] in INPUT_ACTIONS and not str(step.get("description", "")).strip():
        problems.append(f"{where}.description: di qué se toca o escribe (p. ej. 'Pulsar Reservar')")
    elif kind == "use":
        if not isinstance(step.get("flow"), str) or not step["flow"].strip():
            problems.append(f"{where}.flow: id del flujo reutilizable")
        if not isinstance(step.get("params", {}), dict):
            problems.append(f"{where}.params: objeto nombre → valor")
    elif kind == "assert":
        if step.get("check") not in ASSERTS:
            problems.append(f"{where}.check: debe ser uno de {list(ASSERTS)}")
        _text(step, "expect", where, problems)
    elif kind == "http_request":
        if step.get("method") not in HTTP_METHODS:
            problems.append(f"{where}.method: debe ser uno de {list(HTTP_METHODS)}")
        path = step.get("path")
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") \
                or any(ord(char) < 32 for char in path) or "#" in path:
            problems.append(f"{where}.path: ruta HTTP relativa que empiece por /, sin fragmento")
        headers = step.get("headers", {})
        if not isinstance(headers, dict) or any(
                not isinstance(key, str) or not key.strip()
                or not all(char.isalnum() or char in "!#$%&'*+-.^_`|~" for char in key)
                or not isinstance(value, str)
                or "\r" in value or "\n" in value for key, value in headers.items()):
            problems.append(f"{where}.headers: objeto de nombres y valores de cabecera de texto")
        timeout = step.get("timeout_s", 15)
        if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= MAX_HTTP_TIMEOUT_S:
            problems.append(f"{where}.timeout_s: entero entre 1 y {MAX_HTTP_TIMEOUT_S}")
        if "json" in step:
            try:
                json.dumps(step["json"], allow_nan=False)
            except (TypeError, ValueError):
                problems.append(f"{where}.json: debe ser un valor JSON")
        if "auth" in step:
            auth = step["auth"]
            if not isinstance(auth, dict) or auth.get("scheme") != "hmac-sha256-v1":
                problems.append(f"{where}.auth: admite únicamente scheme hmac-sha256-v1")
            elif any(not isinstance(auth.get(key), str) or not _ENV_REFERENCE.fullmatch(auth[key])
                     for key in ("service_id", "key_id", "secret")):
                problems.append(f"{where}.auth: service_id, key_id y secret deben referenciar env:NOMBRE")
    elif kind == "http_assert":
        check = step.get("check")
        if check not in HTTP_ASSERTS:
            problems.append(f"{where}.check: debe ser uno de {list(HTTP_ASSERTS)}")
        if check == "status":
            expected = step.get("expect")
            if not isinstance(expected, int) or isinstance(expected, bool) or not 100 <= expected <= 599:
                problems.append(f"{where}.expect: status HTTP entre 100 y 599")
        elif check in ("json_present", "json_absent", "json_equals"):
            path = step.get("path")
            if not isinstance(path, (str, list)) or not path \
                    or (isinstance(path, str) and any(not part for part in path.split("."))) \
                    or (isinstance(path, list) and not all(
                        isinstance(part, (str, int)) and not isinstance(part, bool) for part in path)):
                problems.append(f"{where}.path: ruta JSON no vacía")
            if check == "json_equals" and "expect" not in step:
                problems.append(f"{where}.expect: obligatorio (admite null, 0 y false)")
            elif check == "json_equals":
                try:
                    json.dumps(step["expect"], allow_nan=False)
                except (TypeError, ValueError):
                    problems.append(f"{where}.expect: debe ser un valor JSON")
    elif kind == "user_action":
        _text(step, "instruction", where, problems)
        timeout = step.get("timeout_s")
        if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= MAX_USER_ACTION_TIMEOUT_S:
            problems.append(f"{where}.timeout_s: entero entre 1 y {MAX_USER_ACTION_TIMEOUT_S}")
        signal = step.get("signal")
        if not isinstance(signal, dict) or signal.get("source") not in SIGNAL_SOURCES \
                or not isinstance(signal.get("pattern"), str) or not signal["pattern"].strip():
            problems.append(f"{where}.signal: requiere source ({list(SIGNAL_SOURCES)}) y pattern")
    if kind == "use" and flows is not None and isinstance(step.get("flow"), str):
        flow = flows.get(step["flow"])
        if flow is None:
            problems.append(f"{where}.flow: el flujo {step['flow']!r} no existe en el catálogo (.devkit/testcards/flows)")
        else:
            missing = sorted(set(flow.get("params", [])) - set(step.get("params") or {}))
            if missing:
                problems.append(f"{where}.params: faltan {missing} para el flujo {step['flow']!r}")
    return kind if isinstance(kind, str) else None


def _check_card(card: dict[str, Any], index: int, ac_ids: set[str], problems: list[str],
                flows: dict[str, Any] | None = None) -> None:
    where = f"test_cards[{index}]"
    _text(card, "title", where, problems)
    if card.get("layer") == "unit":
        problems.append(f"{where}.layer: los tests unitarios no son fichas (los cubre el gate de DEV)")
    for key, options in (("layer", LAYERS), ("automation", AUTOMATION), ("device", DEVICES)):
        if card.get(key) not in options:
            problems.append(f"{where}.{key}: debe ser uno de {list(options)}")
    refs = card.get("ac_refs")
    if not isinstance(refs, list) or not refs or not all(isinstance(r, str) for r in refs):
        problems.append(f"{where}.ac_refs: lista no vacía de ids")
    elif set(refs) - ac_ids:
        problems.append(f"{where}.ac_refs: referencias inexistentes {sorted(set(refs) - ac_ids)}")
    pre = card.get("preconditions", [])
    if not isinstance(pre, list) or not all(isinstance(r, str) for r in pre):
        problems.append(f"{where}.preconditions: lista de textos")
    steps = card.get("steps")
    if not isinstance(steps, list) or not steps:
        problems.append(f"{where}.steps: lista obligatoria y no vacía")
        steps = []
    expanded_steps = steps
    kinds = [_check_step(step, f"{where}.steps[{n}]", problems, flows) for n, step in enumerate(steps)]
    if "use" in kinds and flows is not None:
        try:
            expanded_steps = _expand_steps(steps, flows, 0, ())
            for n, step in enumerate(expanded_steps):
                _check_step(step, f"{where}.expanded_steps[{n}]", problems)
            kinds = [step.get("kind") for step in expanded_steps]
        except (ValueError, KeyError, TypeError) as exc:
            problems.append(f"{where}.steps: {exc}")
    if "assert" not in kinds and steps:
        if "http_assert" not in kinds:
            problems.append(f"{where}.steps: al menos una aserción")
    http_kinds = {"http_request", "http_assert"}
    has_http = bool(set(kinds) & http_kinds)
    if has_http:
        if any(kind not in http_kinds for kind in kinds):
            problems.append(f"{where}.steps: las fichas HTTP no pueden mezclar pasos de dispositivo")
        if card.get("device") != "none":
            problems.append(f"{where}.device: las fichas HTTP backend deben declarar none")
        if card.get("automation") != "full":
            problems.append(f"{where}.automation: las fichas HTTP requieren full")
        has_response = False
        for step_index, step in enumerate(expanded_steps):
            kind = step.get("kind") if isinstance(step, dict) else None
            if kind == "http_request":
                has_response = True
            elif kind == "http_assert" and not has_response:
                problems.append(f"{where}.steps[{step_index}]: http_assert requiere una petición HTTP previa")
    has_user = "user_action" in kinds
    if card.get("automation") == "full" and has_user:
        problems.append(f"{where}: una ficha 'full' no puede tener pasos user_action (usa 'assisted')")
    if card.get("automation") == "assisted" and not has_user:
        problems.append(f"{where}: una ficha 'assisted' requiere al menos un paso user_action")
    if card.get("automation") in ("full", "assisted") and card.get("device") == "none" \
            and card.get("layer") == "e2e" and not has_http:
        problems.append(f"{where}.device: las fichas E2E requieren any, emulator o physical")
    requires = card.get("requires", [])
    if not isinstance(requires, list) or not all(isinstance(r, str) for r in requires):
        problems.append(f"{where}.requires: lista de capacidades")
    evidence = card.get("evidence", [])
    if not isinstance(evidence, list) or not set(evidence) <= set(EVIDENCE):
        problems.append(f"{where}.evidence: valores válidos {list(EVIDENCE)}")
    if "regression_candidate" in card and not isinstance(card["regression_candidate"], bool):
        problems.append(f"{where}.regression_candidate: booleano")


def validate_cards(cards: Any, ac_ids: set[str], flows: dict[str, Any] | None = None) -> list[str]:
    """Problemas de las fichas (vacío = válidas). Sin fichas no hay problemas: el bloque es opcional."""
    if cards is None:
        return []
    if not isinstance(cards, list) or not cards or not all(isinstance(c, dict) for c in cards):
        return ["test_cards: lista no vacía de objetos"]
    problems: list[str] = []
    seen: set[str] = set()
    for index, card in enumerate(cards):
        ident = card.get("id")
        if not isinstance(ident, str) or not ident.strip():
            problems.append(f"test_cards[{index}].id: obligatorio")
        elif ident in seen:
            problems.append(f"test_cards: id duplicado {ident!r}")
        else:
            seen.add(ident)
        _check_card(card, index, ac_ids, problems, flows)
    return problems


def validate_flow(flow: Any, flows: dict[str, Any] | None = None) -> list[str]:
    """Problemas de un flujo reutilizable (login, crear reserva…): id, params declarados y pasos válidos."""
    if not isinstance(flow, dict):
        return ["el flujo debe ser un objeto JSON"]
    problems: list[str] = []
    for key in ("id", "title"):
        if not isinstance(flow.get(key), str) or not flow[key].strip():
            problems.append(f"flow.{key}: obligatorio")
    params = flow.get("params", [])
    if not isinstance(params, list) or not all(isinstance(p, str) and p for p in params):
        problems.append("flow.params: lista de nombres")
    steps = flow.get("steps")
    if not isinstance(steps, list) or not steps:
        return problems + ["flow.steps: lista obligatoria y no vacía"]
    for n, step in enumerate(steps):
        _check_step(step, f"flow.steps[{n}]", problems, flows)
    return problems


def _substitute(value: Any, params: dict[str, Any]) -> Any:
    if isinstance(value, str):
        for name, replacement in params.items():
            value = value.replace("{{" + name + "}}", str(replacement))
        return value
    if isinstance(value, list):
        return [_substitute(v, params) for v in value]
    if isinstance(value, dict):
        return {k: _substitute(v, params) for k, v in value.items()}
    return value


def _expand_steps(steps: list[dict[str, Any]], flows: dict[str, Any], depth: int, trail: tuple[str, ...]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for step in steps:
        if step.get("kind") != "use":
            out.append(step)
            continue
        name = step["flow"]
        if name in trail or depth >= MAX_FLOW_DEPTH:
            raise ValueError(f"flujo recursivo o demasiado anidado: {' → '.join(trail + (name,))}")
        flow = flows.get(name)
        if flow is None:
            raise ValueError(f"el flujo {name!r} no existe en el catálogo")
        params = step.get("params") or {}
        inner = _expand_steps(_substitute(flow["steps"], params), flows, depth + 1, trail + (name,))
        out += [{**item, "flow": item.get("flow", name)} for item in inner]
    return out


def expand_cards(cards: list[dict[str, Any]], flows: dict[str, Any]) -> list[dict[str, Any]]:
    """Sustituye cada paso `use` por los pasos del flujo (con params aplicados); cada paso conserva su `flow`."""
    expanded = []
    for card in cards:
        if any(s.get("kind") == "use" for s in card["steps"]):
            card = {**card, "steps": _expand_steps(card["steps"], flows, 0, ())}
        expanded.append(card)
    return expanded


def qa_policy(plan: dict[str, Any]) -> dict[str, Any]:
    """QA es obligatoria si hay fichas; manual/assisted no se pueden omitir por no ser automáticas."""
    cards = [c for c in plan.get("test_cards") or [] if isinstance(c, dict)]
    counts = {mode: sum(1 for c in cards if c.get("automation") == mode) for mode in AUTOMATION}
    return {"required": bool(cards), "cards": len(cards), **counts}


def render_markdown(plan: dict[str, Any]) -> str:
    """Resumen de fichas para el plan de implementación; el detalle vive en `test-plan.md`."""
    cards = [c for c in plan.get("test_cards") or [] if isinstance(c, dict)]
    if not cards:
        return ""
    policy = qa_policy(plan)
    lines = ["## 7. Plan de pruebas (resumen)", "",
             f"QA {'obligatoria' if policy['required'] else 'diferible'}: "
             f"{policy['full']} full, {policy['assisted']} assisted, {policy['manual']} manual. "
             "Flujo paso a paso de cada ficha en `test-plan.md`. Los tests unitarios los cubre el gate de DEV.", "",
             "| Ficha | AC | Capa | Automatización | Dispositivo | Regresión |", "|---|---|---|---|---|---|"]
    for card in cards:
        lines.append(f"| `{card['id']}` {card['title']} | {', '.join(card['ac_refs'])} | {card['layer']} | "
                     f"{card['automation']} | {card['device']} | {'sí' if card.get('regression_candidate') else 'no'} |")
    return "\n".join(lines) + "\n"


def _describe_step(step: dict[str, Any]) -> str:
    kind = step["kind"]
    if kind == "http_request":
        return f"Enviar `{step['method']} {step['path']}` (timeout {step.get('timeout_s', 15)} s)"
    if kind == "http_assert":
        path = f" en `{step['path']}`" if "path" in step else ""
        expected = f" → `{step['expect']}`" if "expect" in step else ""
        return f"Verificar respuesta HTTP `{step['check']}`{path}{expected}"
    if kind == "use":
        params = ", ".join(f"{k}={v}" for k, v in (step.get("params") or {}).items())
        return f"Flujo reutilizable `{step['flow']}`" + (f" ({params})" if params else "")
    if kind == "action":
        args = " ".join(str(a) for a in step.get("args", []))
        command = f"{step['do']} {args}".strip()
        return f"{step['description']} (`{command}`)" if step.get("description") else f"`{command}`"
    if kind == "assert":
        return f"{step.get('description') or 'Verificar'}: `{step['check']}` → `{step['expect']}`"
    return (f"**Acción de la persona:** {step['instruction']} "
            f"(espera {step['timeout_s']} s; señal {step['signal']['source']}: `{step['signal']['pattern']}`)")


def _describe_test(test: dict[str, Any], *, include_coverage: bool = True) -> str:
    text = f"`{test['id']}`"
    if test.get("title"):
        text += f" — {test['title']}"
    if test.get("type"):
        text += f" ({test['type']})"
    if include_coverage and test.get("covers"):
        text += f" · AC: {', '.join(test['covers'])}"
    return text


def render_test_plan(plan: dict[str, Any], work_item: dict[str, Any] | None = None,
                     flows: dict[str, Any] | None = None) -> str:
    """Pruebas y smoke declarados, más fichas QA detalladas cuando existen."""
    cards = [c for c in plan.get("test_cards") or [] if isinstance(c, dict)]
    tests = [t for t in plan.get("tests") or [] if isinstance(t, dict)]
    if not cards and not tests:
        return ""
    policy = qa_policy(plan)
    title = (work_item or {}).get("id") or (work_item or {}).get("title") or ""
    lines = [f"# Plan de pruebas {title}".rstrip(), ""]
    if cards:
        lines += [(f"QA obligatoria · {policy['full']} full · "
                   f"{policy['assisted']} assisted · {policy['manual']} manual."),
                  "Los tests unitarios los cubre el gate de calidad de DEV.", ""]
    else:
        lines += [("**Aviso:** No hay fichas QA detalladas. Este documento solo recoge las pruebas y "
                   "el smoke declarados; no contiene flujos ni evidencias QA y no acredita su ejecución."), ""]
    if tests:
        lines += ["## Pruebas previstas", ""]
        lines += [f"- {_describe_test(test)}" for test in tests]
        lines.append("")
    smoke = plan.get("smoke") or []
    if smoke:
        by_id = {test["id"]: test for test in tests}
        lines += ["## Smoke crítico", ""]
        for reference in smoke:
            test = by_id.get(str(reference))
            description = _describe_test(test, include_coverage=False) if test else f"`{reference}` — test no encontrado"
            lines.append(f"- {description}")
        lines.append("")
    for card in cards:
        lines += [f"## {card['id']} — {card['title']}", "",
                  (f"- AC: {', '.join(card['ac_refs'])} · Capa: {card['layer']} · Automatización: {card['automation']} "
                   f"· Dispositivo: {card['device']} · Regresión: {'sí' if card.get('regression_candidate') else 'no'}")]
        if card.get("requires"):
            lines.append(f"- Requiere: {', '.join(card['requires'])}")
        if card.get("evidence"):
            lines.append(f"- Evidencias: {', '.join(card['evidence'])}")
        if card.get("preconditions"):
            lines += ["", "**Precondiciones**"] + [f"- {p}" for p in card["preconditions"]]
        lines += ["", "**Flujo**"]
        for n, step in enumerate(card["steps"], 1):
            lines.append(f"{n}. {_describe_step(step)}")
            if step["kind"] == "use" and flows and step["flow"] in flows:
                inner = _expand_steps([step], flows, 0, ())
                lines += [f"   - {_describe_step(item)}" for item in inner]
        lines.append("")
    return "\n".join(lines)
