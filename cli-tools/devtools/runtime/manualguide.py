"""Contrato y presentación de la guía de implementación manual."""
from __future__ import annotations

import re
from typing import Any

LEGACY_SCHEMA_VERSION = 2
TUTORIAL_OPERATIONS = ("create", "insert", "replace", "remove", "configure", "inspect", "run")
_CODE_OPERATIONS = ("create", "insert", "replace")
_LANGUAGE_RE = re.compile(r"[A-Za-z0-9_+#.-]{0,30}")


def require_text(item: dict[str, Any], key: str, where: str, problems: list[str]) -> None:
    if not isinstance(item.get(key), str) or not item[key].strip():
        problems.append(f"{where}.{key}: obligatorio y no vacío")


def check_language(value: Any, where: str, problems: list[str]) -> None:
    if not isinstance(value, str) or not _LANGUAGE_RE.fullmatch(value):
        problems.append(f"{where}: usa solo letras, números y _+#.-")


def _text_list(item: dict[str, Any], key: str, where: str, problems: list[str]) -> None:
    value = item.get(key)
    if not isinstance(value, list) or not value:
        problems.append(f"{where}.{key}: lista obligatoria y no vacía de textos")
    elif any(not isinstance(text, str) or not text.strip() for text in value):
        problems.append(f"{where}.{key}: todos los elementos deben ser textos no vacíos")


def validate_tutorial_overview(plan: dict[str, Any], problems: list[str]) -> None:
    overview = plan.get("tutorial_overview")
    if not isinstance(overview, dict):
        problems.append("tutorial_overview: objeto obligatorio para la guía educativa")
        return
    require_text(overview, "flow", "tutorial_overview", problems)
    for key in ("learning_objectives", "prerequisites"):
        _text_list(overview, key, "tutorial_overview", problems)


def _validate_tutorial_action(action: Any, where: str, problems: list[str]) -> bool:
    if not isinstance(action, dict):
        problems.append(f"{where}: debe ser un objeto")
        return False
    for key in ("title", "location", "instruction", "why"):
        require_text(action, key, where, problems)
    operation = action.get("operation")
    if operation not in TUTORIAL_OPERATIONS:
        problems.append(f"{where}.operation: debe ser uno de {list(TUTORIAL_OPERATIONS)}")
    if "language" in action:
        check_language(action["language"], f"{where}.language", problems)
    code = action.get("code")
    if operation in _CODE_OPERATIONS or "code" in action:
        require_text(action, "code", where, problems)
    if not isinstance(code, str) or not code.strip():
        if "explanations" in action:
            problems.append(f"{where}.explanations: solo se pueden explicar fragmentos de código presentes")
        return False
    require_text(action, "symbol", where, problems)
    explanations = action.get("explanations")
    if not isinstance(explanations, list) or not explanations:
        problems.append(f"{where}.explanations: explica al menos un fragmento del código")
        return True
    for index, explanation in enumerate(explanations):
        item_where = f"{where}.explanations[{index}]"
        if not isinstance(explanation, dict):
            problems.append(f"{item_where}: debe ser un objeto")
            continue
        require_text(explanation, "fragment", item_where, problems)
        require_text(explanation, "meaning", item_where, problems)
        fragment = explanation.get("fragment")
        if isinstance(fragment, str) and fragment.strip() and ("\n" in fragment or fragment not in code):
            problems.append(f"{item_where}.fragment: debe ser una línea o parte exacta del código")
    return True


def validate_tutorial(step: dict[str, Any], where: str, problems: list[str]) -> None:
    tutorial = step.get("tutorial")
    tutorial_where = f"{where}.tutorial"
    if not isinstance(tutorial, dict):
        problems.append(f"{tutorial_where}: objeto obligatorio para la guía educativa")
        return
    for key in ("outcome", "context", "pattern_explanation"):
        require_text(tutorial, key, tutorial_where, problems)
    if "no_code_reason" in tutorial:
        require_text(tutorial, "no_code_reason", tutorial_where, problems)
    actions = tutorial.get("actions")
    if not isinstance(actions, list) or not actions:
        problems.append(f"{tutorial_where}.actions: lista obligatoria y no vacía")
    else:
        has_code = [
            _validate_tutorial_action(action, f"{tutorial_where}.actions[{index}]", problems)
            for index, action in enumerate(actions)
        ]
        if "no_code_reason" not in tutorial and not any(has_code) and not any(
            isinstance(action, dict) and action.get("operation") in _CODE_OPERATIONS for action in actions
        ):
            require_text(tutorial, "no_code_reason", tutorial_where, problems)
    checks = tutorial.get("checks")
    if not isinstance(checks, list) or not checks:
        problems.append(f"{tutorial_where}.checks: lista obligatoria y no vacía")
    else:
        for index, check in enumerate(checks):
            check_where = f"{tutorial_where}.checks[{index}]"
            if not isinstance(check, dict):
                problems.append(f"{check_where}: debe ser un objeto")
                continue
            for key in ("instruction", "expected", "on_failure"):
                require_text(check, key, check_where, problems)


