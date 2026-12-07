from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from devtools.runtime.errors import ValidationError
from devtools.runtime.findings import evaluate_findings


class QualityHistory:
    """Append-only iteration snapshots; manual findings require explicit resolution."""

    def __init__(self, run_dir: Path, source: str) -> None:
        self.directory = Path(run_dir) / "artifacts" / "quality"
        self.json_path = self.directory / f"{source}-iterations.json"
        self.markdown_path = self.directory / f"{source}-iterations.md"
        self.source = source

    def classify_manual_baselines(self, declared: list[dict[str, Any]], changed_files: set[str],
                                  base: str) -> list[dict[str, Any]]:
        """Grandfather only previously reviewed manual findings in files unchanged from the selected base."""
        history = self._load()
        previous = history["iterations"][-1] if history["iterations"] else None
        previous_manual = {
            finding["id"]: finding
            for finding in (previous["findings"] if previous else [])
            if finding["status"] == "open" and finding.get("origin") != "analyzer"
        }

        classified: list[dict[str, Any]] = []
        for item in declared:
            finding = dict(item)
            finding.pop("legacy_baseline", None)
            finding.pop("legacy_baseline_verified", None)
            finding.pop("legacy_baseline_evidence", None)
            if finding.get("origin") == "analyzer":
                classified.append(finding)
                continue

            finding["origin"] = "manual"
            previous_finding = previous_manual.get(finding.get("id"))
            same_finding = previous_finding and all(
                previous_finding.get(key) == finding.get(key)
                for key in ("severity", "file", "rule", "message")
            )
            path = finding.get("file")
            if same_finding and path and path not in changed_files:
                finding["legacy_baseline"] = True
                finding["legacy_baseline_verified"] = True
                finding["legacy_baseline_evidence"] = f"{path} unchanged against {base}"
            classified.append(finding)
        return classified

    def _load(self) -> dict[str, Any]:
        if not self.json_path.exists():
            return {"schema_version": 1, "source": self.source, "iterations": []}
        try:
            data = json.loads(self.json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValidationError([f"historial {self.json_path.name} ilegible: {exc}"]) from exc
        if (not isinstance(data, dict) or data.get("schema_version") != 1 or data.get("source") != self.source
            or not isinstance(data.get("iterations"), list)
            or any(not isinstance(item, dict) or not isinstance(item.get("findings"), list)
                   for item in data["iterations"])):
            raise ValidationError([f"historial {self.json_path.name} tiene un esquema no válido"])
        return data

    def record(self, declared: list[dict[str, Any]], detected: list[dict[str, Any]], decisions: dict[str, Any],
               base: str, analyzed_files: list[str], review_problems: list[str],
               exceptions: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        history = self._load()
        previous = history["iterations"][-1] if history["iterations"] else None
        known: dict[str, dict[str, Any]] = {}
        if previous:
            known = {finding["id"]: finding for finding in previous["findings"]}
        before = {finding_id for finding_id, finding in known.items() if finding["status"] == "open"}

        incoming = {finding["id"]: dict(finding) for finding in declared if finding.get("origin") != "analyzer"}
        incoming.update({finding["id"]: dict(finding) for finding in detected})
        detected_ids = {finding["id"] for finding in detected}
        for finding in incoming.values():
            if (finding["status"] == "resolved" and finding.get("origin") != "analyzer"
                    and not finding.get("resolution_evidence")):
                finding["status"] = "open"
        for finding_id, old in list(known.items()):
            current = incoming.get(finding_id)
            if current and current["status"] == "resolved" and current.get("resolution_evidence"):
                known[finding_id] = {**old, **current, "resolution": "explicit"}
            elif current:
                merged = dict(old)
                for key in ("legacy_baseline", "legacy_baseline_verified", "legacy_baseline_evidence",
                            "baseline_metric", "baseline_regression"):
                    if key not in current:
                        merged.pop(key, None)
                known[finding_id] = {**merged, **current, "status": "open"}
            elif old.get("origin") == "analyzer" and finding_id not in detected_ids:
                known[finding_id] = {**old, "status": "resolved", "resolution": "not_reproduced"}
        detected_by_baseline = {f.get("baseline_key"): f for f in detected if f.get("baseline_key")}
        for finding_id, old in list(known.items()):
            replacement = detected_by_baseline.get(old.get("baseline_key"))
            if (old.get("origin") == "analyzer" and old.get("status") == "open"
                    and finding_id not in detected_ids and replacement):
                known[finding_id] = {**old, "status": "resolved", "resolution": "superseded",
                                     "superseded_by": replacement["id"]}
        for finding_id, finding in incoming.items():
            if finding_id not in known:
                known[finding_id] = finding

        ordered = sorted(known.values(), key=lambda finding: (finding.get("file", ""), finding.get("line", 0),
                                                               finding["id"]))
        after = {finding["id"] for finding in ordered if finding["status"] == "open"}
        new_ids = after - before
        resolved_ids = before - after
        evaluation = evaluate_findings({"findings": ordered}, decisions, exceptions)
        evaluation["review_problems"] = review_problems
        evaluation["passed"] = evaluation["passed"] and not review_problems
        iteration_number = len(history["iterations"]) + 1
        snapshot = {
            "iteration": iteration_number,
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "base": base,
            "analyzed_files": analyzed_files,
            "declared_count": len(declared),
            "analyzer_detected_count": len(detected),
            "review_problems": review_problems,
            "new_findings": [finding for finding in ordered if finding["id"] in new_ids],
            "resolved_findings": [finding for finding in ordered if finding["id"] in resolved_ids],
            "open_count": len(after),
            "findings": ordered,
            "evaluation": evaluation,
        }
        history["iterations"].append(snapshot)
        self._write(history)
        return {"schema_version": 1, "source": self.source, "findings": ordered}, snapshot

    def _write(self, history: dict[str, Any]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(history, indent=2, ensure_ascii=False) + "\n"
        temp_path = self.json_path.with_suffix(".json.tmp")
        try:
            temp_path.write_text(payload, encoding="utf-8")
            os.replace(temp_path, self.json_path)
            self.markdown_path.write_text(self._markdown(history), encoding="utf-8")
        except OSError as exc:
            raise ValidationError([f"no se pudo escribir el historial de calidad: {exc}"]) from exc

    def _markdown(self, history: dict[str, Any]) -> str:
        lines = [f"# Historial de calidad: {self.source}", "",
                 ("Cada ejecución de `devtools findings check` añade una iteración. "
                 "Los hallazgos manuales solo se cierran con estado `resolved` explícito; "
                 "los del analizador se cierran cuando dejan de reproducirse."), "",
                 "| Iteración | Declarados | Detectados | Nuevos | Resueltos | Abiertos | Gate |",
                 "|---:|---:|---:|---:|---:|---:|:---:|"]
        for item in history["iterations"]:
            status = "PASS" if item["evaluation"]["passed"] else "BLOCKED"
            lines.append(f"| {item['iteration']} | {item['declared_count']} | {item['analyzer_detected_count']} | "
                         f"{len(item['new_findings'])} | {len(item['resolved_findings'])} | "
                         f"{item['open_count']} | {status} |")
        for item in history["iterations"]:
            lines.extend(["", f"## Iteración {item['iteration']} ({item['recorded_at']})", "",
                          f"Base: `{item['base']}`. Ficheros analizados: {len(item['analyzed_files'])}.", ""])
            legacy = item["evaluation"].get("legacy_baseline", [])
            if legacy:
                lines.extend(["### Deuda legacy sin regresión", "", *[f"- `{finding_id}`" for finding_id in legacy], ""])
            exceptions = item["evaluation"].get("approved_exceptions", [])
            if exceptions:
                lines.extend(["### Excepciones aprobadas", ""])
                lines.extend([f"- `{exception['id']}`: {exception['justification']} (aprobado por "
                              f"{exception['approved_by']}; caduca {exception['expires_at']}; "
                              f"aprobación `{exception['approval_id']}`)." for exception in exceptions])
                lines.append("")
            if item["new_findings"]:
                lines.extend(["### Nuevos", ""])
                lines.extend(self._finding_lines(item["new_findings"]))
            if item["resolved_findings"]:
                lines.extend(["### Resueltos en esta iteración", ""])
                lines.extend(self._finding_lines(item["resolved_findings"], resolution=True))
            open_findings = [finding for finding in item["findings"] if finding["status"] == "open"]
            lines.extend(["### Abiertos al cierre", ""])
            lines.extend(self._finding_lines(open_findings) if open_findings else ["- Ninguno."])
        return "\n".join(lines) + "\n"

    @staticmethod
    def _finding_lines(findings: list[dict[str, Any]], resolution: bool = False) -> list[str]:
        result = []
        for finding in findings:
            location = f"{finding.get('file', '?')}:{finding.get('line', '?')}"
            suffix = f" (cierre: {finding.get('resolution', 'explicit')})" if resolution else ""
            result.append(f"- **{finding['severity']} {finding.get('rule', '')}** `{location}`: "
                          f"{finding['message']}{suffix}")
        return result
