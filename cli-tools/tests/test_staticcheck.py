from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner
from devtools.cli import main
from devtools.runtime.findings import finding_key
from devtools.runtime.staticcheck import (
    analyze_base_report,
    analyze_diff,
    mark_baseline_findings,
)

LONG_PY = "def validate_template(a, b, c, d, e):\n" + "".join(
    f"    x{i} = a + {i + 40}\n" for i in range(25)) + "    return x0\n"

NESTED_PY = """def deep(items):
    for i in items:
        if i:
            while i:
                try:
                    i -= 1
                except ValueError:
                    pass
"""

LONG_KT = "class A {\n    fun big(a: Int, b: Int, c: Int, d: Int): Int {\n" + "".join(
    f"        val v{i} = a * {i + 7}\n" for i in range(25)) + "        return 0\n    }\n}\n"

DOMAIN_PY = "from app.infrastructure.db import Session\nimport sqlalchemy\n\n\ndef f():\n    return Session\n"
DOMAIN_KT = "package app.domain\n\nimport app.infrastructure.Repo\nimport io.ktor.server.Application\n\nclass U\n"
DOMAIN_SW = "import UIKit\n\nstruct M {}\n"
LONG_TS = """export function validateTemplate(value: string, mode: string, locale: string, retries: number): number {
    const result = value.length + 42;
    const first = value.length;
    const second = first + value.length;
    const third = second + value.length;
    const fourth = third + value.length;
    const fifth = fourth + value.length;
    const sixth = fifth + value.length;
    const seventh = sixth + value.length;
    const eighth = seventh + value.length;
    const ninth = eighth + value.length;
    const tenth = ninth + value.length;
    for (const item of value) {
        if (item) {
            while (retries > 0) {
                if (mode) {
                    retries -= 1;
                }
            }
        }
    }
    return result;
}
"""
DOMAIN_TS = """import { Injectable } from '@angular/core';
import { Repository } from '../infrastructure/repository';
import type { paths } from '../../shared/api/generated/middleware-api';

export function loadUser(repository: Repository): void {
    repository.load();
}
"""


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=repo, check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "feature/work")
    (tmp_path / "ok.py").write_text("a = 1\n")
    (tmp_path / ".gitignore").write_text(".devkit/\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "init")
    (tmp_path / ".devkit" / "runs" / "run-one").mkdir(parents=True)
    return tmp_path


def rules(repo: Path, source: str) -> set[str]:
    return {f["rule"] for f in analyze_diff(repo, "HEAD", source)}


def review(repo: Path, source: str, files: list[str]) -> dict[str, object]:
    required = {
        "clean_code": ("srp", "single_responsibility", "dry", "demeter", "catalog_rules"),
        "architecture": ("dependency_rule", "dependency_inversion", "layer_boundaries",
                          "framework_isolation", "cycles"),
    }[source]
    if files:
        text = (repo / files[0]).read_text()
        symbol_match = re.search(r"(?:def|class|fun|func|function)\s+(\w+)", text)
        symbol = symbol_match.group(1) if symbol_match else "f"
        anchor = f" {files[0]}:1 `{symbol}`"
    else:
        anchor = " el alcance sin ficheros de código"
    return {"reviewed_files": files, "checks": {rule: {"status": "checked", "evidence":
            f"Revision explícita de {rule} sobre símbolos revisados en{anchor}."} for rule in required}}


def write_report(repo: Path, name: str, source: str, findings: list[dict[str, object]], files: list[str]) -> Path:
    report = repo / ".devkit" / name
    report.write_text(json.dumps({"schema_version": 1, "source": source, "findings": findings,
                                  "review": review(repo, source, files)}))
    return report


def test_python_clean_code_violations_detected(repo: Path) -> None:
    (repo / "svc.py").write_text(LONG_PY + "\n\n" + NESTED_PY)
    assert {"CC-PY-002", "CC-PY-007", "CC-PY-010", "CC-PY-095"} <= rules(repo, "clean_code")


def test_kotlin_clean_code_violations_detected(repo: Path) -> None:
    (repo / "A.kt").write_text(LONG_KT)
    assert {"CC-KT-008", "CC-KT-011", "CC-KT-010"} <= rules(repo, "clean_code")


def test_typescript_clean_code_violations_detected(repo: Path) -> None:
    (repo / "validate.ts").write_text(LONG_TS)
    found = analyze_diff(repo, "HEAD", "clean_code")
    assert {"CC-TS-002", "CC-TS-003", "CC-TS-008", "CC-TS-009"} <= {f["rule"] for f in found}


def test_typescript_architecture_violations_detected(repo: Path) -> None:
    path = repo / "src" / "domain" / "load-user.ts"
    path.parent.mkdir(parents=True)
    path.write_text(DOMAIN_TS)
    found = analyze_diff(repo, "HEAD", "architecture")
    assert {f["rule"] for f in found} == {"CA-DEP-001", "CA-FWK-001"}


def test_typescript_file_extensions_are_classified(repo: Path) -> None:
    from devtools.runtime.staticcheck import language_of

    assert {language_of(name) for name in ("app.ts", "component.tsx", "worker.mts", "module.cts")} == {"TS"}


def test_typescript_test_and_bootstrap_files_are_mapped(repo: Path) -> None:
    from devtools.runtime.staticcheck import _is_test, layer_of_path

    assert _is_test("e2e/smoke.spec.ts")
    assert _is_test("playwright.config.ts")
    assert layer_of_path("src/main.ts") == "entrypoint"


def test_clean_code_is_quiet_on_clean_code(repo: Path) -> None:
    (repo / "good.py").write_text("def add(a, b):\n    return a + b\n")
    (repo / "G.kt").write_text("class G {\n    fun add(a: Int, b: Int): Int {\n        return a + b\n    }\n}\n")
    assert analyze_diff(repo, "HEAD", "clean_code") == []


def test_untouched_preexisting_violation_is_ignored(repo: Path) -> None:
    (repo / "old.py").write_text(LONG_PY)
    git(repo, "add", "old.py")
    git(repo, "commit", "-q", "-m", "old")
    assert analyze_diff(repo, "HEAD", "clean_code") == []
    (repo / "old.py").write_text(LONG_PY.replace("x0 = a + 40", "x0 = a + 41"))
    assert "CC-PY-002" in rules(repo, "clean_code")


def test_architecture_violations_detected(repo: Path) -> None:
    (repo / "app" / "domain").mkdir(parents=True)
    (repo / "app" / "domain" / "svc.py").write_text(DOMAIN_PY)
    (repo / "app" / "domain" / "U.kt").write_text(DOMAIN_KT)
    (repo / "app" / "domain" / "M.swift").write_text(DOMAIN_SW)
    found = analyze_diff(repo, "HEAD", "architecture")
    messages = " ".join(f["message"] for f in found)
    assert {f["rule"] for f in found} == {"CA-DEP-001", "CA-FWK-001"}
    for needle in ("app.infrastructure.db", "sqlalchemy", "app.infrastructure.Repo", "io.ktor", "UIKit"):
        assert needle in messages


def test_android_application_context_is_allowed_but_ui_framework_imports_are_flagged(repo: Path) -> None:
    path = repo / "app" / "usecase" / "RequestInfo.kt"
    path.parent.mkdir(parents=True)
    path.write_text("""package app.usecase
import android.content.Context
import android.app.Application
import android.app.Activity
import androidx.fragment.app.Fragment
import android.view.View
import android.text.TextUtils
class RequestInfo
""")

    findings = analyze_diff(repo, "HEAD", "architecture")
    framework_imports = {finding["message"].rsplit("framework ", 1)[-1] for finding in findings
                         if finding["rule"] == "CA-FWK-001"}

    assert framework_imports == {
        "android.app.Activity", "androidx.fragment.app.Fragment", "android.view.View", "android.text.TextUtils"
    }


def test_legacy_finding_is_grandfathered_only_when_metric_does_not_worsen(repo: Path) -> None:
    path = repo / "app" / "usecase" / "Interactor.kt"
    path.parent.mkdir(parents=True)
    original = """package app.usecase
class Interactor {
    fun provide(a: Int, b: Int, c: Int, d: Int) { val result = a }
}
"""
    path.write_text(original)
    git(repo, "add", "app/usecase/Interactor.kt")
    git(repo, "commit", "-q", "-m", "legacy interactor")

    path.write_text(original.replace("val result = a", "val result = a + b"))
    baseline = analyze_base_report(repo, "HEAD", ["app/usecase/Interactor.kt"], "clean_code")
    detected = analyze_diff(repo, "HEAD", "clean_code")
    mark_baseline_findings(detected, baseline)
    parameter_finding = next(f for f in detected if f["rule"] == "CC-KT-011")
    assert parameter_finding["legacy_baseline"]

    path.write_text(original.replace("d: Int)", "d: Int, e: Int)").replace("val result = a", "val result = a + b"))
    baseline = analyze_base_report(repo, "HEAD", ["app/usecase/Interactor.kt"], "clean_code")
    detected = analyze_diff(repo, "HEAD", "clean_code")
    mark_baseline_findings(detected, baseline)
    parameter_finding = next(f for f in detected if f["rule"] == "CC-KT-011")
    assert parameter_finding["baseline_regression"]
    assert "legacy_baseline" not in parameter_finding


def _python_length_findings(repo: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    baseline = analyze_base_report(repo, "HEAD", ["service.py"], "clean_code")
    detected = analyze_diff(repo, "HEAD", "clean_code")
    mark_baseline_findings(detected, baseline)
    return (
        next(f for f in detected if f["rule"] == "CC-PY-002"),
        next(f for f in baseline if f["rule"] == "CC-PY-002"),
    )


def test_python_function_length_uses_stable_baseline_metric(repo: Path) -> None:
    path = repo / "service.py"
    original = LONG_PY
    path.write_text(original)
    git(repo, "add", "service.py")
    git(repo, "commit", "-q", "-m", "legacy long function")

    path.write_text(original.replace("x0 = a + 40", "x0 = a + 41"))
    finding, base_finding = _python_length_findings(repo)
    assert finding["legacy_baseline"]
    assert finding["metric"] == base_finding["metric"]

    path.write_text(original.replace("    return x0\n", "    extra = x0 + 1\n    return extra\n"))
    finding, base_finding = _python_length_findings(repo)
    assert finding["baseline_regression"]
    assert finding["metric"] > base_finding["metric"]


def test_check_fails_with_empty_declared_findings(repo: Path) -> None:
    """Regresión: findings=[] declarado no puede aprobar un diff con infracciones reales."""
    (repo / "svc.py").write_text(LONG_PY)
    report = write_report(repo, "clean-code-findings.json", "clean_code", [], ["svc.py"])
    result = CliRunner().invoke(main, ["findings", "check", "run-one", str(report), "--source", "clean_code",
                                       "--evidence", "--project-dir", str(repo)])
    assert result.exit_code == 1, result.output
    evidence = json.loads(result.output)
    assert evidence["status"] == "failed" and "detectados por analizador=" in evidence["summary"]
    assert "bloqueantes=0" not in evidence["summary"]


def test_check_passes_when_diff_is_clean(repo: Path) -> None:
    (repo / "svc.py").write_text("def add(a, b):\n    return a + b\n")
    report = write_report(repo, "f.json", "clean_code", [], ["svc.py"])
    result = CliRunner().invoke(main, ["findings", "check", "run-one", str(report), "--source", "clean_code",
                                       "--project-dir", str(repo)])
    assert result.exit_code == 0, result.output


def test_declared_resolved_cannot_hide_detected(repo: Path) -> None:
    (repo / "svc.py").write_text(LONG_PY)
    found = next(f for f in analyze_diff(repo, "HEAD", "clean_code") if f["rule"] == "CC-PY-002")
    declared = {**found, "status": "resolved"}
    report = write_report(repo, "f.json", "clean_code", [declared], ["svc.py"])
    result = CliRunner().invoke(main, ["findings", "check", "run-one", str(report), "--source", "clean_code",
                                       "--project-dir", str(repo)])
    assert result.exit_code == 1


def test_findings_analyze_command_emits_json(repo: Path) -> None:
    (repo / "svc.py").write_text(LONG_PY)
    result = CliRunner().invoke(main, ["findings", "analyze", "run-one", "--source", "clean_code",
                                       "--project-dir", str(repo)])
    assert result.exit_code == 0 and "CC-PY-002" in result.output


def test_iteration_history_records_findings_and_resolution(repo: Path) -> None:
    source = repo / "svc.py"
    source.write_text(LONG_PY)
    report = write_report(repo, "f.json", "clean_code", [], ["svc.py"])
    args = ["findings", "check", "run-one", str(report), "--source", "clean_code", "--project-dir", str(repo)]
    first = CliRunner().invoke(main, args)
    assert first.exit_code == 1, first.output

    source.write_text("def validate_template(value):\n    return value\n")
    report = write_report(repo, "f.json", "clean_code", [], ["svc.py"])
    second = CliRunner().invoke(main, [*args[:3], str(report), *args[4:]])
    assert second.exit_code == 0, second.output

    history_path = repo / ".devkit/runs/run-one/artifacts/quality/clean_code-iterations.json"
    history = json.loads(history_path.read_text())
    assert [item["open_count"] for item in history["iterations"]] == [3, 0]
    assert {item["rule"] for item in history["iterations"][0]["new_findings"]} == {
        "CC-PY-002", "CC-PY-007", "CC-PY-010"}
    assert {item["rule"] for item in history["iterations"][1]["resolved_findings"]} == {
        "CC-PY-002", "CC-PY-007", "CC-PY-010"}
    markdown = history_path.with_suffix(".md").read_text()
    assert "Iteración 1" in markdown and "Iteración 2" in markdown and "Resueltos en esta iteración" in markdown


def test_history_keeps_manual_findings_until_explicitly_resolved(repo: Path) -> None:
    (repo / "svc.py").write_text("def f():\n    return 1\n")
    message = "La clase combina persistencia y notificaciones, dos motivos de cambio."
    finding = {"id": finding_key("clean_code", "svc.py", "CC-PY-001", message), "severity": "HIGH",
               "status": "open", "file": "svc.py", "line": 1, "rule": "CC-PY-001", "message": message}
    report = write_report(repo, "f.json", "clean_code", [finding], ["svc.py"])
    args = ["findings", "check", "run-one", str(report), "--source", "clean_code", "--project-dir", str(repo)]
    assert CliRunner().invoke(main, args).exit_code == 1

    report = write_report(repo, "f.json", "clean_code", [], ["svc.py"])
    assert CliRunner().invoke(main, [*args[:3], str(report), *args[4:]]).exit_code == 1
    history_path = repo / ".devkit/runs/run-one/artifacts/quality/clean_code-iterations.json"
    history = json.loads(history_path.read_text())
    assert history["iterations"][1]["open_count"] == 1
    assert history["iterations"][1]["resolved_findings"] == []

    finding["status"] = "resolved"
    finding["resolution_evidence"] = "svc.py:1 `f` se separó la persistencia de las notificaciones."
    report = write_report(repo, "f.json", "clean_code", [finding], ["svc.py"])
    assert CliRunner().invoke(main, [*args[:3], str(report), *args[4:]]).exit_code == 0
    history = json.loads(history_path.read_text())
    assert history["iterations"][2]["open_count"] == 0
    assert history["iterations"][2]["resolved_findings"][0]["resolution"] == "explicit"


def test_previously_reviewed_manual_finding_is_legacy_only_if_file_is_unchanged(repo: Path) -> None:
    source = repo / "legacy.py"
    source.write_text("def calculate(value):\n    return value\n")
    git(repo, "add", "legacy.py")
    git(repo, "commit", "-q", "-m", "add legacy source")
    (repo / "ok.py").write_text("def helper():\n    return 1\n")
    message = "La función combina validación y cálculo y requiere separación."
    finding = {"id": finding_key("clean_code", "legacy.py", "CC-PY-001", message), "severity": "HIGH",
               "status": "open", "file": "legacy.py", "line": 1, "rule": "CC-PY-001", "message": message,
               "origin": "manual", "legacy_baseline": True, "legacy_baseline_verified": True}
    report = write_report(repo, "f.json", "clean_code", [finding], ["ok.py"])
    args = ["findings", "check", "run-one", str(report), "--source", "clean_code", "--project-dir", str(repo)]

    first = CliRunner().invoke(main, args)
    assert first.exit_code == 1
    assert "bloqueantes=1" in first.output

    second = CliRunner().invoke(main, args)
    assert second.exit_code == 0, second.output
    assert "bloqueantes=0" in second.output
    history_path = repo / ".devkit/runs/run-one/artifacts/quality/clean_code-iterations.json"
    history = json.loads(history_path.read_text())
    classified = next(item for item in history["iterations"][-1]["findings"] if item["id"] == finding["id"])
    assert classified["legacy_baseline_verified"]
    assert classified["legacy_baseline_evidence"].startswith("legacy.py unchanged against ")
    assert history["iterations"][-1]["evaluation"]["legacy_baseline"] == [finding["id"]]

    source.write_text("def calculate(value):\n    return value + 1\n")
    changed = CliRunner().invoke(main, args)
    assert changed.exit_code == 1
    assert "bloqueantes=1" in changed.output
    history = json.loads(history_path.read_text())
    classified = next(item for item in history["iterations"][-1]["findings"] if item["id"] == finding["id"])
    assert not classified.get("legacy_baseline_verified")


def test_iteration_tracks_four_findings_reducing_to_three(repo: Path) -> None:
    (repo / "svc.py").write_text("def f():\n    return 1\n")
    findings = [{"id": f"F-{index}", "severity": "HIGH", "status": "open", "file": "svc.py",
                 "line": index, "rule": "CA-TEST", "message": f"Architecture issue {index} with evidence."}
                for index in range(4)]
    report = write_report(repo, "f.json", "architecture", findings, ["svc.py"])
    args = ["findings", "check", "run-one", str(report), "--source", "architecture", "--project-dir", str(repo)]
    assert CliRunner().invoke(main, args).exit_code == 1

    findings[0]["status"] = "resolved"
    findings[0]["resolution_evidence"] = "svc.py:1 `f` se eliminó la dependencia hacia fuera."
    report = write_report(repo, "f.json", "architecture", findings, ["svc.py"])
    assert CliRunner().invoke(main, [*args[:3], str(report), *args[4:]]).exit_code == 1
    history_path = repo / ".devkit/runs/run-one/artifacts/quality/architecture-iterations.json"
    history = json.loads(history_path.read_text())
    assert [item["open_count"] for item in history["iterations"]] == [4, 3]
    assert len(history["iterations"][1]["resolved_findings"]) == 1


def test_check_blocks_without_semantic_review_evidence(repo: Path) -> None:
    (repo / "svc.py").write_text("def f():\n    return 1\n")
    report = repo / ".devkit" / "f.json"
    report.write_text(json.dumps({"schema_version": 1, "source": "clean_code", "findings": []}))
    result = CliRunner().invoke(main, ["findings", "check", "run-one", str(report), "--source", "clean_code",
                                       "--project-dir", str(repo)])
    assert result.exit_code == 1
    assert "falta review" in result.output


def test_check_rejects_fabricated_semantic_citation(repo: Path) -> None:
    (repo / "svc.py").write_text("def f():\n    return 1\n")
    report = write_report(repo, "f.json", "clean_code", [], ["svc.py"])
    data = json.loads(report.read_text())
    data["review"]["checks"]["srp"]["evidence"] = "svc.py:99 `missing_symbol` has one responsibility."
    report.write_text(json.dumps(data))
    result = CliRunner().invoke(main, ["findings", "check", "run-one", str(report), "--source", "clean_code",
                                       "--project-dir", str(repo)])
    assert result.exit_code == 1
    assert "revisión semántica=incompleta" in result.output
    assert "ruta:línea y símbolo verificables" in result.output