def validate_legacy_step(step: dict[str, Any], where: str, problems: list[str]) -> None:
    for key in ("instructions", "declarations"):
        require_text(step, key, where, problems)
    functions = step.get("functions")
    if not isinstance(functions, list) or not functions:
        problems.append(f"{where}.functions: al menos una función con nombre, firma y código")
        return
    for index, function in enumerate(functions):
        function_where = f"{where}.functions[{index}]"
        if not isinstance(function, dict):
            problems.append(f"{function_where}: debe ser un objeto")
            continue
        for key in ("name", "signature", "code"):
            require_text(function, key, function_where, problems)


def _inline_code(value: str) -> str:
    fence = "`" * max(1, max((len(match) for match in re.findall(r"`+", value)), default=0) + 1)
    padding = " " if value.startswith("`") or value.endswith("`") else ""
    return f"{fence}{padding}{value}{padding}{fence}"


def _code_block(code: str, language: str) -> list[str]:
    fence = "`" * max(3, max((len(match) for match in re.findall(r"`+", code)), default=0) + 1)
    return [f"{fence}{language}", code, fence, ""]


def _render_legacy(plan: dict[str, Any], work_item: dict[str, Any]) -> str:
    lines = [
        f"# Plan de implementación manual — US-{work_item.get('id', '?')}",
        "",
        f"> {work_item.get('title', '')}",
        "",
        "> Guía en formato anterior: este plan no contiene los detalles educativos del formato v3.",
        "",
        "## Objetivo",
        "",
        plan["summary"],
        "",
        ("Este documento es una vista del plan técnico. Los pasos se ejecutan en el orden indicado; "
         "si un detalle no coincide con el repositorio, detén ese paso y solicita actualizar y aprobar el plan."),
        "",
        "## Pasos de implementación",
        "",
    ]
    changes = {change["id"]: change for change in plan["changes"]}
    for step in plan["implementation_steps"]:
        change = changes[step["change_id"]]
        dependencies = ", ".join(f"`{dependency}`" for dependency in step.get("depends_on", [])) or "Ninguna"
        tests = ", ".join(f"`{test_id}`" for test_id in step["test_refs"])
        language = step.get("code_language", "")
        lines += [
            f"### {step['id']}: {step['title']}",
            "",
            f"- **Cambio relacionado:** `{step['change_id']}` — {change.get('title', '')}",
            f"- **Depende de:** {dependencies}",
            f"- **Archivo:** `{step['file']}`",
            f"- **Clase o símbolo:** `{step['target']}`",
            f"- **Operación:** {'Crear' if step['operation'] == 'create' else 'Modificar'}",
            f"- **Motivo:** {step['rationale']}",
            f"- **Patrón:** {step['pattern']}",
            f"- **Instrucciones:** {step['instructions']}",
            f"- **Tests relacionados:** {tests}",
            "",
            *_code_block(step["declarations"], language),
            "**Funciones:**",
            "",
        ]
        for function in step["functions"]:
            lines += [
                f"- `{function['name']}` — firma: `{function['signature']}`",
                "",
                *_code_block(function["code"], language),
            ]
    lines += [
        "## Criterio de finalización",
        "",
        ("Completa un paso solo tras verificar el cambio en el repositorio y ejecutar los tests relacionados. "
         "El estado de cada unidad se registra en el run; una casilla o una afirmación sin evidencia no "
         "sustituye esa verificación."),
        "",
    ]
    return "\n".join(lines)


_ACTION_LABELS = {
    "create": "crear",
    "insert": "insertar",
    "replace": "sustituir",
    "remove": "retirar",
    "configure": "configurar",
    "inspect": "revisar",
    "run": "ejecutar",
}
_CODE_ACTION_LABELS = {
    "create": "escribir",
    "insert": "insertar",
    "replace": "usar para sustituir",
    "remove": "retirar",
    "configure": "aplicar",
    "inspect": "revisar",
    "run": "ejecutar",
}


