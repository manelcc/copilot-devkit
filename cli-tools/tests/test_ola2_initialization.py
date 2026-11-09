from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime.baseline import (
    compare_with_baseline, load_baseline_commands, run_baseline, scrubbed_environment,
)
from devtools.runtime.context import build_context
from devtools.runtime.errors import PolicyViolation, ValidationError
from devtools.runtime.inventory import build_inventory
from devtools.runtime.plan import plan_hash, render_markdown, validate_plan
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.skillsource import (
    GitHubSkillSource, LocalFallbackSource, SkillSourceUnavailable, check_origin, diff_snapshots, is_script,
    load_lock, resolve_for_run,
)
from devtools.runtime.stackdetect import detect_stacks
from devtools.runtime.store import FileStateStore
from devtools.runtime.workitem import (
    GitLabConfig, GitLabIssuesAdapter, WorkItemUnavailable, check_stale, load_gitlab_config,
    load_provider_environment, parse_acceptance_criteria, resolve_work_item_id,
)

TOKEN_VALUE = "tok-" + "x" * 24

# ---------------------------------------------------------------- work item

ISSUE_BODY = """Como usuario quiero entrar.

## Criterios de aceptación
- [ ] El login acepta credenciales válidas
- Rechaza credenciales inválidas
1. Bloquea tras 5 intentos

## Notas
- esto no es un criterio
"""


def test_parse_acceptance_criteria() -> None:
    criteria = parse_acceptance_criteria(ISSUE_BODY)
    assert [c["id"] for c in criteria] == ["AC-1", "AC-2", "AC-3"]
    assert criteria[0]["text"] == "El login acepta credenciales válidas"
    assert parse_acceptance_criteria("sin sección\n- item") == []


@pytest.mark.parametrize("explicit, branch, expected", [
    ("US-123", None, "123"), ("#45", None, "45"), ("7", "feature/us-7-login", "7"),
    (None, "feature/us-042-login", "042"), (None, "feat/123-algo", "123"),
    ("4", "feature/us-001-web-bootstrap-angular", "4"),
])
def test_resolve_work_item_id(explicit: str | None, branch: str | None, expected: str) -> None:
    assert resolve_work_item_id(explicit, branch)[0] == expected


@pytest.mark.parametrize("explicit, branch", [
    (None, None), (None, "develop"), ("abc", None), (None, "feature/us-1-y-2-z"),
])
def test_resolve_work_item_id_rejects_ambiguity(explicit: str | None, branch: str | None) -> None:
    with pytest.raises(ValidationError):
        resolve_work_item_id(explicit, branch)


def test_resolve_work_item_id_explicit_id_overrides_branch_key() -> None:
    assert resolve_work_item_id("US-1", "feature/us-2-x") == ("1", "argumento")


def test_resolve_work_item_id_rejects_conflicting_explicit_and_configured_ids() -> None:
    with pytest.raises(ValidationError, match="fuentes de US en conflicto"):
        resolve_work_item_id("US-1", None, "2")


def write_env(root: Path, body: str, name: str = "default") -> None:
    path = root / ".devkit" / "environments" / f"{name}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def test_gitlab_config_validation(tmp_path: Path) -> None:
    with pytest.raises(WorkItemUnavailable, match="falta"):
        load_gitlab_config(tmp_path, "default")
    write_env(tmp_path, "gitlab:\n  url: https://gitlab.example.com\n  project: grp/app\n  token_ref: GITLAB_TOKEN\n")
    assert load_gitlab_config(tmp_path, "default") == GitLabConfig("https://gitlab.example.com", "grp/app",
                                                                    "GITLAB_TOKEN")
    write_env(tmp_path, "gitlab:\n  url: http://gitlab.example.com\n  project: a\n  token_ref: ghp\n", "bad")
    with pytest.raises(ValidationError) as caught:
        load_gitlab_config(tmp_path, "bad")
    assert len(caught.value.problems) == 2
    with pytest.raises(ValidationError):
        load_gitlab_config(tmp_path, "../etc")


