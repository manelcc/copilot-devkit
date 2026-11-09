"""Ejecuta fichas de prueba (plan de INIT) sobre un dispositivo Android y construye el informe de QA.

Cada ficha produce un caso compatible con `qa.validate_report`, con la evidencia capturada
(logcat, capturas, layout, traza Perfetto) y el resultado de las acciones pedidas al usuario.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from devtools.runtime.errors import DevkitRuntimeError, PolicyViolation

DEFAULT_POLL_S = 2.0
DEFAULT_TRACE_S = 15
Notify = Callable[[str, int], None]


class _StepFailure(Exception):
    def __init__(self, message: str, classification: str = "product_defect") -> None:
        super().__init__(message)
        self.classification = classification


class CardExecutor:
    """Un ejecutor por dispositivo y app; `sleep` y `monotonic` son inyectables para tests."""

    def __init__(self, runner: Any, device: str, app_id: str, evidence_dir: Path, notify: Notify,
                 sleep: Callable[[float], None] = time.sleep, monotonic: Callable[[], float] = time.monotonic,
                 poll_s: float = DEFAULT_POLL_S, trace_seconds: int = DEFAULT_TRACE_S,
                 human_participant: str | None = None) -> None:
        for needed in ("logcat", "clear_logcat", "launch"):
            if not hasattr(runner, needed):
                raise PolicyViolation("el runner no soporta fichas de prueba (solo Android)")
        self._runner, self._device, self._app_id = runner, device, app_id
        self._evidence_dir, self._notify = Path(evidence_dir), notify
        self._sleep, self._monotonic, self._poll_s, self._trace_s = sleep, monotonic, poll_s, trace_seconds
        self._human_participant = human_participant

    def run(self, card: dict[str, Any]) -> dict[str, Any]:
        case_dir = self._evidence_dir / card["id"]
        case_dir.mkdir(parents=True, exist_ok=True)
        started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        mode = {"full": "automated", "assisted": "assisted", "manual": "manual"}[card["automation"]]
        case: dict[str, Any] = {"case_id": card["id"], "ac_refs": card["ac_refs"], "status": "passed",
                                "execution_mode": mode, "runner": {"name": "devkit-qa-android-card-runner",
                                "version": "0.1.0"}, "started_at": started_at,
                                "steps": [], "user_actions": [], "commands": [], "artifacts": [],
                                "artifact_hashes": {}}
        if mode == "assisted":
            case["human_participant"] = self._human_participant
        wanted = set(card.get("evidence", []))
        tracer = self._start_trace(case_dir, case) if "trace" in wanted else None
        self._runner.clear_logcat(self._device)
        try:
            for index, step in enumerate(card["steps"]):
                self._step(step, index, case, case_dir)
        except _StepFailure as failure:
            case.update(status="failed", error=str(failure), classification=failure.classification)
        except DevkitRuntimeError as exc:
            case.update(status="failed", error=str(exc), classification="environment")
        finally:
            self._collect(card, case, case_dir, wanted, tracer)
            trace = {"case_id": card["id"], "status": case["status"], "steps": case["steps"],
                     "commands": case["commands"], "user_actions": case["user_actions"],
                     "error": case.get("error")}
            self._save(case_dir / "execution.json", json.dumps(trace, ensure_ascii=False, indent=2), case)
            case["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return case

    def _step(self, step: dict[str, Any], index: int, case: dict[str, Any], case_dir: Path) -> None:
        kind = step["kind"]
        record = {"index": index, "kind": kind, "status": "passed"}
        if step.get("flow"):
            record["flow"] = step["flow"]
        case["steps"].append(record)
        try:
            if kind == "action":
                self._action(step, index, case, case_dir)
            elif kind == "assert":
                self._assert(step, case)
            else:
                self._user_action(step, case, record)
        except _StepFailure:
            record["status"] = "failed"
            raise

    def _action(self, step: dict[str, Any], index: int, case: dict[str, Any], case_dir: Path) -> None:
        do, args = step["do"], [str(a) for a in step.get("args", [])]
        case["commands"].append(" ".join([do, *args]))
        if do == "text":
            args = [self._resolve_env(a) for a in args]
        if do == "launch":
            self._runner.launch(self._device, self._app_id)
        elif do in ("tap", "swipe", "text", "keyevent"):
            self._runner.input(self._device, do, *args)
        elif do == "layout":
            self._save(case_dir / f"layout-step{index}.json", self._runner.ui_state(self._device), case)
        elif do == "wait":
            self._sleep(float(args[0]) if args else 1.0)
        elif do == "capture":
            destination = self._runner.capture(self._device, case_dir / f"step{index}.png")
            self._record_artifact(destination, case)

    @staticmethod
    def _resolve_env(value: str) -> str:
        """`env:NOMBRE` se resuelve al ejecutar (credenciales de prueba); en el informe queda sin resolver."""
        if not value.startswith("env:"):
            return value
        resolved = os.environ.get(value[4:])
        if resolved is None:
            raise _StepFailure(f"falta la variable de entorno {value[4:]} para el paso de texto", "environment")
        return resolved

    def _assert(self, step: dict[str, Any], case: dict[str, Any]) -> None:
        check, expect = step["check"], step["expect"]
        if check == "screen_matches":
            raise _StepFailure("screen_matches requiere comparación visual: usa una ficha manual", "invalid_test")
        source = self._runner.ui_state(self._device) if check.startswith("layout") else self._runner.logcat(self._device)
        present = expect in source
        if check.endswith("_contains") and not present:
            raise _StepFailure(f"{check}: no se encontró {expect!r}")
        if check.endswith(("_absent")) and present:
            raise _StepFailure(f"{check}: aparece {expect!r}")

    def _user_action(self, step: dict[str, Any], case: dict[str, Any], record: dict[str, Any]) -> None:
        signal, timeout = step["signal"], int(step["timeout_s"])
        try:
            pattern = re.compile(signal["pattern"])
        except re.error as exc:
            raise _StepFailure(f"signal.pattern inválido: {exc}", "invalid_test") from exc
        self._notify(step["instruction"], timeout)
        started = self._monotonic()
        while True:
            haystack = (self._runner.logcat(self._device) if signal["source"] == "logcat"
                        else self._runner.ui_state(self._device))
            waited = round(self._monotonic() - started, 1)
            if pattern.search(haystack):
                case["user_actions"].append({"instruction": step["instruction"], "outcome": "confirmed",
                                             "waited_s": waited})
                return
            if waited >= timeout:
                case["user_actions"].append({"instruction": step["instruction"], "outcome": "timeout",
                                             "waited_s": waited})
                record["status"] = "failed"
                raise _StepFailure(f"la acción del usuario no se detectó en {timeout} s", "environment")
            self._sleep(self._poll_s)

    def _start_trace(self, case_dir: Path, case: dict[str, Any]) -> threading.Thread | None:
        if not hasattr(self._runner, "collect_trace"):
            return None
        destination = case_dir / "trace.pftrace"

        def capture() -> None:
            try:
                self._runner.collect_trace(self._device, destination, self._trace_s)
                self._record_artifact(destination, case)
            except DevkitRuntimeError as exc:
                case.setdefault("evidence_errors", []).append(f"trace: {exc}")

        thread = threading.Thread(target=capture, daemon=True)
        thread.start()
        return thread

    def _collect(self, card: dict[str, Any], case: dict[str, Any], case_dir: Path, wanted: set[str],
                 tracer: threading.Thread | None) -> None:
        """Evidencia final; en un fallo se captura siempre logcat y pantalla para poder reproducir."""
        failed = case["status"] == "failed"
        collectors: list[tuple[str, Callable[[], None]]] = []
        collectors.append(("logcat", lambda: self._save(case_dir / "logcat.txt", self._runner.logcat(self._device), case)))
        if "layout" in wanted or failed:
            collectors.append(("layout", lambda: self._save(case_dir / "layout.json", self._runner.ui_state(self._device), case)))
        if "screenshot" in wanted or failed:
            collectors.append(("screenshot", lambda: self._record_artifact(
                self._runner.capture(self._device, case_dir / "final.png"), case)))
        for name, collect in collectors:
            try:
                collect()
            except DevkitRuntimeError as exc:
                case.setdefault("evidence_errors", []).append(f"{name}: {exc}")
        if tracer is not None:
            tracer.join(timeout=self._trace_s + 90)

    def _save(self, path: Path, text: str, case: dict[str, Any]) -> None:
        path.write_text(text, encoding="utf-8")
        self._record_artifact(path, case)

    def _record_artifact(self, path: Path, case: dict[str, Any]) -> None:
        root = self._evidence_dir.parent.resolve()
        destination = Path(path).resolve()
        relative = destination.relative_to(root).as_posix()
        case["artifacts"].append(relative)
        case["artifact_hashes"][relative] = hashlib.sha256(destination.read_bytes()).hexdigest()


def select_cards(cards: list[dict[str, Any]], only: tuple[str, ...], allow_assisted: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Separa fichas ejecutables de las omitidas (con motivo): solo las de dispositivo y automatizables."""
    runnable: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for card in cards:
        if only and card["id"] not in only:
            continue
        reason = None
        if card["device"] == "none":
            reason = "ficha sin dispositivo: requiere un runner de integración no disponible en este ejecutor Android"
        elif card["automation"] == "manual":
            reason = "requiere ejecución y atestación manual mediante `devtools qa attest`"
        elif card["automation"] == "assisted" and not allow_assisted:
            reason = "requiere usuario presente: reejecuta con --assisted cuando esté listo"
        if reason:
            status = "pending_human" if card["automation"] in ("assisted", "manual") else "skipped"
            skipped.append({"case_id": card["id"], "ac_refs": card["ac_refs"], "execution_mode":
                            {"full": "automated", "assisted": "assisted", "manual": "manual"}[card["automation"]],
                            "status": status, "reason": reason, "steps": [], "artifacts": [], "artifact_hashes": {}})
        else:
            runnable.append(card)
    return runnable, skipped


