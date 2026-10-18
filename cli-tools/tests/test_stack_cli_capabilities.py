from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime.capabilities import SearchRoots, resolve_capabilities
from devtools.runtime.inventory import build_inventory
from devtools.runtime.models import Evidence
from devtools.runtime.stacks import PROFILES, validate_registry


def touch(path: Path, content: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def make_roots(tmp_path: Path, agents: list[str], skills: list[str]) -> SearchRoots:
    agents_dir, skills_dir = tmp_path / "home" / "agents", tmp_path / "home" / "skills"
    for name in agents:
        touch(agents_dir / f"{name}.agent.md")
    for name in skills:
        touch(skills_dir / name / "SKILL.md")
    return SearchRoots((agents_dir,), (skills_dir,))


def all_names(profile_id: str) -> tuple[list[str], list[str]]:
    agents, skills = set(), set()
    for caps in PROFILES[profile_id].areas.values():
        agents.update(caps.agents)
        skills.update(caps.skills)
    return sorted(agents), sorted(skills)


def test_registry_is_coherent() -> None:
    assert validate_registry() == []
    assert {"android-compose", "android-legacy", "ios-swiftui", "ios-uikit", "kmp", "cmp", "python",
            "web-angular"} <= set(PROFILES)
    architecture_skills = {
        "android-compose": "devkit-android-clean-architecture-quality",
        "android-legacy": "devkit-android-clean-architecture-quality",
        "ios-swiftui": "devkit-ios-clean-architecture-quality",
        "ios-uikit": "devkit-ios-clean-architecture-quality",
        "python": "devkit-python-clean-architecture-quality",
    }
    for profile_id, profile in PROFILES.items():
        if profile_id == "web-angular":
            assert "devkit-angular-development" in profile.areas["DEV"].skills
            continue
        expected = architecture_skills.get(profile_id, "devkit-clean-architecture-quality")
        assert expected in profile.areas["DEV"].skills


def test_angular_profile_resolves_angular_agent_and_skill(tmp_path: Path) -> None:
    agents, skills = all_names("web-angular")
    roots = make_roots(tmp_path, agents, skills)
    manifest = resolve_capabilities(tmp_path, ["web-angular"], roots, which=lambda _name: "/usr/bin/x")
    assert manifest["status"] == "ready"
    assert "devkit-angular-expert" in [item["name"] for item in manifest["areas"]["DEV"]["agents"]]
    resolved_skills = {item["name"]: item for item in manifest["areas"]["DEV"]["skills"]}
    assert resolved_skills["devkit-angular-development"]["status"] == "found"


def test_manifest_ready_when_everything_exists(tmp_path: Path) -> None:
    agents, skills = all_names("python")
    roots = make_roots(tmp_path, agents, skills)
    manifest = resolve_capabilities(tmp_path, ["python"], roots, which=lambda _name: "/usr/bin/x")
    assert manifest["status"] == "ready"
    assert manifest["missing_required"] == []
    assert manifest["areas"]["DEV"]["agents"][0]["status"] == "found"


def test_missing_required_agent_blocks_with_action(tmp_path: Path) -> None:
    roots = make_roots(tmp_path, [], [])
    manifest = resolve_capabilities(tmp_path, ["python"], roots, which=lambda _name: "/usr/bin/x")
    assert manifest["status"] == "blocked"
    assert {"area": "DEV", "kind": "agent", "name": "devkit-backend-python-project-orchestrator",
            "action": "devtools sync"} in manifest["missing_required"]


def test_missing_optional_tool_degrades_without_blocking(tmp_path: Path) -> None:
    agents, skills = all_names("android-compose")
    roots = make_roots(tmp_path, agents, skills)
    touch(tmp_path / "gradlew")
    manifest = resolve_capabilities(tmp_path, ["android-compose"], roots,
                                    which=lambda name: "/bin/x" if name == "git" else None)
    assert manifest["status"] == "ready"
    impacts = {d["name"]: d["impact"] for d in manifest["degraded"]}
    assert "T1" in impacts["android-cli"]


def test_missing_required_tool_blocks(tmp_path: Path) -> None:
    agents, skills = all_names("android-compose")
    roots = make_roots(tmp_path, agents, skills)
    manifest = resolve_capabilities(tmp_path, ["android-compose"], roots, which=lambda _n: None)
    assert any(m["kind"] == "tool" and m["name"] == "gradle" for m in manifest["missing_required"])


def test_multiple_profiles_merge_without_duplicates(tmp_path: Path) -> None:
    roots = make_roots(tmp_path, [], [])
    manifest = resolve_capabilities(tmp_path, ["android-compose", "python", "python"], roots, which=lambda _n: "x")
    names = [a["name"] for a in manifest["areas"]["DEV"]["agents"]]
    assert len(names) == len(set(names))
    assert manifest["profiles"] == ["android-compose", "python"]


def test_inventory_lists_paths_only(tmp_path: Path) -> None:
    touch(tmp_path / "pyproject.toml", "[project]")
    touch(tmp_path / "a.py")
    touch(tmp_path / ".gitlab-ci.yml", "token: glpat-secretsecretsecret12")
    touch(tmp_path / ".github" / "CODEOWNERS", "* @team")
    touch(tmp_path / "tests" / "test_a.py")
    inventory = build_inventory(tmp_path)
    assert inventory["ci"] == [".gitlab-ci.yml"]
    assert inventory["codeowners"] == [".github/CODEOWNERS"]
    assert inventory["test_dirs"] == ["tests"]
    assert "glpat" not in json.dumps(inventory)


def invoke(*args: str):
    return CliRunner().invoke(main, list(args))


def test_cli_stack_detect_evidence_and_artifact(tmp_path: Path) -> None:
    touch(tmp_path / "pyproject.toml", "[project]")
    touch(tmp_path / "a.py")
    result = invoke("stack", "detect", "--project-dir", str(tmp_path), "--evidence", "--output", "out/stack.json")
    assert result.exit_code == 0, result.output
    evidence = json.loads(result.output)
    problems: list[str] = []
    assert Evidence.parse(evidence, "ev", problems) is not None, problems
    assert evidence["gate_id"] == "stack_detection"
    assert evidence["artifact_uri"] == "out/stack.json"
    assert json.loads((tmp_path / "out" / "stack.json").read_text())["profiles"] == ["python"]


def test_cli_stack_detect_ambiguity_fails_then_resolves(tmp_path: Path) -> None:
    touch(tmp_path / "Package.swift")
    touch(tmp_path / "Sources" / "A.swift", "import SwiftUI")
    touch(tmp_path / "Sources" / "B.swift", "import UIKit")
    failed = invoke("stack", "detect", "--project-dir", str(tmp_path), "--evidence")
    assert failed.exit_code == 1
    assert json.loads(failed.output)["status"] == "failed"
    ok = invoke("stack", "detect", "--project-dir", str(tmp_path), "--resolve", ".=ios-swiftui", "--evidence")
    assert ok.exit_code == 0, ok.output
    assert json.loads(ok.output)["status"] == "passed"


def test_cli_rejects_bad_resolution(tmp_path: Path) -> None:
    touch(tmp_path / "pyproject.toml")
    assert invoke("stack", "detect", "--project-dir", str(tmp_path), "--resolve", "oops").exit_code != 0
    assert invoke("stack", "detect", "--project-dir", str(tmp_path), "--resolve", ".=cobol").exit_code != 0


def test_cli_empty_project_fails(tmp_path: Path) -> None:
    result = invoke("stack", "detect", "--project-dir", str(tmp_path))
    assert result.exit_code == 1
    assert "Sin señales" in result.output


def test_cli_empty_project_declares_and_reuses_bootstrap_target(tmp_path: Path) -> None:
    declared = invoke("stack", "detect", "--project-dir", str(tmp_path), "--target-profile", "web-angular",
                      "--json")
    assert declared.exit_code == 0, declared.output
    module = json.loads(declared.output)["modules"][0]
    assert module["confidence"] == "declared"
    assert module["profile"] == "web-angular"

    inventory = invoke("project", "inventory", "--project-dir", str(tmp_path), "--target-profile", "web-angular")
    assert inventory.exit_code == 0, inventory.output
    assert json.loads(inventory.output)["modules"] == [
        {"path": ".", "languages": ["typescript"], "profile": "web-angular"}
    ]

    capabilities = invoke("capabilities", "resolve", "--project-dir", str(tmp_path), "--profile", "web-angular")
    assert capabilities.exit_code == 0, capabilities.output
    assert json.loads(capabilities.output)["profiles"] == ["web-angular"]

    context = invoke("context", "build", "--project-dir", str(tmp_path), "--target-profile", "web-angular")
    assert context.exit_code == 0, context.output
    assert json.loads(context.output)["modules"][0]["profile"] == "web-angular"
    assert not (tmp_path / ".devkit" / "project.yaml").exists()


def test_cli_target_profile_requires_empty_project_and_valid_profile(tmp_path: Path) -> None:
    touch(tmp_path / "package.json", '{"dependencies": {"@angular/core": "^19.0.0"}}')
    detected = invoke("stack", "detect", "--project-dir", str(tmp_path), "--target-profile", "web-angular")
    assert detected.exit_code != 0
    assert "sin módulos detectados" in detected.output

    empty = tmp_path / "empty"
    empty.mkdir()
    unknown = invoke("stack", "detect", "--project-dir", str(empty), "--target-profile", "cobol")
    assert unknown.exit_code != 0
    assert "cobol" in unknown.output


def test_cli_profiles_and_inventory(tmp_path: Path) -> None:
    assert "android-compose" in invoke("stack", "profiles").output
    touch(tmp_path / "pyproject.toml")
    touch(tmp_path / "a.py")
    result = invoke("project", "inventory", "--project-dir", str(tmp_path), "--evidence")
    assert result.exit_code == 0
    assert json.loads(result.output)["gate_id"] == "project_inventory"


def test_cli_capabilities_blocked_for_unknown_stack(tmp_path: Path) -> None:
    result = invoke("capabilities", "resolve", "--project-dir", str(tmp_path))
    assert result.exit_code != 0
    assert "stack sin resolver" in result.output


def test_cli_capabilities_profile_unknown(tmp_path: Path) -> None:
    result = invoke("capabilities", "resolve", "--project-dir", str(tmp_path), "--profile", "cobol")
    assert result.exit_code != 0
    assert "perfil desconocido" in result.output


def test_skill_found_through_nested_symlinked_directory(tmp_path: Path) -> None:
    from devtools.runtime.capabilities import _find_skill
    real = tmp_path / "devkit" / "skills" / "android" / "compose" / "devkit-x"
    real.mkdir(parents=True)
    (real / "SKILL.md").write_text("---\nname: devkit-x\n---\n")
    root = tmp_path / "project" / ".github" / "skills"
    (root / "android" / "compose").mkdir(parents=True)
    (root / "android" / "compose" / "devkit-x").symlink_to(real, target_is_directory=True)
    assert _find_skill("devkit-x", (root,)) == str(root / "android" / "compose" / "devkit-x")
    assert _find_skill("devkit-y", (root,)) is None