def test_provider_selection(tmp_path: Path) -> None:
    body = "gitlab:\n  url: https://g.example.com\n  project: a\n  token_ref: GL_TOKEN\n"
    write_env(tmp_path, "provider: gitlab\n" + body, "ok")
    assert load_gitlab_config(tmp_path, "ok").token_ref == "GL_TOKEN"
    write_env(tmp_path, "provider: github\n" + body, "gh")
    with pytest.raises(WorkItemUnavailable, match="pendiente"):
        load_gitlab_config(tmp_path, "gh")
    write_env(tmp_path, "provider: jira\n" + body, "jira")
    with pytest.raises(ValidationError, match="no soportado"):
        load_gitlab_config(tmp_path, "jira")


def test_gitlab_token_can_be_loaded_from_configured_env_file(tmp_path: Path) -> None:
    body = (
        "gitlab:\n  url: https://g.example.com\n  project: a\n"
        "  token_ref: GL_TOKEN\n  token_env_file: .env.dev\n"
    )
    write_env(tmp_path, body)
    (tmp_path / ".env.dev").write_text("OTHER=nope\nGL_TOKEN='secret-value'\n", encoding="utf-8")
    config = load_gitlab_config(tmp_path, "default")
    environment = load_provider_environment(tmp_path, config, {})
    assert environment == {"GL_TOKEN": "secret-value"}


def test_configured_token_file_never_overrides_exported_token(tmp_path: Path) -> None:
    body = (
        "gitlab:\n  url: https://g.example.com\n  project: a\n"
        "  token_ref: GL_TOKEN\n  token_env_file: .env.dev\n"
    )
    write_env(tmp_path, body)
    (tmp_path / ".env.dev").write_text("GL_TOKEN=file-value\n", encoding="utf-8")
    config = load_gitlab_config(tmp_path, "default")
    assert load_provider_environment(tmp_path, config, {"GL_TOKEN": "exported"})["GL_TOKEN"] == "exported"


@pytest.mark.parametrize("token_env_file", ["/tmp/.env", "../.env"])
def test_token_env_file_must_stay_inside_project(tmp_path: Path, token_env_file: str) -> None:
    body = (
        "gitlab:\n  url: https://g.example.com\n  project: a\n"
        f"  token_ref: GL_TOKEN\n  token_env_file: {token_env_file}\n"
    )
    write_env(tmp_path, body)
    with pytest.raises(ValidationError, match="token_env_file"):
        load_gitlab_config(tmp_path, "default")


def test_missing_configured_token_file_is_reported_without_secret(tmp_path: Path) -> None:
    body = (
        "gitlab:\n  url: https://g.example.com\n  project: a\n"
        "  token_ref: GL_TOKEN\n  token_env_file: .env.dev\n"
    )
    write_env(tmp_path, body)
    config = load_gitlab_config(tmp_path, "default")
    with pytest.raises(WorkItemUnavailable, match="fichero configurado"):
        load_provider_environment(tmp_path, config, {})


def test_gitlab_config_rejects_embedded_secret(tmp_path: Path) -> None:
    secret = "glpat-" + "a1B2c3D4e5F6g7H8i9J0"
    write_env(tmp_path, f"gitlab:\n  url: https://g.example.com\n  project: a\n  token_ref: X\n  token: {secret}\n")
    with pytest.raises(ValidationError, match="secreto"):
        load_gitlab_config(tmp_path, "default")


CONFIG = GitLabConfig("https://gitlab.example.com", "grp/app", "GITLAB_TOKEN")


def issue(description: str = ISSUE_BODY, updated: str = "2026-10-01T10:00:00Z") -> dict:
    return {"iid": 12, "title": "Login", "description": description, "updated_at": updated,
            "web_url": "https://gitlab.example.com/grp/app/-/issues/12", "state": "opened", "labels": ["us"]}


