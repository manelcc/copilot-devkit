"""Auditoría de consolidación del repositorio DevKit (plan 09 §4, WP-09.1 y WP-09.2). Solo lectura."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

PREFIX = "devkit-"
_AGENT_SUFFIX = ".agent.md"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _agents(root: Path) -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = {}
    for path in sorted(root.rglob(f"*{_AGENT_SUFFIX}")):
        if path.name.startswith("_"):
            continue
        found.setdefault(path.name[: -len(_AGENT_SUFFIX)], []).append(path)
    return found


def _skills(root: Path) -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = {}
    for path in sorted(root.rglob("SKILL.md")):
        if path.parent.name.startswith("_"):
            continue
        found.setdefault(path.parent.name, []).append(path.parent)
    return found


def _compare(canonical: dict[str, list[Path]], mirror: dict[str, list[Path]], file_of: Any) -> dict[str, list[str]]:
    divergent, only_mirror = [], []
    for name, paths in sorted(mirror.items()):
        if name not in canonical:
            only_mirror.append(name)
        elif _digest(file_of(paths[0])) != _digest(file_of(canonical[name][0])):
            divergent.append(name)
    return {"divergent": divergent, "only_in_github": only_mirror}


def audit_repo(root: Path) -> dict[str, Any]:
    """Compara `.github/{agents,skills}` con la fuente `{agents,skills}/` y lista artefactos sin prefijo `devkit-`."""
    root = Path(root)
    agents, skills = _agents(root / "agents"), _skills(root / "skills")
    gh_agents, gh_skills = _agents(root / ".github" / "agents"), _skills(root / ".github" / "skills")
    duplicates = {n: [str(p.relative_to(root)) for p in paths] for n, paths in agents.items() if len(paths) > 1}
    return {
        "agents": _compare(agents, gh_agents, lambda p: p),
        "skills": _compare(skills, gh_skills, lambda p: p / "SKILL.md"),
        "duplicate_agent_names": duplicates,
        "without_prefix": {
            "agents": sorted(n for n in {*agents, *gh_agents} if not n.startswith(PREFIX)),
            "skills": sorted(n for n in {*skills, *gh_skills} if not n.startswith(PREFIX)),
        },
        "aliases": {
            "agents": {n: (PREFIX + n if PREFIX + n in agents else None) for n in sorted({*agents, *gh_agents})
                       if not n.startswith(PREFIX)},
            "skills": {n: (PREFIX + n if PREFIX + n in skills else None) for n in sorted({*skills, *gh_skills})
                       if not n.startswith(PREFIX)},
        },
        "counts": {"agents": len(agents), "skills": len(skills), "github_agents": len(gh_agents),
                   "github_skills": len(gh_skills)},
    }


def audit_problems(report: dict[str, Any]) -> list[str]:
    problems = []
    for kind in ("agents", "skills"):
        problems += [f"{kind[:-1]} divergente entre origen y .github: {n}" for n in report[kind]["divergent"]]
        problems += [f"{kind[:-1]} solo en .github: {n}" for n in report[kind]["only_in_github"]]
        problems += [f"{kind[:-1]} sin prefijo devkit-: {n}" for n in report["without_prefix"][kind]]
    problems += [f"agente duplicado: {n} en {', '.join(p)}" for n, p in report["duplicate_agent_names"].items()]
    return problems
