from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from devtools.runtime.access import AccessRules
from devtools.runtime.backlog import load_stack_resolutions
from devtools.runtime.stackdetect import SKIP_DIRS, detect_stacks

SCHEMA_VERSION = 1

# Solo se registran rutas conocidas y relativas; nunca el contenido de los ficheros.
_CI_FILES = (".gitlab-ci.yml", "azure-pipelines.yml", "Jenkinsfile", "bitrise.yml", "codemagic.yaml")
_CI_DIRS = (".github/workflows", ".circleci")
_MR_TEMPLATES = (
    ".github/PULL_REQUEST_TEMPLATE.md", "PULL_REQUEST_TEMPLATE.md", ".gitlab/merge_request_templates",
)
_CODEOWNERS = ("CODEOWNERS", ".github/CODEOWNERS", ".gitlab/CODEOWNERS", "docs/CODEOWNERS")
_QUALITY_CONFIG = (
    "detekt.yml", "config/detekt/detekt.yml", ".editorconfig", ".swiftlint.yml", ".swiftformat",
    "ruff.toml", ".ruff.toml", ".pre-commit-config.yaml", "pytest.ini", "tox.ini", ".flake8", "mypy.ini",
)
_WRAPPERS = ("gradlew", "gradle/wrapper/gradle-wrapper.properties")
_LOCKS = ("gradle/libs.versions.toml", "Podfile", "Package.resolved", "poetry.lock", "uv.lock")
_TEST_DIR_NAMES = frozenset({"test", "tests", "androidTest", "commonTest", "UITests"})


def _existing(root: Path, candidates: tuple[str, ...]) -> list[str]:
    return [c for c in candidates if (root / c).exists()]


def _workflow_files(root: Path) -> list[str]:
    found: list[str] = []
    for folder in _CI_DIRS:
        base = root / folder
        if base.is_dir():
            found.extend(sorted(f"{folder}/{p.name}" for p in base.iterdir() if p.is_file()))
    return found


def _test_dirs(root: Path) -> list[str]:
    found: list[str] = []
    for current, dirs, _files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        rel = Path(current).relative_to(root).as_posix()
        for name in dirs:
            if name in _TEST_DIR_NAMES or name.endswith("Tests"):
                found.append(f"{rel}/{name}" if rel != "." else name)
    return found


def build_inventory(project_dir: Path, resolutions: dict[str, str] | None = None,
                    target_profile: str | None = None, *, access_rules: tuple[AccessRules, ...] = ()) -> dict:
    """Inventario del proyecto para INIT.DISCOVER: módulos, build, CI, plantillas y herramientas de calidad."""
    root = project_dir.resolve()
    configured = {} if target_profile else load_stack_resolutions(root)
    detection = detect_stacks(root, {**configured, **(resolutions or {})}, target_profile, access_rules=access_rules)
    ci = [*_existing(root, _CI_FILES), *_workflow_files(root)]
    return {
        "schema_version": SCHEMA_VERSION,
        "project": root.name,
        "modules": [
            {"path": m["path"], "languages": m["languages"], "profile": m["profile"]}
            for m in detection["modules"]
        ],
        "build": {
            "markers": sorted({marker for m in detection["modules"] for marker in _markers(root, m["path"])}),
            "wrappers": _existing(root, _WRAPPERS),
            "dependency_files": _existing(root, _LOCKS),
        },
        "ci": ci,
        "merge_request_templates": _existing(root, _MR_TEMPLATES),
        "codeowners": _existing(root, _CODEOWNERS),
        "quality_config": _existing(root, _QUALITY_CONFIG),
        "test_dirs": sorted(_test_dirs(root)),
        "markers_hash": detection["markers_hash"],
    }


def _markers(root: Path, module_path: str) -> list[str]:
    base = root if module_path == "." else root / module_path
    names = ("build.gradle", "build.gradle.kts", "Package.swift", "pyproject.toml", "setup.py", "requirements.txt")
    out = [n for n in names if (base / n).exists()]
    out.extend(sorted(p.name for p in base.glob("*.xcodeproj")))
    prefix = "" if module_path == "." else f"{module_path}/"
    return [f"{prefix}{n}" for n in out]


def inventory_hash(inventory: dict) -> str:
    canonical = json.dumps(inventory, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