def test_adapter_fetches_read_only_with_encoded_project() -> None:
    calls: list[tuple[str, dict]] = []

    def transport(url: str, headers: dict) -> tuple[int, dict]:
        calls.append((url, headers))
        return 200, issue()

    item = GitLabIssuesAdapter(CONFIG, {"GITLAB_TOKEN": TOKEN_VALUE}, transport).fetch("12")
    assert calls[0][0] == "https://gitlab.example.com/api/v4/projects/grp%2Fapp/issues/12"
    assert calls[0][1]["PRIVATE-TOKEN"] == TOKEN_VALUE
    assert len(item.acceptance_criteria) == 3 and item.id == "12"


@pytest.mark.parametrize("status, text", [(401, "rechazó"), (403, "rechazó"), (404, "no existe"), (500, "inesperada")])
def test_adapter_errors_never_leak_token(status: int, text: str) -> None:
    adapter = GitLabIssuesAdapter(CONFIG, {"GITLAB_TOKEN": TOKEN_VALUE}, lambda u, h: (status, None))
    with pytest.raises(WorkItemUnavailable, match=text) as caught:
        adapter.fetch("12")
    assert TOKEN_VALUE not in str(caught.value)


def test_adapter_blocks_without_token() -> None:
    with pytest.raises(WorkItemUnavailable, match="GITLAB_TOKEN"):
        GitLabIssuesAdapter(CONFIG, {}, lambda u, h: (200, issue())).fetch("12")


def test_stale_detection_by_hash_and_updated_at() -> None:
    adapter = GitLabIssuesAdapter(CONFIG, {"GITLAB_TOKEN": "t"}, lambda u, h: (200, issue()))
    first = adapter.fetch("12")
    previous = first.to_json()
    assert check_stale(previous, first) == {"stale": False, "reasons": []}
    edited = GitLabIssuesAdapter(CONFIG, {"GITLAB_TOKEN": "t"},
                                 lambda u, h: (200, issue(ISSUE_BODY + "- otro", "2026-10-02T00:00:00Z"))).fetch("12")
    result = check_stale(previous, edited)
    assert result["stale"] and len(result["reasons"]) == 2
    assert check_stale(None, edited)["stale"] is False


# ----------------------------------------------------------------- baseline

PY = sys.executable


def write_project_yaml(root: Path, body: str) -> None:
    path = root / ".devkit" / "project.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def test_baseline_config_validation(tmp_path: Path) -> None:
    assert load_baseline_commands(tmp_path) == []
    write_project_yaml(tmp_path, "baseline:\n  commands:\n    - id: ok\n      argv: [echo, hi]\n")
    assert load_baseline_commands(tmp_path)[0].argv == ("echo", "hi")
    write_project_yaml(tmp_path, "baseline:\n  commands:\n    - id: a\n      argv: [bash, -c, 'rm -rf /']\n"
                                 "    - id: a\n      argv: []\n      timeout: 0\n")
    with pytest.raises(ValidationError) as caught:
        load_baseline_commands(tmp_path)
    text = " ".join(caught.value.problems)
    assert "no permitido" in text and "único" in text and "timeout" in text


def test_scrubbed_environment_drops_secrets() -> None:
    env = scrubbed_environment({"PATH": "/bin", "HOME": "/h", "GITLAB_TOKEN": "x", "MY_API_KEY": "y", "FOO": "z"})
    assert env == {"PATH": "/bin", "HOME": "/h"}


def make_commands(tmp_path: Path, spec: str) -> list:
    write_project_yaml(tmp_path, spec)
    return load_baseline_commands(tmp_path)


def test_baseline_classifies_outcomes(tmp_path: Path) -> None:
    spec = f"""baseline:
  commands:
    - id: build
      argv: ["{PY}", "-c", "print('ok')"]
    - id: tests
      argv: ["{PY}", "-c", "import sys; print('boom'); sys.exit(3)"]
"""
    report = run_baseline(tmp_path, make_commands(tmp_path, spec), {"PATH": "/usr/bin"})
    outcomes = {r["id"]: r["outcome"] for r in report["results"]}
    assert outcomes == {"build": "passed", "tests": "failed"}
    assert report["status"] == "red" and report["preexisting_failures"] == ["tests"]
    assert report["results"][1]["exit_code"] == 3


