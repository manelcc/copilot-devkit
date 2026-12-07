from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from devtools.runtime.stacks import AREAS, OPTIONAL_AREAS, get_profile

SCHEMA_VERSION = 1

_TOOL_EXECUTABLES: dict[str, tuple[str, ...]] = {
    "gradle": ("gradle",),
    "android-cli": ("android",),
    "python": ("python3", "python"),
}
_DEGRADATION: dict[str, str] = {
    "android-cli": "QA en dispositivo degradada a T1 (sin CLI android)",
    "adb": "QA en dispositivo degradada a T1 (sin adb)",
    "emulator": "QA en emulador no disponible",
    "xcrun": "QA en simulador no disponible",
}
_MISSING_ACTION = {"agent": "devtools sync", "skill": "devtools sync"}


@dataclass(frozen=True)
class SearchRoots:
    agents: tuple[Path, ...]
    skills: tuple[Path, ...]

    @classmethod
    def default(cls, project_dir: Path, home: Path | None = None) -> SearchRoots:
        home = home or Path.home()
        agents = (project_dir / ".github" / "agents", project_dir / "agents",
                  home / ".copilot" / "agents", home / ".claude" / "agents")
        skills = (project_dir / ".github" / "skills", project_dir / "skills",
                  home / ".copilot" / "skills", home / ".claude" / "skills")
        return cls(agents, skills)


def _find_agent(name: str, roots: tuple[Path, ...]) -> str | None:
    for root in roots:
        if not root.is_dir():
            continue
        direct = root / f"{name}.agent.md"
        if direct.is_file():
            return str(direct)
        for child in root.iterdir():
            if child.is_dir():
                sub = child / f"{name}.agent.md"
                if sub.is_file():
                    return str(sub)
        for match in root.rglob(f"{name}.agent.md"):
            return str(match)
    return None


def _find_skill(name: str, roots: tuple[Path, ...]) -> str | None:
    for root in roots:
        if not root.is_dir():
            continue
        direct = root / name / "SKILL.md"
        if direct.is_file():
            return str(root / name)
        for child in root.iterdir():
            if child.is_dir():
                sub = child / name / "SKILL.md"
                if sub.is_file():
                    return str(child / name)
        found = _walk_for_skill(root, name)
        if found:
            return found
    return None


def _walk_for_skill(root: Path, name: str) -> str | None:
    """Busca `<...>/name/SKILL.md` siguiendo symlinks de directorio (`setup-project.sh` enlaza skills así)."""
    for dirpath, _dirs, files in os.walk(root, followlinks=True):
        if "SKILL.md" in files and Path(dirpath).name == name:
            return dirpath
    return None


def _tool_available(name: str, project_dir: Path, which: Callable[[str], str | None]) -> bool:
    if name == "gradle" and (project_dir / "gradlew").is_file():
        return True
    return any(which(exe) for exe in _TOOL_EXECUTABLES.get(name, (name,)))


def _ordered_union(groups: list[tuple[str, ...]]) -> list[str]:
    return list(dict.fromkeys(item for group in groups for item in group))


def resolve_capabilities(project_dir: Path, profile_ids: list[str], roots: SearchRoots | None = None,
                         which: Callable[[str], str | None] = shutil.which) -> dict:
    """Capability manifest por área: carga mínima, existencia comprobada y degradación de opcionales."""
    root = project_dir.resolve()
    roots = roots or SearchRoots.default(root)
    profiles = [get_profile(p) for p in sorted(set(profile_ids))]
    areas: dict[str, dict] = {}
    missing: list[dict] = []
    degraded: list[dict] = []
    for area in (*AREAS, *OPTIONAL_AREAS):
        optional_area = area in OPTIONAL_AREAS
        caps = [p.areas[area] for p in profiles]
        agents = [{"name": n, "path": _find_agent(n, roots.agents)} for n in _ordered_union([c.agents for c in caps])]
        skills = [{"name": n, "path": _find_skill(n, roots.skills)} for n in _ordered_union([c.skills for c in caps])]
        required = _ordered_union([c.required_tools for c in caps])
        optional = [t for t in _ordered_union([c.optional_tools for c in caps]) if t not in required]
        tools = {
            "required": [{"name": n, "available": _tool_available(n, root, which)} for n in required],
            "optional": [{"name": n, "available": _tool_available(n, root, which)} for n in optional],
        }
        for kind, items in (("agent", agents), ("skill", skills)):
            for item in items:
                item["status"] = "found" if item["path"] else "missing"
                if item["path"]:
                    continue
                if optional_area:
                    degraded.append({"area": area, "name": item["name"],
                                     "impact": "LEARN no disponible: ejecuta `devtools sync` para habilitarla"})
                else:
                    missing.append({"area": area, "kind": kind, "name": item["name"],
                                    "action": _MISSING_ACTION[kind]})
        for tool in tools["required"]:
            if not tool["available"]:
                missing.append({"area": area, "kind": "tool", "name": tool["name"],
                                "action": f"instalar {tool['name']}"})
        for tool in tools["optional"]:
            if not tool["available"]:
                degraded.append({"area": area, "name": tool["name"],
                                 "impact": _DEGRADATION.get(tool["name"], "capacidad opcional ausente")})
        areas[area] = {"agents": agents, "skills": skills, "tools": tools}
    return {
        "schema_version": SCHEMA_VERSION,
        "profiles": [p.id for p in profiles],
        "areas": areas,
        "missing_required": missing,
        "degraded": degraded,
        "status": "blocked" if missing else "ready",
    }


def manifest_hash(manifest: dict) -> str:
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
