"""Puerto `DeviceRunnerPort` y adaptadores Android (CLI `android` + adb) e iOS (simctl, xcodebuild) — WP-07.4/07.5."""
from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from devtools.runtime.baseline import scrubbed_environment
from devtools.runtime.errors import PolicyViolation
from devtools.runtime.redact import redact

DEFAULT_TIMEOUT = 120
# (argv, timeout) -> (exit_code, stdout); sin shell. Inyectable para tests y para entornos sin herramientas.
Exec = Callable[[list[str], int], tuple[int, str]]
ADB_INPUT_ALLOWED = ("tap", "swipe", "text", "keyevent")
_APP_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")
_TRACE_REMOTE = "/data/misc/perfetto-traces/devkit-trace.pftrace"
_TRACE_CATEGORIES = ("sched", "freq", "idle", "am", "wm", "gfx", "view", "binder_driver", "input", "res")
MAX_TRACE_SECONDS = 60
_EMULATOR_STATE = "device.json"


def subprocess_exec(argv: list[str], timeout: int = DEFAULT_TIMEOUT) -> tuple[int, str]:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                              check=False,
                              env=scrubbed_environment(dict(os.environ)), errors="replace")
    except FileNotFoundError:
        return 127, f"ejecutable no encontrado: {argv[0]}"
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    return done.returncode, done.stdout + done.stderr


class DeviceRunnerPort(Protocol):
    def list(self) -> list[str]: ...
    def provision(self, profile: str) -> str: ...
    def install_and_run(self, device: str, artifact: str, app_id: str) -> None: ...
    def ui_state(self, device: str) -> str: ...
    def capture(self, device: str, destination: Path) -> Path: ...
    def input(self, device: str, kind: str, *args: str) -> None: ...
    def teardown(self, device: str) -> None: ...


class _Base:
    PLATFORM = ""

    def __init__(self, run: Exec, state_dir: Path | None = None) -> None:
        self._run = run
        self._state = Path(state_dir) / _EMULATOR_STATE if state_dir else None

    def _do(self, argv: list[str], timeout: int = DEFAULT_TIMEOUT) -> str:
        code, out = self._run(argv, timeout)
        if code != 0:
            raise PolicyViolation(f"{argv[0]} {argv[1] if len(argv) > 1 else ''} falló ({code}): {redact(out[-200:])[0]}")
        return out

    def _remember(self, device: str) -> None:
        if self._state:
            self._state.parent.mkdir(parents=True, exist_ok=True)
            self._state.write_text(json.dumps({"platform": self.PLATFORM, "device": device}), encoding="utf-8")

    def _forget(self) -> None:
        if self._state and self._state.is_file():
            self._state.unlink()

    def pending_device(self) -> dict[str, str] | None:
        return json.loads(self._state.read_text(encoding="utf-8")) if self._state and self._state.is_file() else None


