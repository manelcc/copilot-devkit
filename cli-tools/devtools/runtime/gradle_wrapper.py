"""Lectura conservadora del wrapper y comprobación de su caché para modo offline."""
from __future__ import annotations

import hashlib
import re
import subprocess
import zlib
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile


class GradleWrapperError(ValueError):
    pass


_ASSIGNMENT = re.compile(r"(?<![A-Za-z0-9_])DEFAULT_JVM_OPTS[ \t]*\+?=")
_LITERAL_ASSIGNMENT = re.compile(r"[ \t]*DEFAULT_JVM_OPTS='([^'\r\n]*)'[ \t]*")
_JVM_TOKEN = re.compile(r"-[-A-Za-z0-9_./:=+,@ ]+")
_OFFLINE_JVM_TOKEN = re.compile(
    r"(?:-X(?:ms|mx|ss)[0-9]+[kKmMgG]?|-Dfile\.encoding=[A-Za-z0-9._-]+)"
)
_PROPERTY = re.compile(r"([A-Za-z][A-Za-z0-9_.-]*)[ \t]*=[ \t]*(\S*)")
_DISTRIBUTION_URL = re.compile(
    r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?/"
    r"(?:[A-Za-z0-9._~-]+/)*(gradle-[A-Za-z0-9._-]+-(?:bin|all)\.zip)"
)
_LAUNCHER = re.compile(r"gradle-launcher-.*\.jar")
_JAVA_PROBE_TIMEOUT = 30
_MAX_LAUNCHER_BYTES = 64 * 1024 * 1024
_LAUNCHER_CLASSES = (
    "org/gradle/launcher/bootstrap/EntryPoint.class", "org/gradle/launcher/GradleMain.class",
)


def literal_jvm_options(script: Path) -> list[str]:
    try:
        content = script.read_bytes().decode("utf-8")
    except (OSError, UnicodeError) as exc:
        raise GradleWrapperError(f"no se pudo leer gradlew para obtener DEFAULT_JVM_OPTS: {exc}") from exc
    assignments = [
        line for line in content.split("\n")
        if not line.lstrip(" \t").startswith("#") and _ASSIGNMENT.search(line)
    ]
    if len(assignments) != 1:
        raise GradleWrapperError("DEFAULT_JVM_OPTS debe tener una única asignación literal")
    match = _LITERAL_ASSIGNMENT.fullmatch(assignments[0])
    if match is None:
        raise GradleWrapperError("DEFAULT_JVM_OPTS usa una asignación no literal o ambigua")
    value = match.group(1)
    options = []
    index = 0
    while index < len(value):
        while index < len(value) and value[index] in " \t":
            index += 1
        if index == len(value):
            break
        if value[index] == '"':
            end = value.find('"', index + 1)
            if end < 0:
                raise GradleWrapperError("DEFAULT_JVM_OPTS contiene comillas sin cerrar")
            token = value[index + 1:end]
            index = end + 1
            if index < len(value) and value[index] not in " \t":
                raise GradleWrapperError("DEFAULT_JVM_OPTS concatena fragmentos ambiguos")
        else:
            end = index
            while end < len(value) and value[end] not in " \t":
                end += 1
            token = value[index:end]
            index = end
        if not _JVM_TOKEN.fullmatch(token):
            raise GradleWrapperError("DEFAULT_JVM_OPTS contiene sintaxis o caracteres no admitidos")
        options.append(token)
    return options


def _properties(path: Path) -> dict[str, str]:
    try:
        content = path.read_bytes().decode("iso-8859-1")
    except OSError as exc:
        raise GradleWrapperError(f"offline: no se pudo leer {path.name}: {exc}") from exc
    if any(ord(char) > 126 or (ord(char) < 32 and char not in "\t\r\n") for char in content):
        raise GradleWrapperError("offline: caracteres no ASCII o de control en gradle-wrapper.properties")
    result: dict[str, str] = {}
    for line in content.split("\n"):
        line = line.removesuffix("\r")
        if "\r" in line:
            raise GradleWrapperError("offline: salto de línea no admitido en gradle-wrapper.properties")
        line = line.lstrip(" \t")
        if not line or line.startswith(("#", "!")):
            continue
        match = _PROPERTY.fullmatch(line)
        if match is None:
            raise GradleWrapperError("offline: sintaxis ambigua en gradle-wrapper.properties")
        key, value = match.groups()
        if key in result:
            raise GradleWrapperError(f"offline: propiedad repetida en gradle-wrapper.properties: {key}")
        if "\\" in value:
            if key != "distributionUrl" or not value.startswith(r"https\://") or value.count("\\") != 1:
                raise GradleWrapperError(f"offline: escape no admitido en la propiedad {key}")
            value = "https://" + value[len(r"https\://"):]
        result[key] = value
    return result


def _distribution(properties: dict[str, str]) -> tuple[str, str]:
    defaults = {
        "distributionBase": "GRADLE_USER_HOME", "distributionPath": "wrapper/dists",
        "zipStoreBase": "GRADLE_USER_HOME", "zipStorePath": "wrapper/dists",
    }
    if any(properties.get(key, default) != default for key, default in defaults.items()):
        raise GradleWrapperError("offline: solo se admite la ubicación estándar GRADLE_USER_HOME/wrapper/dists")
    url = properties.get("distributionUrl", "")
    match = _DISTRIBUTION_URL.fullmatch(url)
    if match is None or any(part in (".", "..") for part in url.split("/")):
        raise GradleWrapperError("offline: distributionUrl no es una URL HTTPS literal admitida")
    return url, match.group(1)


