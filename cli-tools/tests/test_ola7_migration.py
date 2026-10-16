"""Ola 7: migración legacy→runtime, modos reversibles, consolidación y portabilidad (plan 09)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime.capabilities import resolve_capabilities
from devtools.runtime.errors import ValidationError
from devtools.runtime.migrate import parse_legacy
from devtools.runtime.projectconfig import load_settings
from devtools.runtime.repoaudit import audit_problems, audit_repo
from devtools.runtime.stackdetect import detect_stacks
from devtools.runtime.stacks import PROFILES

ROOT = Path(__file__).resolve().parents[2]

LEGACY_MD = """---
generated_by: devkit-project-config-wizard
---

# DevKit Project Config

| Campo | Valor |
|---|---|
| Proyecto | demo-app |
| Stack(s) | backend-kotlin, android-compose |
| Rama base | develop |
| Prefijo de rama | feature/ |

| Fase | Activa | Detalles |
|---|---|---|
| Unit tests | sí | Framework: JUnit5+MockK · Cobertura mínima: 55% |
| E2E tests | no | Método: — |
| Smoke tests | sí | Ejecución: manual |

| Gate | Activo | Configuración |
|---|---|---|
| Clean code | sí | — |
| Clean architecture | no | — |
| Cobertura | sí | Umbral: 55% |
| Iteraciones máx. de corrección | — | 4 |

