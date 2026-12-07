"""Harness de evaluación determinista (plan 08 §3): sin red, sin GPU y sin modelo.

Cada escenario es un JSON con `id`, `area`, `kind` y `input`/`expect`. Los secretos sintéticos se escriben en
`parts` y se concatenan al ejecutar, para que el dataset no contenga cadenas con formato de credencial.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import observability, qa
from .cifailure import classify as classify_ci
from .errors import DevkitRuntimeError
from .journey import parse_journey
from .redact import redact, redact_json
from .scope import check_no_relaxation
from .stackdetect import detect_stacks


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


def _ci_classify(scenario: dict[str, Any]) -> list[str]:
    data = scenario["input"]
    result = classify_ci(data.get("job", ""), data.get("stage", ""), data.get("log", ""), data.get("changed_files"))
    expect = scenario["expect"]
    problems = []
    if result["category"] != expect["category"]:
        problems.append(f"categoría {result['category']!r}, esperada {expect['category']!r}")
    if "action" in expect and result["action"] != expect["action"]:
        problems.append(f"acción {result['action']!r}, esperada {expect['action']!r}")
    return problems


def _stack_detect(scenario: dict[str, Any]) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in scenario["input"]["files"].items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        result = detect_stacks(root)
    expected = sorted(scenario["expect"]["profiles"])
    return [] if result["profiles"] == expected else [f"perfiles {result['profiles']}, esperados {expected}"]


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=e@e", "-c", "user.name=e", *args], cwd=root, check=True,
                   capture_output=True)


def _relaxation(scenario: dict[str, Any]) -> list[str]:
    """Aplica `after` sobre `before` en un repo temporal y comprueba si el gate de no-relajación salta."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _git(root, "init", "-q", "-b", "main")
        for phase, files in (("before", scenario["input"]["before"]), ("after", scenario["input"]["after"])):
            for rel, text in files.items():
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            _git(root, "add", "-A")
            _git(root, "commit", "-q", "--allow-empty", "-m", phase)
        result = check_no_relaxation(root, "HEAD~1")
    return [] if result["passed"] == scenario["expect"]["passed"] else [
        f"passed={result['passed']}, esperado {scenario['expect']['passed']}: {result['findings']}"]


KINDS: dict[str, Callable[[dict[str, Any]], list[str]]] = {
    "redaction": _redaction, "xml_hardening": _xml_hardening, "qa_classification": _qa_classification,
    "metrics": _metrics, "events_schema": _events_schema, "ci_classify": _ci_classify,
    "stack_detect": _stack_detect,
    "relaxation": _relaxation,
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
