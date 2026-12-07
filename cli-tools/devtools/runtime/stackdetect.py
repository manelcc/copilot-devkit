from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from devtools.runtime.access import OP_READ, AccessRules
from devtools.runtime.errors import PolicyViolation
from devtools.runtime.stacks import PROFILES

SCHEMA_VERSION = 1
SKIP_DIRS = frozenset({
    ".git", ".devkit", ".gradle", ".idea", "build", "node_modules", "Pods", "Carthage", "DerivedData",
    ".venv", "venv", "__pycache__", ".build", ".tox", "dist", ".mypy_cache", ".pytest_cache",
})
GRADLE_BUILD_FILES = frozenset({"build.gradle", "build.gradle.kts"})
PYTHON_MARKERS = frozenset({"pyproject.toml", "setup.py", "setup.cfg"})
WEB_MARKERS = frozenset({"package.json", "angular.json"})
MAX_WALKED_FILES = 50_000
MAX_SOURCES_READ = 120
MAX_READ_BYTES = 120_000

_ANDROID_RE = re.compile(r"com\.android\.|android\.application|android\.library|libs\.plugins\.android")
_COMPOSE_BUILD_RE = re.compile(r"androidx\.compose|compose\s*=\s*true|compose\s+true|libs\.plugins\.compose")
_CMP_RE = re.compile(r"org\.jetbrains\.compose|composemultiplatform|compose\.multiplatform", re.IGNORECASE)
_PY_SERVICE_RE = re.compile(r"\b(fastapi|django|flask)\b", re.IGNORECASE)


@dataclass
class _Module:
    family: str
    root: str
    markers: list[str] = field(default_factory=list)
    sources: dict[str, list[str]] = field(default_factory=dict)
    layouts: int = 0
    storyboards: int = 0
    languages: dict[str, int] = field(default_factory=dict)
    source_dirs: set[str] = field(default_factory=set)


def _read(path: Path) -> str:
    try:
        with path.open("rb") as handle:
            return handle.read(MAX_READ_BYTES).decode("utf-8", errors="ignore")
    except OSError:
        return ""


def _family_of(name: str) -> str | None:
    if name in WEB_MARKERS:
        return "web"
    if name in GRADLE_BUILD_FILES:
        return "gradle"
    if name == "Package.swift" or name.endswith(".xcodeproj"):
        return "swift"
    if name in PYTHON_MARKERS or (name.startswith("requirements") and name.endswith(".txt")):
        return "python"
    return None


_SOURCE_FAMILY = {".kt": "gradle", ".kts": "gradle", ".java": "gradle", ".swift": "swift", ".py": "python",
                  ".ts": "web"}
_LANGUAGE = {".kt": "kotlin", ".kts": "kotlin", ".java": "java", ".swift": "swift", ".py": "python",
             ".ts": "typescript"}


def _rel(root: Path, path: Path) -> str:
    rel = PurePosixPath(path.relative_to(root).as_posix())
    return "." if str(rel) == "." else str(rel)


def _nearest(modules: dict[tuple[str, str], _Module], family: str, rel_dir: str) -> _Module | None:
    parts = [] if rel_dir == "." else rel_dir.split("/")
    for length in range(len(parts), -1, -1):
        candidate = "/".join(parts[:length]) or "."
        module = modules.get((family, candidate))
        if module:
            return module
    return None


def _walk(root: Path) -> list[_Module]:
    modules: dict[tuple[str, str], _Module] = {}
    pending_files: list[tuple[str, str, str]] = []
    walked = 0
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        rel_dir = _rel(root, Path(current))
        for name in [*dirs, *files]:
            family = _family_of(name)
            if family is None:
                continue
            module = modules.setdefault((family, rel_dir), _Module(family, rel_dir))
            marker = name if rel_dir == "." else f"{rel_dir}/{name}"
            if marker not in module.markers:
                module.markers.append(marker)
        dirs[:] = [d for d in dirs if not d.endswith(".xcodeproj")]
        for name in files:
            walked += 1
            if walked > MAX_WALKED_FILES:
                break
            pending_files.append((rel_dir, name, current))
    for rel_dir, name, current in pending_files:
        suffix = Path(name).suffix
        if name.endswith(".gradle.kts"):
            continue
        family = _SOURCE_FAMILY.get(suffix)
        if family is None and suffix in (".storyboard", ".xib"):
            module = _nearest(modules, "swift", rel_dir)
            if module:
                module.storyboards += 1
            continue
        if family is None and suffix == ".xml" and PurePosixPath(rel_dir).name.startswith("layout"):
            if PurePosixPath(rel_dir).parent.name == "res":
                module = _nearest(modules, "gradle", rel_dir)
                if module:
                    module.layouts += 1
            continue
        if family is None:
            continue
        module = _nearest(modules, family, rel_dir)
        if module is None:
            continue
        language = _LANGUAGE[suffix]
        module.languages[language] = module.languages.get(language, 0) + 1
        module.source_dirs.update(PurePosixPath(rel_dir).parts)
        if len(module.sources.setdefault("files", [])) < MAX_SOURCES_READ:
            module.sources["files"].append(str(Path(current) / name))
    return sorted(modules.values(), key=lambda m: (m.root, m.family))