def test_baseline_not_runnable_and_timeout_are_unusable(tmp_path: Path) -> None:
    spec = f"""baseline:
  commands:
    - id: missing
      argv: [definitely-not-installed-xyz]
    - id: slow
      argv: ["{PY}", "-c", "import time; time.sleep(5)"]
      timeout: 1
"""
    report = run_baseline(tmp_path, make_commands(tmp_path, spec), {"PATH": "/usr/bin"})
    assert {r["id"]: r["outcome"] for r in report["results"]} == {"missing": "not_runnable", "slow": "timeout"}
    assert report["status"] == "unusable"


def test_baseline_does_not_pass_secrets_and_redacts_output(tmp_path: Path) -> None:
    code = "import os; print(os.environ.get('GITLAB_TOKEN', 'ausente')); print('AKIA' + 'ABCDEFGHIJKLMNOP')"
    spec = f"baseline:\n  commands:\n    - id: env\n      argv: [\"{PY}\", \"-c\", \"{code}\"]\n"
    report = run_baseline(tmp_path, make_commands(tmp_path, spec), {"PATH": "/usr/bin", "GITLAB_TOKEN": TOKEN_VALUE})
    tail = report["results"][0]["output_tail"]
    assert "ausente" in tail and TOKEN_VALUE not in tail and "AKIA" + "ABCDEFGHIJKLMNOP" not in tail


def test_compare_with_baseline_separates_regressions() -> None:
    baseline = {"preexisting_failures": ["lint", "ui"]}
    current = [{"id": "lint", "outcome": "failed"}, {"id": "unit", "outcome": "failed"},
               {"id": "ui", "outcome": "passed"}]
    assert compare_with_baseline(baseline, current) == {"regressions": ["unit"], "preexisting": ["lint"],
                                                        "fixed": ["ui"]}


# ------------------------------------------------------------------ context


