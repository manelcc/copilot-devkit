"""Journeys (T3), conversión a `execution-report.json` y replay determinista (T2) — WP-07.10/07.11/07.12."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from devtools.runtime.devicerunner import ADB_INPUT_ALLOWED
from devtools.runtime.errors import ValidationError

ACTION_RESULTS = ("PASSED", "FAILED", "SKIPPED")
DEFAULT_STABLE_RUNS = 3


def parse_journey(xml_text: str) -> dict[str, Any]:
    """`<journey id= ac=><action id= ac=>texto</action>...</journey>`; solo se aceptan XML sin entidades externas."""
    if "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:
        raise ValidationError(["journey: DOCTYPE/ENTITY no permitidos"])
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValidationError([f"journey: XML no válido: {exc}"]) from exc
    problems: list[str] = []
    if root.tag != "journey" or not root.get("id"):
        problems.append("journey: raíz <journey id=...> obligatoria")
    actions = []
    for i, node in enumerate(root.findall("action")):
        ac = (node.get("ac") or root.get("ac") or "").strip()
        if not ac:
            problems.append(f"action[{i}]: falta el criterio de aceptación (ac)")
        actions.append({"id": node.get("id") or f"a{i + 1}", "ac": ac, "text": (node.text or "").strip()})
    if not actions:
        problems.append("journey: sin acciones")
    if problems:
        raise ValidationError(problems)
    return {"id": root.get("id"), "actions": actions}


def journey_to_report(journey: dict[str, Any], results: dict[str, dict[str, Any]], meta: dict[str, str]) -> dict[str, Any]:
    """Cada acción es un caso trazable a su AC con los comandos y las capturas que la respaldan."""
    cases = []
    for action in journey["actions"]:
        result = results.get(action["id"], {"result": "SKIPPED"})
        if result["result"] not in ACTION_RESULTS:
            raise ValidationError([f"{action['id']}: resultado debe ser uno de {list(ACTION_RESULTS)}"])
        cases.append({"case_id": f"{journey['id']}.{action['id']}", "ac_refs": [action["ac"]],
                      "status": {"PASSED": "passed", "FAILED": "failed", "SKIPPED": "skipped"}[result["result"]],
                      "commands": list(result.get("commands", [])), "artifacts": list(result.get("artifacts", [])),
                      "error": result.get("error", ""), "tier": "T3"})
    return {**meta, "cases": cases}


def build_replay(recorded: list[dict[str, Any]], layout: dict[str, tuple[int, int]] | None = None) -> list[dict[str, Any]]:
    """Replay T2: sustituye coordenadas por selector cuando `layout` conoce el elemento; si no, deja la coordenada."""
    steps = []
    for item in recorded:
        kind = item["kind"]
        if kind not in ADB_INPUT_ALLOWED:
            raise ValidationError([f"{item.get('id', '?')}: acción '{kind}' fuera de la lista blanca"])
        selector = item.get("selector")
        step: dict[str, Any] = {"kind": kind, "args": list(item.get("args", []))}
        if kind == "tap" and selector and layout and selector in layout:
            step["selector"] = selector
            step["args"] = []
        elif kind == "tap" and not selector:
            step["fragile"] = True
        if item.get("assert"):
            step["assert"] = item["assert"]
        steps.append(step)
    return steps


def replay_is_stable(run_results: list[bool], required: int = DEFAULT_STABLE_RUNS) -> bool:
    """Solo se propone la promoción tras N ejecuciones consecutivas verdes."""
    return len(run_results) >= required and all(run_results[-required:])
