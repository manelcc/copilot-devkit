"""Plantilla de MR v2 (WP-06.7): trazable a run, plan, SHA y criterios de aceptación."""
from __future__ import annotations

from typing import Any

from devtools.runtime.redact import redact

DEFAULT_LIMITS = ("Los gates no corren en un sandbox de SO.", "No se ejecutaron dispositivos reales salvo que se indique.")


def render_mr(run_id: str, branch: str, head_sha: str, plan_hash: str | None, units: list[dict[str, Any]],
              validations: list[str], decisions: list[str], risks: list[str], limits: list[str] | None = None,
              work_item: str | None = None) -> str:
    lines = ["## Resumen", f"- Run: `{run_id}` · rama `{branch}` · SHA `{head_sha}`",
             f"- Plan: `{plan_hash or 'n/d'}`"]
    if work_item:
        lines.append(f"- Work item: {work_item}")
    lines += ["", "## Cambios y criterios de aceptación"]
    for unit in units:
        refs = ", ".join(unit.get("ac_refs", [])) or "sin AC"
        lines.append(f"- **{unit['id']}** {unit.get('title', '')} — AC: {refs} — estado: {unit.get('status', '?')}")
    for title, items in (("Decisiones", decisions), ("Riesgos", risks), ("Validación", validations),
                         ("Límites conocidos", limits if limits is not None else list(DEFAULT_LIMITS))):
        lines += ["", f"## {title}"] + ([f"- {i}" for i in items] or ["- Ninguno"])
    return redact("\n".join(lines) + "\n")[0]