class AndroidRunner(_Base):
    """Emulador efímero por run; `input` limitado a una lista blanca de acciones de adb."""

    PLATFORM = "android"

    def list(self) -> list[str]:
        out = self._do(["android", "emulator", "list"])
        return [line.strip() for line in out.splitlines() if line.strip()]

    def provision(self, profile: str) -> str:
        self._do(["android", "emulator", "create", "--profile", profile])
        self._do(["android", "emulator", "start", profile], timeout=300)
        self._remember(profile)
        return profile

    def install_and_run(self, device: str, artifact: str, app_id: str) -> None:
        self._do(["android", "run", "--apks", artifact, "--device", device], timeout=300)

    def ui_state(self, device: str) -> str:
        return redact(self._do(["android", "layout", "--device", device]))[0]

    def capture(self, device: str, destination: Path) -> Path:
        self._do(["android", "screen", "capture", "--device", device, "--output", str(destination)])
        return destination

    def input(self, device: str, kind: str, *args: str) -> None:
        if kind not in ADB_INPUT_ALLOWED:
            raise PolicyViolation(f"adb shell input '{kind}' no permitido (lista blanca: {list(ADB_INPUT_ALLOWED)})")
        self._do(["adb", "-s", device, "shell", "input", kind, *args])

    def launch(self, device: str, app_id: str) -> None:
        if not _APP_ID_RE.match(app_id):
            raise PolicyViolation(f"applicationId inválido: {app_id!r}")
        self._do(["adb", "-s", device, "shell", "monkey", "-p", app_id, "-c", "android.intent.category.LAUNCHER", "1"])

    def clear_logcat(self, device: str) -> None:
        self._do(["adb", "-s", device, "logcat", "-c"])

    def logcat(self, device: str) -> str:
        """Volcado del buffer actual de logcat, con secretos ocultos."""
        return redact(self._do(["adb", "-s", device, "logcat", "-d", "-v", "threadtime"]))[0]

    def collect_trace(self, device: str, destination: Path, seconds: int = 10) -> Path:
        """Traza Perfetto de duración acotada; se descarga a `destination` (no se redacta: es binaria)."""
        window = max(1, min(int(seconds), MAX_TRACE_SECONDS))
        self._do(["adb", "-s", device, "shell", "perfetto", "-o", _TRACE_REMOTE, "-t", f"{window}s",
                  *_TRACE_CATEGORIES], timeout=window + 60)
        destination.parent.mkdir(parents=True, exist_ok=True)
        self._do(["adb", "-s", device, "pull", _TRACE_REMOTE, str(destination)])
        return destination

    def teardown(self, device: str) -> None:
        self._do(["android", "emulator", "stop", device])
        self._do(["android", "emulator", "remove", device])
        self._forget()


class IosRunner(_Base):
    """Simulador con `simctl`; los tests XCUITest se lanzan con `xcodebuild test` (no verificado en entorno real)."""

    PLATFORM = "ios"

    def list(self) -> list[str]:
        return [line.strip() for line in self._do(["xcrun", "simctl", "list", "devices", "available"]).splitlines()
                if line.strip()]

    def provision(self, profile: str) -> str:
        udid = self._do(["xcrun", "simctl", "create", f"devkit-{profile}", profile]).strip()
        self._do(["xcrun", "simctl", "boot", udid], timeout=300)
        self._remember(udid)
        return udid

    def install_and_run(self, device: str, artifact: str, app_id: str) -> None:
        self._do(["xcrun", "simctl", "install", device, artifact])
        self._do(["xcrun", "simctl", "launch", device, app_id])

    def ui_state(self, device: str) -> str:
        raise PolicyViolation("iOS no ofrece volcado de UI por CLI: usar XCUITest (T1/T2); T3 solo en local (ADR-012)")

    def capture(self, device: str, destination: Path) -> Path:
        self._do(["xcrun", "simctl", "io", device, "screenshot", str(destination)])
        return destination

    def input(self, device: str, kind: str, *args: str) -> None:
        raise PolicyViolation("iOS: la interacción se hace dentro de los tests XCUITest, no por CLI")

    def teardown(self, device: str) -> None:
        self._do(["xcrun", "simctl", "shutdown", device])
        self._do(["xcrun", "simctl", "delete", device])
        self._forget()

    def run_tests(self, scheme: str, destination: str, result_bundle: Path) -> str:
        return self._do(["xcodebuild", "test", "-scheme", scheme, "-destination", destination,
                         "-resultBundlePath", str(result_bundle)], timeout=1800)


def runner_for(platform: str, run: Exec | None = None, state_dir: Path | None = None) -> Any:
    runners = {"android": AndroidRunner, "ios": IosRunner}
    if platform not in runners:
        raise PolicyViolation(f"plataforma sin runner: {platform!r} (android, ios)")
    return runners[platform](run or subprocess_exec, state_dir)


def cleanup_pending(run_dir: Path, run: Exec | None = None) -> dict[str, str] | None:
    """Elimina el emulador/simulador efímero que un run dejó provisionado (se usa en `run abort`)."""
    state = Path(run_dir) / "qa"
    marker = state / _EMULATOR_STATE
    if not marker.is_file():
        return None
    info = json.loads(marker.read_text(encoding="utf-8"))
    try:
        runner_for(info["platform"], run, state).teardown(info["device"])
    except PolicyViolation:
        marker.unlink(missing_ok=True)  # el aviso queda al operador; no se reintenta indefinidamente
        return {**info, "cleaned": "false"}
    return {**info, "cleaned": "true"}