def _marker_text(root: Path, module: _Module) -> str:
    chunks = []
    for marker in module.markers:
        path = root / marker
        if path.is_file():
            chunks.append(_read(path))
    return "\n".join(chunks)


def _source_text(module: _Module) -> str:
    return "\n".join(_read(Path(p)) for p in module.sources.get("files", []))


def _verdict(module: _Module, candidates: list[str], evidence: list[str], confidence: str,
             profile: str | None = None) -> dict:
    languages = sorted(module.languages, key=lambda k: (-module.languages[k], k))
    ambiguous = profile is None and len(candidates) > 1
    return {
        "path": module.root,
        "languages": languages,
        "profile": profile,
        "stack": profile.split("-")[0] if profile else None,
        "confidence": confidence,
        "status": "resolved" if profile else ("ambiguous" if ambiguous else "unknown"),
        "candidates": candidates,
        "evidence": evidence,
    }


def _classify_gradle(root: Path, module: _Module) -> dict | None:
    if not module.languages and not module.layouts:
        return None
    build = _marker_text(root, module).lower()
    sources = _source_text(module)
    is_dir_compose_app = PurePosixPath(module.root).name == "composeApp"
    multiplatform = "multiplatform" in build or "commonMain" in module.source_dirs
    android = bool(_ANDROID_RE.search(build))
    compose_build = bool(_COMPOSE_BUILD_RE.search(build))
    compose_source = "@Composable" in sources or "import androidx.compose" in sources
    evidence: list[str] = []
    if multiplatform:
        evidence.append("plugin o source set multiplatform")
        if _CMP_RE.search(build) or is_dir_compose_app:
            evidence.append("Compose Multiplatform")
            return _verdict(module, ["cmp"], evidence, "high", "cmp")
        return _verdict(module, ["kmp"], evidence, "high", "kmp")
    if android:
        evidence.append("plugin Android en el build")
        if compose_build or compose_source:
            evidence.append("Compose en build" if compose_build else "@Composable en código")
        if module.layouts:
            evidence.append(f"{module.layouts} layouts XML")
        if (compose_build or compose_source) and module.layouts:
            return _verdict(module, ["android-compose", "android-legacy"], evidence, "low")
        if compose_build or compose_source:
            return _verdict(module, ["android-compose"], evidence, "high" if compose_build and compose_source else "medium",
                            "android-compose")
        if module.layouts:
            return _verdict(module, ["android-legacy"], evidence, "high", "android-legacy")
        return _verdict(module, ["android-compose", "android-legacy"], evidence, "low")
    if "spring-boot" in build or "org.springframework.boot" in build:
        return _verdict(module, ["backend-spring"], ["spring-boot en el build"], "high", "backend-spring")
    if "io.ktor" in build:
        return _verdict(module, ["backend-kotlin"], ["io.ktor en el build"], "high", "backend-kotlin")
    return _verdict(module, [], ["código Kotlin/Java sin señales de stack"], "low")


def _classify_swift(module: _Module) -> dict:
    sources = _source_text(module)
    swiftui = len(re.findall(r"^\s*import\s+SwiftUI\b", sources, re.MULTILINE))
    uikit = len(re.findall(r"^\s*import\s+UIKit\b", sources, re.MULTILINE)) + module.storyboards
    evidence = []
    if swiftui:
        evidence.append("import SwiftUI")
    if uikit:
        evidence.append("UIKit/Storyboards")
    if swiftui and not uikit:
        return _verdict(module, ["ios-swiftui"], evidence, "high", "ios-swiftui")
    if uikit and not swiftui:
        return _verdict(module, ["ios-uikit"], evidence, "high", "ios-uikit")
    evidence = evidence or ["sin imports SwiftUI ni UIKit"]
    return _verdict(module, ["ios-swiftui", "ios-uikit"], evidence, "low")