def test_context_respects_budget_hidden_and_redaction(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("hola " + "AKIA" + "ABCDEFGHIJKLMNOP", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n" + "#" * 500, encoding="utf-8")
    (tmp_path / "a.py").write_text("x=1")
    (tmp_path / ".env").write_text("SECRET=1")
    detection, inventory = detect_stacks(tmp_path), build_inventory(tmp_path)
    context = build_context(tmp_path, inventory, detection, [".env", "no-existe.txt"], budget_bytes=100_000)
    paths = [s["path"] for s in context["sources"]]
    assert "README.md" in paths and "pyproject.toml" in paths and ".env" not in paths
    reasons = {e["path"]: e["reason"] for e in context["excluded"]}
    assert "oculto" in reasons[".env"] and reasons["no-existe.txt"] == "no existe"
    readme = next(s for s in context["sources"] if s["path"] == "README.md")
    assert readme["redactions"] == 1 and "AKIA" + "ABCDEFGHIJKLMNOP" not in readme["excerpt"]

    small = build_context(tmp_path, inventory, detection, [], budget_bytes=20)
    assert small["budget"]["used_bytes"] <= 20
    assert any(e["reason"] == "presupuesto agotado" for e in small["excluded"])


def test_context_honors_project_access_rules(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("x")
    rules = tmp_path / ".devkit" / "policies" / "access.rules"
    rules.parent.mkdir(parents=True)
    rules.write_text("hidden README.md\n")
    context = build_context(tmp_path, build_inventory(tmp_path), detect_stacks(tmp_path), [])
    assert context["sources"] == [] and context["excluded"][0]["path"] == "README.md"


# --------------------------------------------------------------------- plan


def work_item() -> dict:
    return {"id": "12", "title": "Login", "acceptance_criteria": [
        {"id": "AC-1", "text": "valida credenciales"}, {"id": "AC-2", "text": "bloquea tras 5 intentos"}]}


def good_plan() -> dict:
    return {
        "schema_version": 2, "summary": "Añade login", "rollback": "revertir el merge",
        "changes": [
            {"id": "C1", "title": "Use case", "files": ["src/Login.kt"], "acceptance_criteria": ["AC-1"],
             "tests": ["T1"], "risks": ["R1"]},
            {"id": "C2", "title": "Bloqueo", "files": ["src/Lock.kt"], "acceptance_criteria": ["AC-2"],
             "tests": ["T2"], "risks": ["R1"]},
        ],
        "tests": [{"id": "T1", "title": "login ok", "type": "unit", "covers": ["AC-1"]},
                  {"id": "T2", "title": "bloqueo", "type": "integration", "covers": ["AC-2"]}],
        "risks": [{"id": "R1", "level": "medium", "description": "sesión", "mitigation": "tests"}],
        "smoke": ["T1"],
    }


ACS = ["AC-1", "AC-2"]


def test_valid_plan_has_no_problems_and_renders() -> None:
    plan = good_plan()
    assert validate_plan(plan, ACS) == []
    markdown = render_markdown(plan, work_item())
    assert "AC-1: valida credenciales" in markdown and "## 6. Rollback Plan" in markdown


def test_plan_hash_is_stable_and_sensitive() -> None:
    plan = good_plan()
    assert plan_hash(plan) == plan_hash(json.loads(json.dumps(plan)))
    plan["summary"] = "otro"
    assert plan_hash(plan) != plan_hash(good_plan())


def test_plan_reports_each_gap() -> None:
    plan = good_plan()
    plan["tests"][1]["covers"] = ["AC-1"]
    plan["changes"][1]["acceptance_criteria"] = ["AC-9"]
    plan["risks"][0]["level"] = "extreme"
    plan["smoke"] = ["T99"]
    del plan["rollback"]
    text = " ".join(validate_plan(plan, ACS))
    for expected in ("AC-2: ningún cambio", "AC-2: ningún test", "AC-9", "level", "T99", "rollback"):
        assert expected in text


def test_plan_rejects_non_objects() -> None:
    assert validate_plan([], ACS) == ["el plan debe ser un objeto JSON"]
    assert validate_plan({"schema_version": 2}, ACS)


# -------------------------------------------------------------- skillsource

SHA = "a" * 40


def fake_github(scripts: bool = False, tag: str = "v1.0.0"):
    tree = [{"type": "blob", "path": "skill/SKILL.md", "sha": "b1"},
            {"type": "blob", "path": "skill/ref.md", "sha": "b2"}]
    if scripts:
        tree.append({"type": "blob", "path": "skill/scripts/run.sh", "sha": "b3"})
    calls: list[str] = []

    def get(url: str):
        calls.append(url)
        if url.endswith("/releases/latest"):
            return {"tag_name": tag}
        if "/commits/" in url:
            return {"sha": SHA}
        if "/git/trees/" in url:
            return {"tree": tree}
        if "/git/blobs/" in url:
            import base64
            return {"encoding": "base64", "content": base64.b64encode(b"# doc").decode()}
        raise AssertionError(url)

    return get, calls


ORIGIN = "github.com/android/skills"
ALLOWED = ("github.com/android/skills", "developer.android.com")


def test_origin_allowlist() -> None:
    check_origin(ORIGIN, ALLOWED)
    with pytest.raises(PolicyViolation, match="no permitido"):
        check_origin("github.com/evil/skills", ALLOWED)
    with pytest.raises(PolicyViolation):
        GitHubSkillSource(ALLOWED, fake_github()[0]).resolve("github.com/evil/skills")
    with pytest.raises(SkillSourceUnavailable, match="adaptador"):
        GitHubSkillSource(ALLOWED, fake_github()[0]).resolve("developer.android.com")


def test_script_detection() -> None:
    assert is_script("a/scripts/x") and is_script("a/b.sh") and not is_script("a/SKILL.md")


def test_github_snapshot_pins_tag_sha_and_hash() -> None:
    get, _ = fake_github()
    snapshot = GitHubSkillSource(ALLOWED, get).resolve(ORIGIN)
    assert (snapshot.tag, snapshot.commit_sha, snapshot.version_known) == ("v1.0.0", SHA, True)
    assert snapshot.content_hash.startswith("sha256:") and snapshot.scripts == ()


def test_materialize_skips_scripts(tmp_path: Path) -> None:
    get, _ = fake_github(scripts=True)
    source = GitHubSkillSource(ALLOWED, get)
    written = source.materialize(source.resolve(ORIGIN), tmp_path)
    assert sorted(written) == ["skill/SKILL.md", "skill/ref.md"]
    assert not (tmp_path / "skill" / "scripts").exists()


def test_run_keeps_pinned_version_until_refresh(tmp_path: Path) -> None:
    first = resolve_for_run(tmp_path, ORIGIN, GitHubSkillSource(ALLOWED, fake_github()[0]), None, ALLOWED)
    assert first["reused"] is False and first["diff"]["requires_review"] is False
    newer = GitHubSkillSource(ALLOWED, fake_github(scripts=True, tag="v2.0.0")[0])
    again = resolve_for_run(tmp_path, ORIGIN, newer, None, ALLOWED)
    assert again["reused"] is True and again["snapshot"]["tag"] == "v1.0.0"
    refreshed = resolve_for_run(tmp_path, ORIGIN, newer, None, ALLOWED, refresh=True)
    assert refreshed["diff"]["changed"] and refreshed["diff"]["new_scripts"] == ["skill/scripts/run.sh"]
    assert refreshed["diff"]["requires_review"] and refreshed["snapshot"]["pending_review"]
    assert load_lock(tmp_path)["skills"][ORIGIN]["tag"] == "v2.0.0"


def test_fallback_is_marked_unknown_version(tmp_path: Path) -> None:
    skill = tmp_path / "skills" / "mine"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("x")

    def offline(url: str):
        raise SkillSourceUnavailable("sin red")

    run_dir = tmp_path / "run"
    result = resolve_for_run(run_dir, ORIGIN, GitHubSkillSource(ALLOWED, offline),
                             LocalFallbackSource((tmp_path / "skills",)), ALLOWED)
    assert result["snapshot"]["source"] == "local-fallback" and result["snapshot"]["version_known"] is False
    with pytest.raises(SkillSourceUnavailable):
        resolve_for_run(tmp_path / "run2", ORIGIN, GitHubSkillSource(ALLOWED, offline), None, ALLOWED)
    with pytest.raises(SkillSourceUnavailable):
        LocalFallbackSource((tmp_path / "nada",)).resolve(ORIGIN)


def test_diff_without_previous_flags_scripts() -> None:
    snapshot = GitHubSkillSource(ALLOWED, fake_github(scripts=True)[0]).resolve(ORIGIN)
    assert diff_snapshots(None, snapshot)["requires_review"] is True


# --------------------------------------------------------------- CLI + runtime


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=repo, check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "feature/us-12-login")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    (tmp_path / "a.py").write_text("x=1\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "init")
    return tmp_path


def run_cli(*args: str):
    return CliRunner().invoke(main, list(args))


def test_cli_config_validate(repo: Path) -> None:
    assert run_cli("config", "validate", "--project-dir", str(repo)).exit_code == 0
    write_project_yaml(repo, "agent:\n  enabled: maybe\n")
    result = run_cli("config", "validate", "--project-dir", str(repo), "--evidence")
    assert result.exit_code == 1 and json.loads(result.output)["status"] == "failed"
    write_project_yaml(repo, "token: glpat-" + "a1B2c3D4e5F6g7H8i9J0\n")
    assert run_cli("config", "validate", "--project-dir", str(repo)).exit_code == 1


def test_cli_baseline_and_context_evidence(repo: Path) -> None:
    write_project_yaml(repo, f"baseline:\n  commands:\n    - id: ok\n      argv: [\"{PY}\", \"-c\", \"print(1)\"]\n")
    base = run_cli("baseline", "run", "--project-dir", str(repo), "--evidence", "--output", "out/baseline.json")
    assert base.exit_code == 0, base.output
    assert json.loads(base.output)["artifact_uri"] == "out/baseline.json"
    assert json.loads((repo / "out" / "baseline.json").read_text())["status"] in ("green", "red")
    ctx = run_cli("context", "build", "--project-dir", str(repo), "--evidence")
    assert ctx.exit_code == 0 and json.loads(ctx.output)["gate_id"] == "project_context"


def test_cli_workitem_blocked_without_environment(repo: Path) -> None:
    result = run_cli("workitem", "resolve", "--project-dir", str(repo))
    assert result.exit_code != 0 and "BLOCKED" in result.output


MANUAL_US = """---
id: US-42
title: Login biométrico
source: taiga
validated_by: Ana Analista
url: https://taiga.example.com/project/x/us/42
---
Como usuario quiero entrar con huella.

## Criterios de aceptación
- Acepta huella válida
- Rechaza huella inválida
"""


def test_cli_workitem_manual_file_produces_gate_evidence(repo: Path) -> None:
    (repo / "us.md").write_text(MANUAL_US)
    result = run_cli("workitem", "resolve", "--project-dir", str(repo), "--manual-file", "us.md", "--evidence")
    assert result.exit_code == 0, result.output
    evidence = json.loads(result.output)
    assert evidence["gate_id"] == "work_item_resolved" and evidence["status"] == "passed"
    assert "taiga" in evidence["summary"] and "Ana Analista" in evidence["summary"]


def test_cli_workitem_manual_file_requires_validator_and_criteria(repo: Path) -> None:
    (repo / "us.md").write_text(MANUAL_US.replace("validated_by: Ana Analista\n", ""))
    assert run_cli("workitem", "resolve", "--project-dir", str(repo), "--manual-file", "us.md").exit_code != 0
    (repo / "us.md").write_text(MANUAL_US.split("## Criterios")[0])
    result = run_cli("workitem", "resolve", "--project-dir", str(repo), "--manual-file", "us.md", "--evidence")
    assert result.exit_code == 1 and json.loads(result.output)["status"] == "failed"


def test_revised_story_keeps_snapshot_and_reapproves_successor_plan(repo: Path) -> None:
    (repo / "us.md").write_text(MANUAL_US)
    first = run_cli("workitem", "resolve", "--project-dir", str(repo), "--manual-file", "us.md",
                    "--output", ".devkit/wi-r1.json")
    assert first.exit_code == 0, first.output
    previous = repo / ".devkit/wi-r1.json"
    original = previous.read_bytes()
    (repo / "us.md").write_text(MANUAL_US.replace("quiero entrar con huella", "quiero autenticarme con huella"))
    revised = run_cli("workitem", "resolve", "--project-dir", str(repo), "--manual-file", "us.md",
                      "--previous", str(previous), "--output", ".devkit/wi-r2.json", "--evidence")
    assert revised.exit_code == 1 and "cambió" in json.loads(revised.output)["summary"]
    assert previous.read_bytes() == original
    plan_path = repo / ".devkit/plan-r2.json"
    plan_path.write_text(json.dumps({**good_plan(), "summary": "Revisado contra la nueva historia"}))
    current = repo / ".devkit/wi-r2.json"
    args = ["--plan", str(plan_path), "--work-item", str(current), "--project-dir", str(repo)]
    assert run_cli("plan", "validate", *args).exit_code == 0
    service = RunService(FileStateStore(repo / ".devkit/runs"))
    old = service.start("US-42", "feature/us-42", ProjectSettings())
    service.pause(old.run_id, "Historia revisada: se conserva el run anterior")
    successor = service.start("US-42", "feature/us-42", ProjectSettings())
    requested = run_cli("plan", "request-approval", successor.run_id, *args)
    assert requested.exit_code == 0, requested.output
    pending = service.list_approvals(successor.run_id)[0]
    granted = run_cli("run", "--project-dir", str(repo), "grant", successor.run_id, pending["id"],
                      "--user-message", "Apruebo este plan revisado y el run sucesor")
    assert granted.exit_code == 0, granted.output
    assert service.get(old.run_id).status == "paused"
    assert previous.read_bytes() == original
    assert service.list_approvals(successor.run_id)[0]["params_hash"] == plan_hash(json.loads(plan_path.read_text()))


def test_cli_plan_validate_render_and_approval_flow(repo: Path) -> None:
    (repo / "plan.json").write_text(json.dumps(good_plan()))
    (repo / "wi.json").write_text(json.dumps(work_item()))
    args = ["--plan", str(repo / "plan.json"), "--work-item", str(repo / "wi.json")]
    ok = run_cli("plan", "validate", "--project-dir", str(repo), *args, "--evidence")
    assert ok.exit_code == 0 and json.loads(ok.output)["gate_id"] == "plan_traceability"
    out = repo / "docs" / "plan.md"
    assert run_cli("plan", "render", *args, "--output", str(out)).exit_code == 0 and out.exists()
    params = json.loads(run_cli("plan", "approval-params", "--plan", str(repo / "plan.json")).output)
    assert params["plan_approval"] == plan_hash(good_plan())

    store = FileStateStore(repo / ".devkit" / "runs")
    state = RunService(store).start("12", "feature/us-12-login", ProjectSettings())
    store_state = store.load(state.run_id)
    store_state.current_state = "INIT.PLAN"
    store.save(store_state, store_state.version)
    requested = run_cli("plan", "request-approval", "--project-dir", str(repo), state.run_id, *args)
    assert requested.exit_code == 0, requested.output
    approvals = store.load(state.run_id).approvals
    assert approvals[0]["action"] == "plan_approval" and approvals[0]["params_hash"] == params["plan_approval"]

    broken = good_plan()
    del broken["tests"][0]["covers"]
    (repo / "plan.json").write_text(json.dumps(broken))
    assert run_cli("plan", "validate", "--project-dir", str(repo), *args).exit_code == 1
    assert run_cli("plan", "request-approval", "--project-dir", str(repo), state.run_id, *args).exit_code != 0


def test_cli_skills_denies_unknown_origin(repo: Path) -> None:
    store = FileStateStore(repo / ".devkit" / "runs")
    state = RunService(store).start("12", "feature/us-12-login", ProjectSettings())
    result = run_cli("skills", "resolve", "--project-dir", str(repo), state.run_id, "--origin", "github.com/evil/x")
    assert result.exit_code != 0 and "DENEGADO" in result.output


def test_manual_work_item_template_round_trips_through_gate(repo: Path) -> None:
    import re
    template = (Path(__file__).resolve().parents[2] / "skills" / "global" / "devkit-user-story-authoring"
                / "references" / "template-manual-work-item.md").read_text()
    block = re.search(r"```markdown\n(.*?)\n```", template, re.DOTALL).group(1)
    story = (block.replace("US-[ID]", "US-7")
             .replace("[Same title as the story heading]", "Login")
             .replace("[taiga | jira | azure-boards | other tracker name]", "taiga")
             .replace("[Person who confirmed the story is current]", "Ana")
             .replace("[Title]", "Login"))
    story = "\n".join(line for line in story.splitlines()
                      if not re.match(r"(url|state|updated_at|labels):", line))
    (repo / "us.md").write_text(story)
    result = run_cli("workitem", "resolve", "--project-dir", str(repo), "--manual-file", "us.md", "--evidence")
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["status"] == "passed"
