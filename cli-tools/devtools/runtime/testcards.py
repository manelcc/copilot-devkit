"""Fichas de prueba del plan (INIT): ejecutables en QA y reutilizables como regresión.

Una ficha es un caso trazable a AC con pasos declarativos. Los pasos `user_action` describen la
interacción manual (p. ej. acercar una tarjeta NFC) junto con la señal que confirma que ocurrió.
"""
from __future__ import annotations

from typing import Any

LAYERS = ("unit", "integration", "ui_component", "screenshot", "e2e")
AUTOMATION = ("full", "assisted", "manual")
DEVICES = ("none", "emulator", "physical")
STEP_KINDS = ("action", "assert", "user_action")
ACTIONS = ("launch", "tap", "swipe", "text", "keyevent", "layout", "wait", "capture")
ASSERTS = ("layout_contains", "layout_absent", "logcat_contains", "logcat_absent", "screen_matches")
EVIDENCE = ("logcat", "screenshot", "layout", "trace")
SIGNAL_SOURCES = ("logcat", "layout")
# Capacidades de hardware que el emulador no cubre: exigen dispositivo físico.
PHYSICAL_ONLY = ("nfc",)
MAX_USER_ACTION_TIMEOUT_S = 600


def _text(item: dict[str, Any], key: str, where: str, problems: list[str]) -> None:
    if not isinstance(item.get(key), str) or not item[key].strip():
        problems.append(f"{where}.{key}: obligatorio")


def _check_step(step: Any, where: str, problems: list[str]) -> str | None:
    if not isinstance(step, dict):
        problems.append(f"{where}: debe ser un objeto")
        return None
    kind = step.get("kind")
    if kind not in STEP_KINDS:
        problems.append(f"{where}.kind: debe ser uno de {list(STEP_KINDS)}")
    elif kind == "action" and step.get("do") not in ACTIONS:
        problems.append(f"{where}.do: debe ser uno de {list(ACTIONS)}")
    elif kind == "assert":
        if step.get("check") not in ASSERTS:
            problems.append(f"{where}.check: debe ser uno de {list(ASSERTS)}")
        _text(step, "expect", where, problems)
    elif kind == "user_action":
        _text(step, "instruction", where, problems)
        timeout = step.get("timeout_s")
        if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= MAX_USER_ACTION_TIMEOUT_S:
            problems.append(f"{where}.timeout_s: entero entre 1 y {MAX_USER_ACTION_TIMEOUT_S}")
        signal = step.get("signal")
        if not isinstance(signal, dict) or signal.get("source") not in SIGNAL_SOURCES \
                or not isinstance(signal.get("pattern"), str) or not signal["pattern"].strip():
            problems.append(f"{where}.signal: requiere source ({list(SIGNAL_SOURCES)}) y pattern")
    return kind if isinstance(kind, str) else None


def _check_card(card: dict[str, Any], index: int, ac_ids: set[str], problems: list[str]) -> None:
    where = f"test_cards[{index}]"
    _text(card, "title", where, problems)
    for key, options in (("layer", LAYERS), ("automation", AUTOMATION), ("device", DEVICES)):
        if card.get(key) not in options:
            problems.append(f"{where}.{key}: debe ser uno de {list(options)}")
    refs = card.get("ac_refs")
    if not isinstance(refs, list) or not refs or not all(isinstance(r, str) for r in refs):
        problems.append(f"{where}.ac_refs: lista no vacía de ids")
    elif set(refs) - ac_ids:
        problems.append(f"{where}.ac_refs: referencias inexistentes {sorted(set(refs) - ac_ids)}")
    steps = card.get("steps")
    if not isinstance(steps, list) or not steps:
        problems.append(f"{where}.steps: lista obligatoria y no vacía")
        steps = []
    kinds = [_check_step(step, f"{where}.steps[{n}]", problems) for n, step in enumerate(steps)]
    if "assert" not in kinds and steps:
        problems.append(f"{where}.steps: al menos una aserción")
    has_user = "user_action" in kinds
    if card.get("automation") == "full" and has_user:
        problems.append(f"{where}: una ficha 'full' no puede tener pasos user_action (usa 'assisted')")
    if card.get("automation") == "assisted" and not has_user:
        problems.append(f"{where}: una ficha 'assisted' requiere al menos un paso user_action")
    if card.get("automation") in ("full", "assisted") and card.get("device") == "none" \
            and card.get("layer") in ("ui_component", "e2e"):
        problems.append(f"{where}.device: las capas ui_component/e2e requieren emulator o physical")
    requires = card.get("requires", [])
    if not isinstance(requires, list) or not all(isinstance(r, str) for r in requires):
        problems.append(f"{where}.requires: lista de capacidades")
    elif set(requires) & set(PHYSICAL_ONLY) and card.get("device") != "physical":
        problems.append(f"{where}.device: {sorted(set(requires) & set(PHYSICAL_ONLY))} exige dispositivo físico")
    evidence = card.get("evidence", [])
    if not isinstance(evidence, list) or not set(evidence) <= set(EVIDENCE):
        problems.append(f"{where}.evidence: valores válidos {list(EVIDENCE)}")
    if "regression_candidate" in card and not isinstance(card["regression_candidate"], bool):
        problems.append(f"{where}.regression_candidate: booleano")


def validate_cards(cards: Any, ac_ids: set[str]) -> list[str]:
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
        _check_card(card, index, ac_ids, problems)
    return problems


def qa_policy(plan: dict[str, Any]) -> dict[str, Any]:
    """QA obligatoria si alguna ficha es totalmente automática (full); las demás pueden diferirse."""
    cards = [c for c in plan.get("test_cards") or [] if isinstance(c, dict)]
    counts = {mode: sum(1 for c in cards if c.get("automation") == mode) for mode in AUTOMATION}
    return {"required": counts["full"] > 0, "cards": len(cards), **counts}


def render_markdown(plan: dict[str, Any]) -> str:
    """Sección 'Plan de pruebas' del plan legible; vacía si el plan no declara fichas."""
    cards = [c for c in plan.get("test_cards") or [] if isinstance(c, dict)]
    if not cards:
        return ""
    policy = qa_policy(plan)
    lines = ["## 7. Plan de pruebas (fichas)", "",
             f"QA {'obligatoria' if policy['required'] else 'diferible'}: "
             f"{policy['full']} full, {policy['assisted']} assisted, {policy['manual']} manual.", "",
             "| Ficha | AC | Capa | Automatización | Dispositivo | Regresión |", "|---|---|---|---|---|---|"]
    for card in cards:
        lines.append(f"| `{card['id']}` {card['title']} | {', '.join(card['ac_refs'])} | {card['layer']} | "
                     f"{card['automation']} | {card['device']} | {'sí' if card.get('regression_candidate') else 'no'} |")
    for card in cards:
        for step in card["steps"]:
            if step.get("kind") == "user_action":
                lines += ["", f"- `{card['id']}` requiere al usuario: {step['instruction']} "
                              f"(espera {step['timeout_s']} s; señal {step['signal']['source']}: `{step['signal']['pattern']}`)"]
    return "\n".join(lines) + "\n"