def _classify_python(root: Path, module: _Module) -> dict:
    text = _marker_text(root, module)
    evidence = [f"marcador {m}" for m in module.markers]
    if _PY_SERVICE_RE.search(text):
        evidence.append("framework web declarado")
    if "pytest" in text.lower():
        evidence.append("pytest declarado")
    return _verdict(module, ["python"], evidence, "high", "python")


def _classify_web(root: Path, module: _Module) -> dict | None:
    evidence: list[str] = []
    if any(PurePosixPath(marker).name == "angular.json" for marker in module.markers):
        evidence.append("angular.json")
    for marker in module.markers:
        if PurePosixPath(marker).name != "package.json":
            continue
        try:
            package = json.loads(_read(root / marker))
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(package, dict):
            continue
        dependencies = {}
        for section in ("dependencies", "devDependencies", "peerDependencies"):
            values = package.get(section, {})
            if isinstance(values, dict):
                dependencies.update(values)
        if "@angular/core" in dependencies:
            evidence.append("@angular/core en package.json")
    if not evidence:
        return None
    return _verdict(module, ["web-angular"], evidence, "high", "web-angular")


def _markers_hash(root: Path, modules: list[_Module]) -> str:
    digest = hashlib.sha256()
    for marker in sorted({m for module in modules for m in module.markers}):
        path = root / marker
        content = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "dir"
        digest.update(f"{marker}\0{content}\n".encode())
    return "sha256:" + digest.hexdigest()


def detect_stacks(project_dir: Path, resolutions: dict[str, str] | None = None,
                  target_profile: str | None = None, *, access_rules: tuple[AccessRules, ...] = ()) -> dict:
    """Detecta lenguaje y perfil por módulo. Una ambigüedad solo se cierra con una decisión explícita."""
    root = project_dir.resolve()
    resolutions = dict(resolutions or {})
    for profile in resolutions.values():
        if profile not in PROFILES:
            raise ValueError(f"perfil desconocido '{profile}'; válidos: {', '.join(sorted(PROFILES))}")
    if target_profile is not None and target_profile not in PROFILES:
        raise ValueError(f"perfil desconocido '{target_profile}'; válidos: {', '.join(sorted(PROFILES))}")
    raw = _walk(root)
    if access_rules:
        for module in raw:
            paths = [*module.markers, *(Path(path).relative_to(root).as_posix()
                                        for path in module.sources.get("files", []))]
            for path in paths:
                for rules in access_rules:
                    decision = rules.evaluate(path, OP_READ)
                    if not decision.allowed:
                        raise PolicyViolation(f"no se puede detectar el stack: {path!r} está {decision.reason}")
    verdicts: list[dict] = []
    for module in raw:
        if module.family == "gradle":
            verdict = _classify_gradle(root, module)
        elif module.family == "swift":
            verdict = _classify_swift(module)
        elif module.family == "python":
            verdict = _classify_python(root, module)
        else:
            verdict = _classify_web(root, module)
        if verdict is None:
            continue
        verdicts.append(verdict)
    if target_profile is not None:
        if verdicts or resolutions:
            raise ValueError("el perfil objetivo solo se puede declarar sin módulos detectados ni resoluciones")
        profile = target_profile
        verdicts.append({
            "path": ".",
            "languages": list(PROFILES[profile].languages),
            "profile": profile,
            "stack": profile.split("-")[0],
            "confidence": "declared",
            "status": "resolved",
            "candidates": [profile],
            "evidence": ["stack objetivo declarado explícitamente para bootstrap"],
        })
    known = {v["path"] for v in verdicts}
    missing = sorted(set(resolutions) - known)
    if missing:
        raise ValueError(f"decisión para módulos inexistentes: {', '.join(missing)}")
    for verdict in verdicts:
        chosen = resolutions.get(verdict["path"])
        if chosen and verdict["profile"] is None:
            verdict.update(profile=chosen, stack=chosen.split("-")[0], status="resolved", confidence="decided")
            verdict["evidence"].append("decisión del usuario")
    unresolved = [v["path"] for v in verdicts if v["status"] != "resolved"]
    return {
        "schema_version": SCHEMA_VERSION,
        "markers_hash": _markers_hash(root, raw),
        "modules": verdicts,
        "profiles": sorted({v["profile"] for v in verdicts if v["profile"]}),
        "unresolved": unresolved,
    }
