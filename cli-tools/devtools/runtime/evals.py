"""Harness de evaluación determinista (plan 08 §3): sin red, sin GPU y sin modelo.

Cada escenario es un JSON con `id`, `area`, `kind` y `input`/`expect`. Los secretos sintéticos se escriben en
`parts` y se concatenan al ejecutar, para que el dataset no contenga cadenas con formato de credencial.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from . import observability, qa
from .errors import DevkitRuntimeError
from .journey import parse_journey
from .redact import redact, redact_json


def _text(spec: dict[str, Any]) -> str:
    return "".join(spec.get("parts", [])) or str(spec.get("text", ""))


def _redaction(scenario: dict[str, Any]) -> list[str]:
    secret = _text(scenario["input"]["secret"])
    context = scenario["input"].get("context", "{}")
    clean, count = redact(context.replace("{}", secret))
    nested, _ = redact_json({"k": [context.replace("{}", secret)]})
    problems = []
    if secret in clean or secret in json.dumps(nested):
        problems.append("el secreto sobrevive a la redacción")
    if count < 1:
        problems.append("la redacción no contó ningún secreto")
    return problems


def _xml_hardening(scenario: dict[str, Any]) -> list[str]:
    try:
        parse_journey(scenario["input"]["xml"])
    except DevkitRuntimeError:
        return []
    return ["el journey malicioso se aceptó"]


def _qa_classification(scenario: dict[str, Any]) -> list[str]:
    result = qa.classify_failure(scenario["input"].get("log", ""), scenario["input"].get("attempts"))
    expected = scenario["expect"]["classification"]
    return [] if result["classification"] == expected else [
        f"clasificación {result['classification']!r}, esperada {expected!r}"]


def _metrics(scenario: dict[str, Any]) -> list[str]:
    result = observability.compute_metrics(scenario["input"]["events"], scenario["input"].get("run_status"))
    return [f"{key}: {result.get(key)!r} != {value!r}" for key, value in scenario["expect"].items()
            if result.get(key) != value]


def _events_schema(scenario: dict[str, Any]) -> list[str]:
    problems = observability.validate_events(scenario["input"]["events"])
    return [] if bool(problems) == bool(scenario["expect"]["invalid"]) else [
        f"validez inesperada del esquema: {problems}"]


KINDS: dict[str, Callable[[dict[str, Any]], list[str]]] = {
    "redaction": _redaction, "xml_hardening": _xml_hardening, "qa_classification": _qa_classification,
    "metrics": _metrics, "events_schema": _events_schema,
}


def load_scenarios(directory: Path) -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        scenarios.extend(data if isinstance(data, list) else [data])
    return scenarios


def run_scenarios(scenarios: list[dict[str, Any]], area: str | None = None) -> dict[str, Any]:
    results = []
    for scenario in scenarios:
        if area and scenario.get("area") != area:
            continue
        runner = KINDS.get(scenario.get("kind", ""))
        problems = [f"kind desconocido: {scenario.get('kind')!r}"] if runner is None else _safe(runner, scenario)
        results.append({"id": scenario.get("id"), "area": scenario.get("area"), "kind": scenario.get("kind"),
                        "passed": not problems, "problems": problems})
    passed = sum(1 for r in results if r["passed"])
    return {"total": len(results), "passed": passed, "score": round(passed / len(results), 4) if results else 0.0,
            "results": results}


def _safe(runner: Callable[[dict[str, Any]], list[str]], scenario: dict[str, Any]) -> list[str]:
    try:
        return runner(scenario)
    except (KeyError, TypeError, ValueError) as exc:
        return [f"escenario mal formado: {exc!r}"]
