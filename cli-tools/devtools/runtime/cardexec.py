"""Ejecuta fichas de prueba (plan de INIT) sobre un dispositivo Android y construye el informe de QA.

Cada ficha produce un caso compatible con `qa.validate_report`, con la evidencia capturada
(logcat, capturas, layout, traza Perfetto) y el resultado de las acciones pedidas al usuario.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from devtools.runtime.errors import DevkitRuntimeError, PolicyViolation
from devtools.runtime.plan import plan_hash
from devtools.runtime.redact import redact

DEFAULT_POLL_S = 2.0
DEFAULT_TRACE_S = 15
MAX_HTTP_RESPONSE_BYTES = 1_000_000
SENSITIVE_JSON_KEY = re.compile(r"(?i)(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)")
Notify = Callable[[str, int], None]


class _StepFailure(Exception):
    def __init__(self, message: str, classification: str = "product_defect") -> None:
        super().__init__(message)
        self.classification = classification


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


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
                                "card_hash": plan_hash(card),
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
            trace = {"case_id": card["id"], "card_hash": case["card_hash"],
                     "status": case["status"], "steps": case["steps"],
                     "commands": case["commands"], "user_actions": case["user_actions"],
                     "error": case.get("error")}
            self._save(case_dir / "execution.json", json.dumps(trace, ensure_ascii=False, indent=2), case)
            case["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return case

    def _step(self, step: dict[str, Any], index: int, case: dict[str, Any], case_dir: Path) -> None:
        kind = step["kind"]
        record = {"index": index, "kind": kind, "step_hash": plan_hash(step), "status": "passed"}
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


class HttpCardExecutor:
    """Ejecuta fichas declarativas HTTP contra un host de QA permitido por el proyecto."""

    def __init__(self, base_url: str, allowed_hosts: set[str], evidence_dir: Path,
                 open_url: Callable[..., Any] | None = None) -> None:
        parsed = urlsplit(base_url)
        hostname = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or not hostname or parsed.username or parsed.password \
                or parsed.query or parsed.fragment or parsed.netloc.lower() not in allowed_hosts:
            raise PolicyViolation("base URL HTTP inválida o su host no figura en qa.http.allowed_hosts")
        self._base_url = base_url.rstrip("/") + "/"
        self._evidence_dir = Path(evidence_dir)
        self._open_url = open_url or build_opener(_NoRedirectHandler()).open
        self._allowed_hosts = allowed_hosts

    def run(self, card: dict[str, Any]) -> dict[str, Any]:
        case_dir = self._evidence_dir / card["id"]
        case_dir.mkdir(parents=True, exist_ok=True)
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        case: dict[str, Any] = {
            "case_id": card["id"], "ac_refs": card["ac_refs"], "status": "passed",
            "card_hash": plan_hash(card),
            "execution_mode": "automated", "runner": {"name": "devkit-qa-http-card-runner", "version": "0.1.0"},
            "started_at": started, "steps": [], "commands": [], "artifacts": [], "artifact_hashes": {},
        }
        secrets: set[str] = set()
        transcript: list[dict[str, Any]] = []
        response: tuple[int, Any] | None = None
        try:
            for index, step in enumerate(card["steps"]):
                record = {"index": index, "kind": step["kind"], "step_hash": plan_hash(step), "status": "passed"}
                case["steps"].append(record)
                try:
                    if step["kind"] == "http_request":
                        response = self._request(step, secrets, transcript)
                    else:
                        if response is None:
                            raise _StepFailure("no hay respuesta HTTP que verificar", "invalid_test")
                        self._assert_http(step, response)
                except _StepFailure as failure:
                    record["status"] = "failed"
                    raise failure
        except _StepFailure as failure:
            case.update(status="failed", error=self._sanitize(str(failure), secrets),
                        classification=failure.classification)
        finally:
            safe_transcript = self._sanitize_json(transcript, secrets)
            content = json.dumps(safe_transcript, ensure_ascii=False, indent=2)
            self._save(case_dir / "http-exchange.json", content, case)
            trace = {"case_id": card["id"], "card_hash": case["card_hash"],
                     "status": case["status"], "steps": case["steps"]}
            self._save(case_dir / "execution.json", json.dumps(trace, ensure_ascii=False, indent=2), case)
            case["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return case

    def _request(self, step: dict[str, Any], secrets: set[str],
                 transcript: list[dict[str, Any]]) -> tuple[int, Any]:
        url = urljoin(self._base_url, step["path"].lstrip("/"))
        parsed = urlsplit(url)
        if parsed.netloc.lower() not in self._allowed_hosts or parsed.username or parsed.password \
                or parsed.scheme not in ("http", "https"):
            raise _StepFailure("destino HTTP fuera de los hosts QA autorizados", "invalid_test")
        headers = {"Accept": "application/json"}
        auth_headers = {"x-service-id", "x-timestamp", "x-signature", "x-signature-version", "x-key-id"}
        if "auth" in step and auth_headers & {name.lower() for name in step.get("headers", {})}:
            raise _StepFailure("no se pueden sobrescribir cabeceras reservadas de HMAC v1", "invalid_test")
        for name, value in step.get("headers", {}).items():
            resolved = self._resolve(value, secrets)
            headers[name] = resolved
        body = None
        if "json" in step:
            body = json.dumps(self._resolve_json(step["json"], secrets), ensure_ascii=False, allow_nan=False).encode()
            headers.setdefault("Content-Type", "application/json")
        if "auth" in step:
            auth = step["auth"]
            service_id = self._resolve(auth["service_id"], secrets)
            key_id = self._resolve(auth["key_id"], secrets)
            secret = self._resolve(auth["secret"], secrets)
            query = urlencode(sorted(parse_qsl(parsed.query, keep_blank_values=True)))
            path_and_query = parsed.path or "/"
            if query:
                path_and_query += f"?{query}"
                url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))
            timestamp = str(int(time.time()))
            body_hash = hashlib.sha256(body or b"").hexdigest()
            canonical = "\n".join((step["method"], path_and_query, body_hash, timestamp, service_id))
            signature = base64.b64encode(hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).digest()).decode()
            headers.update({
                "X-Service-Id": service_id, "X-Key-Id": key_id, "X-Timestamp": timestamp,
                "X-Signature-Version": "v1", "X-Signature": signature,
            })
        request = Request(url, data=body, headers=headers, method=step["method"])
        entry: dict[str, Any] = {"method": step["method"], "path": step["path"]}
        try:
            try:
                result = self._open_url(request, timeout=step.get("timeout_s", 15))
            except HTTPError as exc:
                result = exc
            with result:
                status = result.status
                raw_body = result.read(MAX_HTTP_RESPONSE_BYTES + 1)
                content_type = result.headers.get("Content-Type", "")
        except (URLError, TimeoutError, OSError) as exc:
            raise _StepFailure(f"servicio HTTP no disponible ({type(exc).__name__})", "environment") from exc
        if len(raw_body) > MAX_HTTP_RESPONSE_BYTES:
            raise _StepFailure("la respuesta HTTP supera el límite de evidencia de 1 MB", "environment")
        try:
            decoded = raw_body.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _StepFailure("la respuesta HTTP no es UTF-8 válido", "product_defect") from exc
        try:
            parsed_body = json.loads(decoded) if decoded else None
        except json.JSONDecodeError:
            parsed_body = None
        entry.update(status=status, content_type=content_type, response=parsed_body if parsed_body is not None else decoded)
        transcript.append(entry)
        return status, parsed_body if parsed_body is not None else decoded

    def _assert_http(self, step: dict[str, Any], response: tuple[int, Any]) -> None:
        status, body = response
        check = step["check"]
        if check == "status":
            if status != step["expect"]:
                raise _StepFailure(f"status HTTP esperado {step['expect']}, recibido {status}")
            return
        if not isinstance(body, (dict, list)):
            raise _StepFailure("la respuesta no contiene JSON para la aserción", "product_defect")
        found, value = self._json_path(body, step["path"])
        if check == "json_present" and not found:
            raise _StepFailure(f"no existe el campo JSON {step['path']!r}")
        if check == "json_absent" and found:
            raise _StepFailure(f"el campo JSON {step['path']!r} debía estar ausente")
        if check == "json_equals" and (not found or value != step["expect"] or type(value) is not type(step["expect"])):
            raise _StepFailure(f"el campo JSON {step['path']!r} no coincide con el valor esperado")

    @staticmethod
    def _json_path(value: Any, path: str | list[str | int]) -> tuple[bool, Any]:
        parts: list[str | int] = path.split(".") if isinstance(path, str) else path
        current = value
        for part in parts:
            if isinstance(current, dict) and isinstance(part, str) and part in current:
                current = current[part]
            elif isinstance(current, list) and isinstance(part, int) and not isinstance(part, bool) \
                    and 0 <= part < len(current):
                current = current[part]
            else:
                return False, None
        return True, current

    @staticmethod
    def _resolve(value: str, secrets: set[str]) -> str:
        if not value.startswith("env:"):
            return value
        name = value[4:]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise _StepFailure("la referencia de variable de entorno no es válida", "invalid_test")
        resolved = os.environ.get(name)
        if not resolved:
            raise _StepFailure(f"falta la variable de entorno {name}", "environment")
        secrets.add(resolved)
        return resolved

    def _resolve_json(self, value: Any, secrets: set[str]) -> Any:
        if isinstance(value, str):
            return self._resolve(value, secrets)
        if isinstance(value, list):
            return [self._resolve_json(item, secrets) for item in value]
        if isinstance(value, dict):
            return {key: self._resolve_json(item, secrets) for key, item in value.items()}
        return value

    @staticmethod
    def _sanitize(text: str, secrets: set[str]) -> str:
        safe = text
        for secret in sorted(secrets, key=len, reverse=True):
            if secret:
                safe = safe.replace(secret, "[REDACTED:qa_env]")
        return redact(safe)[0]

    def _sanitize_json(self, value: Any, secrets: set[str]) -> Any:
        if isinstance(value, str):
            return self._sanitize(value, secrets)
        if isinstance(value, list):
            return [self._sanitize_json(item, secrets) for item in value]
        if isinstance(value, dict):
            return {
                self._sanitize(key, secrets): (
                    "[REDACTED:qa_field]" if SENSITIVE_JSON_KEY.search(key)
                    else self._sanitize_json(item, secrets)
                )
                for key, item in value.items()
            }
        return value

    def _save(self, path: Path, text: str, case: dict[str, Any]) -> None:
        path.write_text(text, encoding="utf-8")
        root = self._evidence_dir.parent.resolve()
        relative = path.resolve().relative_to(root).as_posix()
        case["artifacts"].append(relative)
        case["artifact_hashes"][relative] = hashlib.sha256(path.read_bytes()).hexdigest()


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
            skipped.append({"case_id": card["id"], "card_hash": plan_hash(card),
                            "ac_refs": card["ac_refs"], "execution_mode":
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