def build_report(meta: dict[str, str], cases: list[dict[str, Any]]) -> dict[str, Any]:
    return {**meta, "cases": cases}


def render_markdown(report: dict[str, Any], run_id: str) -> str:
    """Informe legible: resultado por ficha, acciones del usuario y enlaces a la evidencia."""
    counts = {s: sum(1 for c in report["cases"] if c.get("status") == s)
              for s in ("passed", "failed", "pending_human", "skipped")}
    lines = [f"# Informe de QA — run `{run_id}`", "",
             f"- Build/árbol: `{report['build_sha']}` · entorno `{report.get('environment_id', 'sin identificar')}` "
             f"· target `{report.get('target_version', 'sin versión')}` · {report['os']} · {report['device']} · seed `{report['seed']}`",
             f"- Resultado: {counts['passed']} ok, {counts['failed']} fallos, "
             f"{counts['pending_human']} pendientes de persona, {counts['skipped']} omitidas", "",
             "| Ficha | AC | Estado | Modalidad | Clasificación | Acciones de usuario |", "|---|---|---|---|---|---|"]
    for case in report["cases"]:
        actions = ", ".join(f"{a['outcome']} ({a['waited_s']} s)" for a in case.get("user_actions", [])) or "-"
        lines.append(f"| `{case['case_id']}` | {', '.join(case.get('ac_refs', []))} | {case['status']} | "
                     f"{case.get('execution_mode', '-')} | {case.get('classification', '-')} | {actions} |")
    for case in report["cases"]:
        details = [f"- Motivo: {case['reason']}"] if case.get("reason") else []
        if case.get("error"):
            details.append(f"- Error: {case['error']}")
        attestation = case.get("attestation")
        if attestation:
            channel = attestation.get("decided_by", {}).get("channel", "terminal")
            details.append(f"- Atestacion manual: {attestation.get('actor', '-')} "
                           f"({channel}, {attestation.get('timestamp', '-')}); "
                           f"aprobacion {attestation.get('approval_id', 'confirmacion interactiva')}")
        details += [f"- Evidencia: `{a}` (SHA-256 `{case.get('artifact_hashes', {}).get(a, 'sin hash')}`)"
                    for a in case.get("artifacts", [])]
        details += [f"- Evidencia no capturada: {e}" for e in case.get("evidence_errors", [])]
        if details:
            lines += ["", f"## {case['case_id']}", *details]
    return "\n".join(lines) + "\n"
