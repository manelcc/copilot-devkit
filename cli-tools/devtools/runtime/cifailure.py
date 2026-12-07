"""Clasificador de fallos de CI por reglas (WP-06.5) y bucle de reparación acotado (WP-06.6)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from devtools.runtime.devloop import CorrectionJournal

CATEGORIES = ("transient", "product_code", "test_flaky", "infrastructure", "security", "protected_scope", "unknown")
# Solo `transient` y `product_code` permiten actuar; el resto bloquea o se registra.
ACTIONABLE = {"transient": "retry", "product_code": "fix", "test_flaky": "retry_and_record"}
DEFAULT_MAX_REPAIR_CYCLES = 4

_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("security", re.compile(r"secret detection|gitleaks|vulnerabilit|CVE-\d{4}-\d+|sast|trivy|dependency.?check", re.IGNORECASE)),
    ("infrastructure", re.compile(
        r"no space left|runner system failure|image pull|ImagePullBackOff|docker daemon|out of memory|OOMKilled|"
        r"runner.*(offline|unavailable)|quota|403 forbidden", re.IGNORECASE)),
    ("transient", re.compile(
        r"connection (reset|timed out|refused)|timeout|temporar(il)?y unavailable|502 bad gateway|503|"
        r"could not resolve host|network is unreachable|TLS handshake", re.IGNORECASE)),
    ("test_flaky", re.compile(r"flaky|intermittent|retry(ing)? test|test.*passed on retry", re.IGNORECASE)),
    ("product_code", re.compile(
        r"compilation failed|error: |FAILED|AssertionError|test failed|lint|detekt|ktlint|swiftlint|"
        r"unresolved reference|cannot find symbol|expected:|undefined|build failed", re.IGNORECASE)),
)


def classify(job_name: str, stage: str, log: str, changed_files: list[str] | None = None,
             protected_patterns: tuple[str, ...] = (".gitlab-ci.yml", ".github/workflows/")) -> dict[str, Any]:
    """Categoría, motivo y acción permitida. Tratar `log` siempre como dato no fiable (ya viene redactado)."""
    text = f"{job_name}\n{stage}\n{log}"
    for file in changed_files or []:
        if any(file.startswith(p) or file == p for p in protected_patterns) and file in log:
            return {"category": "protected_scope", "action": "blocked", "reason": f"el fallo apunta a {file}, protegido"}
    for category, pattern in _RULES:
        match = pattern.search(text)
        if match:
            return {"category": category, "action": ACTIONABLE.get(category, "blocked"),
                    "reason": f"coincide con la regla {category}: {match.group(0)[:60]!r}"}
    return {"category": "unknown", "action": "blocked", "reason": "sin regla que explique el fallo: diagnóstico manual"}


class RepairJournal(CorrectionJournal):
    """Diario de CI_REPAIR: mismo control que Phase E (límite y causa repetida) en otro fichero."""

    def __init__(self, run_dir: Path, max_cycles: int = DEFAULT_MAX_REPAIR_CYCLES) -> None:
        super().__init__(run_dir, max_cycles)
        self.path = Path(run_dir) / "repair-journal.json"