def _base36(number: int) -> str:
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    result = ""
    while number:
        number, remainder = divmod(number, 36)
        result = digits[remainder] + result
    return result or "0"


def _check_offline_arguments(options: list[str], args: tuple[str, ...]) -> None:
    if any(_OFFLINE_JVM_TOKEN.fullmatch(option) is None for option in options):
        raise GradleWrapperError(
            "offline: DEFAULT_JVM_OPTS solo admite -Xms/-Xmx/-Xss y -Dfile.encoding literales"
        )
    for arg in args:
        if arg.startswith("--"):
            name = arg.split("=", 1)[0]
            if (name in {"--gradle-user-home", "--system-prop", "--no-offline"}
                    or (name == "--offline" and arg != "--offline")):
                raise GradleWrapperError(f"offline: opción de Gradle no admitida para comprobar la caché: {name}")
        elif arg.startswith("-") and any(flag in arg[1:] for flag in ("g", "D")):
            raise GradleWrapperError("offline: opciones cortas -g/-D o combinadas no admitidas")


def _user_home(java: str, cwd: Path, env: dict[str, str], evidence: dict[str, Any]) -> Path:
    if "GRADLE_USER_HOME" in env:
        if not env["GRADLE_USER_HOME"]:
            raise GradleWrapperError("offline: GRADLE_USER_HOME vacío es ambiguo")
        value = Path(env["GRADLE_USER_HOME"])
        evidence["home_source"] = "GRADLE_USER_HOME"
        return (value if value.is_absolute() else cwd / value).resolve()
    argv = [java, "-XshowSettings:properties", "-version"]
    probe: dict[str, Any] = {"argv": argv, "outcome": "not_runnable", "exit_code": None}
    evidence["java_user_home_probe"] = probe
    try:
        done = subprocess.run(
            argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=_JAVA_PROBE_TIMEOUT,
            stdin=subprocess.DEVNULL, errors="replace", check=False,
        )
    except subprocess.TimeoutExpired as exc:
        probe["outcome"] = "timeout"
        raise GradleWrapperError("offline: la consulta Java de user.home agotó el tiempo") from exc
    except OSError as exc:
        raise GradleWrapperError(f"offline: no se pudo consultar user.home: {type(exc).__name__}") from exc
    probe["exit_code"] = done.returncode
    probe["outcome"] = "passed" if done.returncode == 0 else "failed"
    matches = re.findall(r"^[ \t]*user\.home = (.+)$", done.stdout + "\n" + done.stderr, re.MULTILINE)
    if done.returncode != 0 or len(matches) != 1 or not Path(matches[0]).is_absolute():
        raise GradleWrapperError("offline: Java no proporcionó un user.home absoluto y único")
    evidence["home_source"] = "java.user.home"
    return (Path(matches[0]) / ".gradle").resolve()


def _check_launcher(path: Path) -> None:
    try:
        with ZipFile(path) as archive:
            names = archive.namelist()
            if (sum(entry.file_size for entry in archive.infolist()) > _MAX_LAUNCHER_BYTES
                    or "META-INF/MANIFEST.MF" not in names
                    or not any(name in names for name in _LAUNCHER_CLASSES)
                    or archive.testzip() is not None):
                raise GradleWrapperError(f"offline: gradle-launcher incompleto o corrupto: {path}")
    except (OSError, BadZipFile, EOFError, RuntimeError, NotImplementedError, zlib.error) as exc:
        raise GradleWrapperError(f"offline: gradle-launcher no es un JAR legible: {path}") from exc


def offline_cache(
    jar: Path, java: str, cwd: Path, env: dict[str, str], options: list[str], args: tuple[str, ...],
) -> tuple[dict[str, Any], str | None]:
    evidence: dict[str, Any] = {"status": "blocked"}
    try:
        _check_offline_arguments(options, args)
        if jar.resolve() != jar:
            raise GradleWrapperError("offline: el JAR del wrapper no puede atravesar enlaces")
        url, filename = _distribution(_properties(jar.with_suffix(".properties")))
        evidence["distribution_url"] = url
        home = _user_home(java, cwd, env, evidence)
        evidence["gradle_user_home"] = str(home)
        digest = hashlib.md5(url.encode("ascii"), usedforsecurity=False).digest()
        cache = home / "wrapper" / "dists" / filename.removesuffix(".zip") / _base36(int.from_bytes(digest, "big"))
        marker = cache / f"{filename}.ok"
        evidence["marker"] = str(marker)
        if not cache.is_dir() or not marker.is_file():
            raise GradleWrapperError(f"offline: distribución o marcador .ok ausente en la caché: {cache}")
        directories = [item for item in cache.iterdir() if item.is_dir()]
        if len(directories) != 1:
            raise GradleWrapperError(f"offline: la distribución en caché no tiene un único directorio: {cache}")
        library = directories[0] / "lib"
        launchers = [item for item in library.iterdir() if _LAUNCHER.fullmatch(item.name)]
        if len(launchers) != 1 or not launchers[0].is_file():
            raise GradleWrapperError(f"offline: falta un único gradle-launcher en la distribución: {library}")
        _check_launcher(launchers[0])
        evidence.update({"status": "ready", "distribution_dir": str(directories[0]), "launcher": str(launchers[0])})
        return evidence, None
    except (OSError, ValueError, RuntimeError) as exc:
        message = str(exc) if isinstance(exc, GradleWrapperError) else f"offline: caché inaccesible: {exc}"
        evidence["reason"] = message
        return evidence, message