def _render_tutorial_action(action: dict[str, Any], index: int, default_language: str) -> list[str]:
    lines = [
        f"#### {index}. {action['title']}",
        "",
        f"**Dónde:** {action['location']}",
        "",
        f"**Qué hacer ({_ACTION_LABELS[action['operation']]}):** {action['instruction']}",
        "",
        f"**Por qué:** {action['why']}",
        "",
    ]
    if "code" in action:
        verb = _CODE_ACTION_LABELS[action["operation"]]
        lines += [f"**Fragmento que debes {verb}** ({_inline_code(action['symbol'])}):", ""]
        lines += _code_block(action["code"], action.get("language", default_language))
        lines += ["**Para entender este fragmento:**", ""]
        lines += [
            f"- {_inline_code(explanation['fragment'])}: {explanation['meaning']}"
            for explanation in action["explanations"]
        ]
        lines.append("")
    return lines


def _render_tutorial_step(step: dict[str, Any], steps: dict[str, Any], tests: dict[str, Any]) -> list[str]:
    tutorial = step["tutorial"]
    dependencies = ", ".join(
        f"{_inline_code(dependency)} — {steps[dependency]['title']}" for dependency in step.get("depends_on", [])
    ) or "Ninguno"
    lines = [
        f"### {step['id']}: {step['title']}",
        "",
        f"**Al terminar:** {tutorial['outcome']}",
        "",
        (f"**Dónde trabajaremos:** {_inline_code(step['file'])} · {_inline_code(step['target'])} "
         f"({'archivo nuevo' if step['operation'] == 'create' else 'archivo existente'})."),
        "",
        f"**Antes de este paso:** {dependencies}.",
        "",
        f"**Cómo encaja:** {tutorial['context']}",
        "",
        f"**Por qué lo hacemos:** {step['rationale']}",
        "",
        f"**Concepto o patrón:** {step['pattern']} {tutorial['pattern_explanation']}",
        "",
    ]
    for index, action in enumerate(tutorial["actions"], start=1):
        lines += _render_tutorial_action(action, index, step.get("code_language", ""))
    if tutorial.get("no_code_reason"):
        lines += [f"**Sobre el código:** {tutorial['no_code_reason']}", ""]
    lines += ["#### Comprueba antes de continuar", ""]
    for index, check in enumerate(tutorial["checks"], start=1):
        lines += [
            f"{index}. {check['instruction']}",
            f"   - **Resultado esperado:** {check['expected']}",
            f"   - **Si no ocurre:** {check['on_failure']}",
            "",
        ]
    lines += ["**Pruebas relacionadas:**", ""]
    for test_id in step["test_refs"]:
        test = tests[test_id]
        lines.append(f"- {_inline_code(test_id)} — {test.get('title', '')} ({test['type']})")
    lines += ["", f"Trazabilidad: cambio {_inline_code(step['change_id'])}.", ""]
    return lines


def render_manual_implementation_plan(plan: dict[str, Any], work_item: dict[str, Any]) -> str:
    """Genera un tutorial desde los mismos datos que se validan y aprueban en el plan."""
    if plan.get("schema_version") == LEGACY_SCHEMA_VERSION:
        return _render_legacy(plan, work_item)

    overview = plan["tutorial_overview"]
    lines = [
        f"# Guía de implementación manual — US-{work_item.get('id', '?')}",
        "",
        f"> {work_item.get('title', '')}",
        "",
        "## Qué vamos a construir",
        "",
        plan["summary"],
        "",
        ("Esta guía es una vista del plan propuesto; su contenido queda incluido en la aprobación. "
         "Sigue los pasos en orden. Si el código real no coincide con lo indicado, detente y solicita "
         "revisar el plan en lugar de improvisar o sobrescribir trabajo existente."),
        "",
        "## Antes de empezar",
        "",
        "### Cómo encaja el cambio",
        "",
        overview["flow"],
        "",
        "### Qué aprenderás",
        "",
        *(f"- {objective}" for objective in overview["learning_objectives"]),
        "",
        "### Qué necesitas",
        "",
        *(f"- {prerequisite}" for prerequisite in overview["prerequisites"]),
        "",
        "## Pasos de implementación",
        "",
    ]
    steps = {step["id"]: step for step in plan["implementation_steps"]}
    tests = {test["id"]: test for test in plan["tests"]}
    for step in plan["implementation_steps"]:
        lines += _render_tutorial_step(step, steps, tests)
    lines += [
        "## Al terminar",
        "",
        ("Realiza las comprobaciones indicadas y ejecuta las pruebas cuando sus requisitos estén implementados. "
         "No declares una prueba superada si no se ha ejecutado. El progreso de cada unidad se registra en el run "
         "tras revisar los cambios y la evidencia; los gates de DEV siguen siendo obligatorios."),
        "",
    ]
    return "\n".join(lines)