| Campo | Valor |
|---|---|
| Estilo de commits | conventional-commits |
| Formato título MR/PR | [US-XXX] descripción |
| Revisores requeridos | 3 |
"""


def invoke(*args: str):
    return CliRunner().invoke(main, list(args))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "devkit-project.config.md").write_text(LEGACY_MD, encoding="utf-8")
    return tmp_path


def test_parse_legacy_extracts_values() -> None:
    data = parse_legacy(LEGACY_MD)
    assert data["stacks"] == ["backend-kotlin", "android-compose"]
    assert data["testing"]["unit"] == {"enabled": True, "framework": "JUnit5+MockK", "coverage_min": 55}
    assert data["testing"]["smoke"]["enabled"] and not data["testing"]["e2e"]["enabled"]
    assert data["gates"] == {"clean_code": True, "clean_architecture": False, "coverage": True, "max_iterations": 4}
    assert data["git"]["required_reviewers"] == 3 and data["lifecycle"]["mode"] == "legacy"


def test_parse_rejects_unrelated_markdown() -> None:
    with pytest.raises(ValidationError):
        parse_legacy("# otra cosa\n")


def test_migrate_is_dry_run_by_default_then_writes_valid_config(project: Path) -> None:
    assert invoke("config", "migrate", "--project-dir", str(project)).exit_code == 0
    assert not (project / ".devkit" / "project.yaml").exists()
    assert invoke("config", "migrate", "--project-dir", str(project), "--write").exit_code == 0
    assert load_settings(project).lifecycle_mode == "legacy"
    assert invoke("config", "validate", "--project-dir", str(project)).exit_code == 0


def test_migrate_refuses_overwrite_and_force_preserves_user_keys(project: Path) -> None:
    target = project / ".devkit" / "project.yaml"
    target.parent.mkdir()
    target.write_text(yaml.safe_dump({"qa": {"approved_frameworks": {"unit": "junit5"}},
                                      "lifecycle": {"mode": "shadow"}}), encoding="utf-8")
    assert invoke("config", "migrate", "--project-dir", str(project), "--write").exit_code != 0
    assert invoke("config", "migrate", "--project-dir", str(project), "--write", "--force").exit_code == 0
    data = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert data["qa"]["approved_frameworks"] == {"unit": "junit5"}
    assert data["lifecycle"]["mode"] == "shadow" and data["project"]["name"] == "demo-app"


def test_migrate_without_legacy_file_fails(tmp_path: Path) -> None:
    assert invoke("config", "migrate", "--project-dir", str(tmp_path)).exit_code != 0


def test_set_mode_is_reversible_and_keeps_other_keys(project: Path) -> None:
    invoke("config", "migrate", "--project-dir", str(project), "--write")
    for mode in ("shadow", "runtime", "legacy"):
        assert invoke("config", "set-mode", mode, "--project-dir", str(project)).exit_code == 0
        assert load_settings(project).lifecycle_mode == mode
        assert invoke("config", "mode", "--project-dir", str(project)).output.strip() == mode
    data = yaml.safe_load((project / ".devkit" / "project.yaml").read_text(encoding="utf-8"))
    assert data["project"]["name"] == "demo-app"
    assert invoke("config", "set-mode", "turbo", "--project-dir", str(project)).exit_code != 0


def test_audit_detects_divergence_missing_origin_and_prefix(tmp_path: Path) -> None:
    for rel, text in (("agents/global/devkit-a.agent.md", "A"), (".github/agents/devkit-a.agent.md", "B"),
                      (".github/agents/legacy.agent.md", "L"), ("skills/global/devkit-s/SKILL.md", "S"),
                      (".github/skills/devkit-s/SKILL.md", "S")):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    report = audit_repo(tmp_path)
    assert report["agents"]["divergent"] == ["devkit-a"] and report["agents"]["only_in_github"] == ["legacy"]
    assert report["skills"]["divergent"] == []
    assert report["aliases"]["agents"] == {"legacy": None}
    problems = audit_problems(report)
    assert any("divergente" in p for p in problems) and any("sin prefijo" in p for p in problems)


def test_audit_cli_strict_exit_code(tmp_path: Path) -> None:
    assert invoke("repo", "audit", "--root", str(tmp_path), "--strict").exit_code == 0
    legacy = tmp_path / ".github" / "agents" / "old.agent.md"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("x")
    assert invoke("repo", "audit", "--root", str(tmp_path), "--strict").exit_code == 1
    assert invoke("repo", "audit", "--root", str(tmp_path)).exit_code == 0
    assert "problems" in json.loads(invoke("repo", "audit", "--root", str(tmp_path), "--json").output)


def test_no_divergent_copies_in_this_repository() -> None:
    report = audit_repo(ROOT)
    assert report["agents"]["divergent"] == [] and report["skills"]["divergent"] == []


def test_repository_audit_is_strictly_clean() -> None:
    assert audit_problems(audit_repo(ROOT)) == []


# -- Portabilidad multi-stack (WP-09.4 / 09.5) ---------------------------------

_FIXTURES = {
    "android-compose": {"app/build.gradle.kts": 'plugins { id("com.android.application") }\nandroid { buildFeatures { compose = true } }\n',
                        "app/src/main/java/Main.kt": "@Composable fun S() {}"},
    "android-legacy": {"app/build.gradle": "apply plugin: 'com.android.application'",
                       "app/src/main/java/Main.java": "class Main {}",
                       "app/src/main/res/layout/a.xml": "<LinearLayout/>"},
    "python": {"pyproject.toml": "[project]\ndependencies=['fastapi']\n", "app/main.py": "from fastapi import FastAPI\n"},
}


@pytest.mark.parametrize("profile", sorted(_FIXTURES))
def test_fixture_is_detected_with_expected_profile(tmp_path: Path, profile: str) -> None:
    for rel, text in _FIXTURES[profile].items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    assert profile in detect_stacks(tmp_path)["profiles"]


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_every_profile_resolves_all_agents_and_skills_in_this_repo(profile: str, tmp_path: Path) -> None:
    manifest = resolve_capabilities(ROOT, [profile], which=lambda name: "/bin/" + name)
    assert [m for m in manifest["missing_required"] if m["kind"] != "tool"] == []
    assert set(manifest["areas"]) == {"INIT", "DEV", "INT", "QA", "LEARN"}


# -- Contratos multi-proveedor (WP-09.6) ------------------------------------------

class InMemoryProvider:
    """Segunda implementación de los puertos: demuestra que el contrato no depende de GitLab."""

    def __init__(self) -> None:
        self.mrs: dict[str, object] = {}

    def find_change_request(self, source_branch):  # noqa: ANN001
        return self.mrs.get(source_branch)

    def create_change_request(self, source_branch, target_branch, title, description, draft=True):  # noqa: ANN001
        from devtools.runtime.ports import ChangeRequest
        mr = ChangeRequest("1", "u", source_branch, target_branch, draft, "opened", "a" * 40)
        self.mrs[source_branch] = mr
        return mr

    def update_description(self, change_request_id, description):  # noqa: ANN001
        return next(iter(self.mrs.values()))

    def get_change_request(self, change_request_id):
        return next(mr for mr in self.mrs.values() if mr.id == change_request_id)

    def merge_change_request(self, change_request_id, expected_head_sha):
        from devtools.runtime.ports import ChangeRequest
        mr = self.get_change_request(change_request_id)
        if mr.head_sha != expected_head_sha:
            raise ValueError("head SHA changed")
        merged = ChangeRequest(
            mr.id, mr.url, mr.source_branch, mr.target_branch, False, "merged", mr.head_sha,
        )
        self.mrs[mr.source_branch] = merged
        return merged

    def remote_head(self, branch):  # noqa: ANN001
        return None

    def pipeline_for_sha(self, branch, sha):  # noqa: ANN001
        return None

    def failed_jobs(self, pipeline_id):  # noqa: ANN001
        return []

    def retry_pipeline(self, pipeline_id):  # noqa: ANN001
        raise NotImplementedError


def _providers():
    from tests.test_ola4_integration import FakeGitLab, adapters
    fake = FakeGitLab()
    scm, ci = adapters(fake)
    memory = InMemoryProvider()
    return [("gitlab", scm, ci), ("memory", memory, memory)]


@pytest.mark.parametrize("name", ["gitlab", "memory"])
def test_provider_contract_structure_and_idempotent_creation(name: str) -> None:
    from devtools.runtime.ports import contract_problems
    _, scm, ci = next(p for p in _providers() if p[0] == name)
    assert contract_problems(scm=scm, ci=ci) == []
    assert scm.find_change_request("feature/x") is None
    first = scm.create_change_request("feature/x", "develop", "t", "d", draft=True)
    again = scm.find_change_request("feature/x")
    assert again is not None and again.id == first.id and again.draft
