from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, unquote

import pytest
from click.testing import CliRunner
from devtools.cli import main
from devtools.runtime.baseline import (
    compare_with_baseline,
    load_baseline_commands,
    run_baseline,
    scrubbed_environment,
)
from devtools.runtime.context import build_context
from devtools.runtime.errors import PolicyViolation, ValidationError
from devtools.runtime.inventory import build_inventory
from devtools.runtime.plan import plan_hash, render_markdown, validate_plan
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.skillsource import (
    GitHubSkillSource,
    LocalFallbackSource,
    SkillSourceUnavailable,
    check_origin,
    diff_snapshots,
    is_script,
    load_lock,
    resolve_for_run,
)
from devtools.runtime.stackdetect import detect_stacks
from devtools.runtime.store import FileStateStore
from devtools.runtime.workitem import (
    GitLabConfig,
    GitLabIssuesAdapter,
    WorkItemUnavailable,
    check_stale,
    load_gitlab_config,
    load_provider_environment,
    parse_acceptance_criteria,
    resolve_work_item_id,
)

from .helpers import result as step_result
from .helpers import walk_to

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


def test_parse_acceptance_criteria_joins_indented_wrapped_lines() -> None:
    criteria = parse_acceptance_criteria(
        "## Criterios de aceptación\n"
        "- Con seis ingredientes, se compara con la referencia de\n"
        "  `3,46 s` sin degradar el resultado.\n"
        "- El número máximo es configurable.\n"
        "\n## Validación\n"
    )
    assert criteria == [
        {"id": "AC-1", "text": "Con seis ingredientes, se compara con la referencia de `3,46 s` sin degradar el resultado."},
        {"id": "AC-2", "text": "El número máximo es configurable."},
    ]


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
        "schema_version": 3, "summary": "Añade login", "rollback": "revertir el merge",
        "tutorial_overview": {
            "flow": "La vista solicita al caso de uso que valide las credenciales.",
            "learning_objectives": ["Separar la interacción de la vista de la lógica de login."],
            "prerequisites": ["Abrir el proyecto y localizar los tests de login existentes."],
        },
        "changes": [
            {"id": "C1", "title": "Use case", "files": ["src/Login.kt"], "acceptance_criteria": ["AC-1"],
             "tests": ["T1"], "risks": ["R1"]},
            {"id": "C2", "title": "Bloqueo", "files": ["src/Lock.kt"], "acceptance_criteria": ["AC-2"],
             "tests": ["T2"], "risks": ["R1"]},
        ],
        "implementation_steps": [
            {"id": "P1", "change_id": "C1", "title": "Crear el caso de uso", "file": "src/Login.kt",
             "target": "LoginUseCase", "operation": "create",
             "rationale": "Aislar la lógica de aplicación.", "pattern": "Caso de uso de Clean Architecture.",
             "code_language": "kotlin",
             "tutorial": {
                 "outcome": "Tendrás una clase que agrupa la operación de login.",
                 "context": "La vista la invocará sin acceder directamente a la lógica de aplicación.",
                 "pattern_explanation": "Un caso de uso representa una operación del sistema y separa responsabilidades.",
                 "actions": [
                     {"title": "Crear la clase", "operation": "create",
                      "location": "En el nuevo archivo src/Login.kt, después de los imports necesarios.",
                      "instruction": "Crea el archivo y añade la declaración completa de la clase.",
                      "why": "Así la operación tendrá una ubicación propia.",
                      "symbol": "LoginUseCase", "code": "class LoginUseCase {\n}",
                      "explanations": [{"fragment": "class LoginUseCase",
                                        "meaning": "Declara la clase que agrupa la operación."}]},
                     {"title": "Añadir la operación", "operation": "insert",
                      "location": "Dentro de LoginUseCase, antes de la llave de cierre.",
                      "instruction": "Añade la función completa sin eliminar la clase.",
                      "why": "La vista necesitará un punto de entrada para la operación.",
                      "symbol": "execute", "code": "fun execute() = Unit",
                      "explanations": [{"fragment": "fun execute()",
                                        "meaning": "Declara la función que expondrá el caso de uso."}]},
                 ],
                 "checks": [{"instruction": "Comprueba la declaración de execute en el editor.",
                             "expected": "La función está dentro de LoginUseCase.",
                             "on_failure": "Revisa las llaves de la clase y vuelve a colocar la función."}],
             },
             "test_refs": ["T1"], "depends_on": []},
            {"id": "P2", "change_id": "C2", "title": "Crear el bloqueo", "file": "src/Lock.kt",
             "target": "LoginLock", "operation": "create",
             "rationale": "Aplicar el criterio AC-2.", "pattern": "No se introduce un patrón nuevo.",
             "code_language": "kotlin",
             "tutorial": {
                 "outcome": "Tendrás el tipo que alojará el bloqueo de acceso.",
                 "context": "El caso de uso de login consultará este tipo.",
                 "pattern_explanation": "No hace falta un patrón nuevo para declarar un único tipo.",
                 "actions": [
                     {"title": "Crear el tipo", "operation": "create",
                      "location": "En el nuevo archivo src/Lock.kt.",
                      "instruction": "Crea el archivo con la clase indicada.",
                      "why": "Separa la responsabilidad del bloqueo.",
                      "symbol": "LoginLock", "code": "class LoginLock",
                      "explanations": [{"fragment": "LoginLock",
                                        "meaning": "Es el nombre del tipo que alojará el bloqueo."}]},
                 ],
                 "checks": [{"instruction": "Comprueba que el editor reconoce LoginLock.",
                             "expected": "La clase está declarada en src/Lock.kt.",
                             "on_failure": "Revisa el nombre y la ubicación del archivo."}],
             },
             "test_refs": ["T2"], "depends_on": ["P1"]},
        ],
        "tests": [{"id": "T1", "title": "login ok", "type": "unit", "covers": ["AC-1"]},
                  {"id": "T2", "title": "bloqueo", "type": "integration", "covers": ["AC-2"]}],
        "risks": [{"id": "R1", "level": "medium", "description": "sesión", "mitigation": "tests"}],
        "smoke": ["T1"],
    }


ACS = ["AC-1", "AC-2"]


def legacy_plan() -> dict:
    plan = good_plan()
    plan["schema_version"] = 2
    del plan["tutorial_overview"]
    for step in plan["implementation_steps"]:
        del step["tutorial"]
        step["instructions"] = "Añade la operación."
        step["declarations"] = f"class {step['target']}"
        step["functions"] = [{"name": "execute", "signature": "fun execute()", "code": "fun execute() = Unit"}]
    return plan


def auto_plan() -> dict:
    plan = good_plan()
    del plan["tutorial_overview"]
    for step in plan["implementation_steps"]:
        del step["tutorial"]
    return plan


def test_auto_plan_allows_no_tutorial_but_rejects_partial_tutorial() -> None:
    assert validate_plan(auto_plan(), ACS) == []
    for partial in ("overview", "step", "appendix"):
        plan = auto_plan()
        if partial == "overview":
            plan["tutorial_overview"] = good_plan()["tutorial_overview"]
        elif partial == "step":
            plan["implementation_steps"][0]["tutorial"] = good_plan()["implementation_steps"][0]["tutorial"]
        else:
            plan["tutorial_appendices"] = []
        assert any("tutorial" in problem for problem in validate_plan(plan, ACS))


@pytest.mark.parametrize("document", ["implementation_plan", "test_plan"])
def test_auto_plan_renders_and_checks_required_documents_only(tmp_path: Path, document: str) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(auto_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    args = ["plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
            "--work-item", str(item_file), "--output", str(tmp_path / "implementation-plan.md"), "--json"]
    runner = CliRunner()
    rendered = runner.invoke(main, args)
    assert rendered.exit_code == 0, rendered.output
    data = json.loads(rendered.output)
    assert set(data["documents"]) == {"implementation_plan", "test_plan"}
    assert all(Path(path).is_file() for path in data["documents"].values())
    assert "Guía de implementación manual" not in data["chat_markdown"]
    assert not (tmp_path / "PLAN DE IMPLEMENTACIÓN MANUAL.md").exists()
    assert any("auto" in warning for warning in data["warnings"])
    assert runner.invoke(main, [*args, "--check"]).exit_code == 0

    Path(data["documents"][document]).unlink()
    checked = runner.invoke(main, [*args, "--check"])
    assert checked.exit_code != 0 and "no existe" in checked.output


def test_auto_plan_rejects_reserved_manual_guide_as_output(tmp_path: Path) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(auto_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(tmp_path / "PLAN DE IMPLEMENTACIÓN MANUAL.md"),
    ])
    assert result.exit_code != 0 and "distintas" in result.output


def test_valid_plan_has_no_problems_and_renders() -> None:
    plan = good_plan()
    assert validate_plan(plan, ACS) == []
    markdown = render_markdown(plan, work_item())
    assert "AC-1: valida credenciales" in markdown and "## 6. Rollback Plan" in markdown
    from devtools.runtime.plan import render_manual_implementation_plan
    manual = render_manual_implementation_plan(plan, work_item())
    for expected in (
        "### P1: Crear el caso de uso", "## Antes de empezar",
        "La vista solicita al caso de uso", "Tendrás una clase", "#### 1. Crear la clase",
        "Dentro de LoginUseCase", "```kotlin\nfun execute() = Unit\n```",
        "`fun execute()`", "Declara la función", "#### Comprueba antes de continuar",
        "La función está dentro de LoginUseCase.", "Revisa las llaves", "`T1` — login ok",
    ):
        assert expected in manual
    assert manual.index("#### 1. Crear la clase") < manual.index("#### 2. Añadir la operación")
    assert manual.index("fun execute() = Unit") < manual.index("Declara la función")


def test_multirepo_plan_documents_show_repository_and_all_unit_files() -> None:
    from devtools.runtime.plan import render_manual_implementation_plan

    plan = good_plan()
    plan["changes"][0]["repo_id"] = "middleware"
    plan["changes"][0]["files"].append("tests/prueba con espacio.kt")
    plan["implementation_steps"][0]["files"] = ["src/Login.kt", "tests/prueba con espacio.kt"]
    markdown = render_markdown(plan, work_item())
    manual = render_manual_implementation_plan(plan, work_item())
    assert "**Repository**: `middleware`" in markdown
    assert "**Repositorio:** `middleware`" in manual
    assert "`tests/prueba con espacio.kt`" in manual


def test_plan_render_writes_and_links_all_documents_without_qa_cards(tmp_path: Path) -> None:
    plan_file = tmp_path / "plan.json"
    item_file = tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    output = tmp_path / "revisión con espacios" / "implementation-plan.md"
    output.parent.mkdir()
    test_plan = output.parent / "test-plan.md"
    test_plan.write_text("contenido obsoleto", encoding="utf-8")

    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(output),
    ])

    assert result.exit_code == 0, result.output
    manual = output.parent / "PLAN DE IMPLEMENTACIÓN MANUAL.md"
    assert manual.is_file() and "### P1: Crear el caso de uso" in manual.read_text(encoding="utf-8")
    assert output.is_file() and test_plan.is_file()
    links = []
    for label, path in (
        ("Guía de implementación manual", manual),
        ("Plan de implementación", output),
        ("Plan de pruebas", test_plan),
    ):
        link = f"[{label}](<{quote(path.resolve().as_posix(), safe='/: ')}>)"
        assert link in result.output
        links.append(link)
    assert [result.output.index(link) for link in links] == sorted(result.output.index(link) for link in links)
    content = test_plan.read_text(encoding="utf-8")
    assert "contenido obsoleto" not in content
    assert "No hay fichas QA detalladas" in content
    assert "`T1` — login ok (unit)" in content and "`T2` — bloqueo (integration)" in content
    assert "AC-1" in content and "AC-2" in content
    smoke = content.split("## Smoke crítico", 1)[1].split("\n## ", 1)[0]
    assert "`T1` — login ok" in smoke and "`T2`" not in smoke
    assert "No hay fichas QA detalladas" in result.output


def test_plan_render_json_returns_real_paths_hash_and_qa_limitations(tmp_path: Path) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    output = tmp_path / "otra revisión" / "plan.md"

    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(output), "--json",
    ])

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["plan_hash"] == plan_hash(good_plan())
    assert data["documents"] == {
        "manual_guide": (output.parent / "PLAN DE IMPLEMENTACIÓN MANUAL.md").resolve().as_posix(),
        "implementation_plan": output.resolve().as_posix(),
        "test_plan": (output.parent / "test-plan.md").resolve().as_posix(),
    }
    assert all(Path(path).is_file() for path in data["documents"].values())
    assert data["chat_markdown"] == "\n".join([
        "### 📋 Documentos de INIT", "",
        f"- [Guía de implementación manual](<{quote(data['documents']['manual_guide'], safe='/: ')}>)",
        f"- [Plan de implementación](<{quote(data['documents']['implementation_plan'], safe='/: ')}>)",
        f"- [Plan de pruebas](<{quote(data['documents']['test_plan'], safe='/: ')}>)",
    ])
    assert any("No hay fichas QA detalladas" in warning for warning in data["warnings"])


def test_plan_render_chat_links_escape_special_path_characters(tmp_path: Path) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    folder = "revisión #1 0%" if sys.platform == "win32" else "revisión #1 > 0% ?"
    output = tmp_path / folder / "plan.md"

    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(output), "--json",
    ])

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    for path in data["documents"].values():
        target = quote(path, safe="/: ")
        assert f"(<{target}>)" in data["chat_markdown"]
        assert unquote(target) == path and Path(unquote(target)).is_file()
    assert "%23" in data["chat_markdown"] and "%25" in data["chat_markdown"]
    if sys.platform != "win32":
        assert "%3E" in data["chat_markdown"] and "%3F" in data["chat_markdown"]


def test_plan_render_keeps_detailed_qa_cards_and_smoke(tmp_path: Path) -> None:
    plan = good_plan()
    plan["test_cards"] = [{
        "id": "TC-1", "title": "Acceso válido", "ac_refs": ["AC-1"], "layer": "e2e",
        "automation": "full", "device": "emulator", "preconditions": ["Sesión cerrada"],
        "steps": [
            {"kind": "action", "do": "launch"},
            {"kind": "assert", "check": "layout_contains", "expect": "Inicio"},
        ],
    }]
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")

    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(tmp_path / "plan.md"), "--json",
    ])

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    content = Path(data["documents"]["test_plan"]).read_text(encoding="utf-8")
    for expected in (
        "TC-1 — Acceso válido", "Sesión cerrada", "1. `launch`",
        "2. Verificar: `layout_contains` → `Inicio`", "`T1` — login ok", "## Smoke crítico",
    ):
        assert expected in content
    assert not data["warnings"] and "No hay fichas QA detalladas" not in content


@pytest.mark.parametrize("document", [
    "PLAN DE IMPLEMENTACIÓN MANUAL.md", "implementation-plan.md", "test-plan.md",
])
def test_plan_render_check_detects_edited_documents_without_overwriting(tmp_path: Path, document: str) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    args = [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(tmp_path / "implementation-plan.md"), "--json",
    ]
    runner = CliRunner()
    rendered = runner.invoke(main, args)
    assert rendered.exit_code == 0, rendered.output
    verified = runner.invoke(main, [*args, "--check"])
    assert verified.exit_code == 0 and json.loads(verified.output) == json.loads(rendered.output)

    changed = tmp_path / document
    changed.write_text("editado después de la aprobación", encoding="utf-8")
    refused = runner.invoke(main, [*args, "--check"])
    assert refused.exit_code != 0 and "no corresponde" in refused.output
    assert changed.read_text(encoding="utf-8") == "editado después de la aprobación"


def test_plan_render_check_works_with_windows_newline_translation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    original_write = Path.write_text

    def windows_write(path: Path, data: str, encoding: str | None = None, errors: str | None = None,
                      newline: str | None = None) -> int:
        translated = data.replace("\n", "\r\n") if newline is None else data
        return original_write(path, translated, encoding=encoding, errors=errors, newline="")

    monkeypatch.setattr(Path, "write_text", windows_write)
    args = [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(tmp_path / "plan.md"), "--json",
    ]
    assert CliRunner().invoke(main, args).exit_code == 0
    verified = CliRunner().invoke(main, [*args, "--check"])
    assert verified.exit_code == 0, verified.output


def test_plan_render_check_detects_missing_document_without_creating_it(tmp_path: Path) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    args = [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(tmp_path / "plan.md"),
    ]
    runner = CliRunner()
    assert runner.invoke(main, args).exit_code == 0
    test_plan = tmp_path / "test-plan.md"
    test_plan.unlink()

    result = runner.invoke(main, [*args, "--check"])

    assert result.exit_code != 0 and "no existe" in result.output
    assert not test_plan.exists()


def test_plan_render_check_detects_changed_source_plan(tmp_path: Path) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    original_plan = good_plan()
    plan_file.write_text(json.dumps(original_plan), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    args = [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(tmp_path / "plan.md"),
    ]
    runner = CliRunner()
    assert runner.invoke(main, args).exit_code == 0
    original_markdown = (tmp_path / "plan.md").read_text(encoding="utf-8")
    plan_file.write_text(json.dumps({**original_plan, "summary": "Plan revisado"}), encoding="utf-8")

    result = runner.invoke(main, [*args, "--check"])

    assert result.exit_code != 0 and "no corresponde" in result.output
    assert (tmp_path / "plan.md").read_text(encoding="utf-8") == original_markdown


@pytest.mark.parametrize("output_name", [
    "test-plan.md", "PLAN DE IMPLEMENTACIÓN MANUAL.md", "plan.json", "work-item.json",
])
def test_plan_render_rejects_output_collisions_before_writing(tmp_path: Path, output_name: str) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    original_plan, original_item = plan_file.read_bytes(), item_file.read_bytes()

    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(tmp_path / output_name),
    ])

    assert result.exit_code != 0 and "distintas" in result.output
    assert plan_file.read_bytes() == original_plan and item_file.read_bytes() == original_item
    assert not (tmp_path / "test-plan.md").exists()
    assert not (tmp_path / "PLAN DE IMPLEMENTACIÓN MANUAL.md").exists()


@pytest.mark.parametrize("input_name", ["test-plan.md", "PLAN DE IMPLEMENTACIÓN MANUAL.md"])
def test_plan_render_does_not_overwrite_input_with_side_document(tmp_path: Path, input_name: str) -> None:
    plan_file, item_file = tmp_path / input_name, tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    original = plan_file.read_bytes()

    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(tmp_path / "plan.md"),
    ])

    assert result.exit_code != 0 and "distintas" in result.output
    assert plan_file.read_bytes() == original
    assert not (tmp_path / "plan.md").exists()


def test_plan_render_rejects_symlink_colliding_with_side_document(tmp_path: Path) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    output = tmp_path / "plan.md"
    output.symlink_to(tmp_path / "test-plan.md")

    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(output),
    ])

    assert result.exit_code != 0 and "distintas" in result.output
    assert not (tmp_path / "test-plan.md").exists()
    assert not (tmp_path / "PLAN DE IMPLEMENTACIÓN MANUAL.md").exists()


def test_plan_render_rejects_hardlinked_outputs(tmp_path: Path) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    output = tmp_path / "plan.md"
    output.write_text("contenido existente", encoding="utf-8")
    (tmp_path / "test-plan.md").hardlink_to(output)

    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(output),
    ])

    assert result.exit_code != 0 and "distintas" in result.output
    assert output.read_text(encoding="utf-8") == "contenido existente"
    assert (tmp_path / "test-plan.md").read_text(encoding="utf-8") == "contenido existente"
    assert not (tmp_path / "PLAN DE IMPLEMENTACIÓN MANUAL.md").exists()


def test_plan_render_reports_document_write_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    original_write = Path.write_text

    def fail_test_plan(path: Path, data: str, encoding: str | None = None, errors: str | None = None,
                       newline: str | None = None) -> int:
        if path.name == "test-plan.md":
            raise PermissionError("sin permiso")
        return original_write(path, data, encoding=encoding, errors=errors, newline=newline)

    monkeypatch.setattr(Path, "write_text", fail_test_plan)
    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(tmp_path / "plan.md"),
    ])

    assert result.exit_code != 0
    assert "no se pudo escribir" in result.output and "test-plan.md" in result.output
    assert "Plan escrito" not in result.output


def test_plan_hash_is_stable_and_sensitive() -> None:
    plan = good_plan()
    assert plan_hash(plan) == plan_hash(json.loads(json.dumps(plan)))
    plan["implementation_steps"][0]["tutorial"]["actions"][1]["why"] = "Otro motivo."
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


def test_plan_requires_concrete_manual_implementation_details() -> None:
    plan = good_plan()
    del plan["implementation_steps"][0]["tutorial"]["actions"][1]["code"]
    plan["implementation_steps"][1]["depends_on"] = ["P2"]
    problems = " ".join(validate_plan(plan, ACS))
    assert "implementation_steps[0].tutorial.actions[1].code" in problems
    assert "deben referenciar pasos anteriores" in problems


@pytest.mark.parametrize("mutate, expected", [
    (lambda plan: plan.pop("tutorial_overview"), "tutorial_overview"),
    (lambda plan: plan["tutorial_overview"].update(learning_objectives=[]), "learning_objectives"),
    (lambda plan: plan["implementation_steps"][0].pop("tutorial"), "implementation_steps[0].tutorial"),
    (lambda plan: plan["implementation_steps"][0]["tutorial"].pop("pattern_explanation"), "pattern_explanation"),
    (lambda plan: plan["implementation_steps"][0]["tutorial"]["actions"][0].pop("location"), ".location"),
    (lambda plan: plan["implementation_steps"][0]["tutorial"]["actions"][0].pop("why"), ".why"),
    (lambda plan: plan["implementation_steps"][0]["tutorial"]["actions"][0].pop("symbol"), ".symbol"),
    (lambda plan: plan["implementation_steps"][0]["tutorial"]["actions"][0].update(explanations=[]),
     ".explanations"),
    (lambda plan: plan["implementation_steps"][0]["tutorial"]["actions"][0]["explanations"][0].update(
        fragment="código inexistente"), ".fragment"),
    (lambda plan: plan["implementation_steps"][0]["tutorial"]["checks"][0].pop("expected"), ".expected"),
    (lambda plan: plan["implementation_steps"][0]["tutorial"]["checks"][0].pop("on_failure"), ".on_failure"),
])
def test_plan_requires_educational_guide_content(mutate, expected: str) -> None:
    plan = good_plan()
    mutate(plan)
    assert expected in " ".join(validate_plan(plan, ACS))


def test_plan_supports_steps_without_functions_or_code_when_explained() -> None:
    plan = good_plan()
    tutorial = plan["implementation_steps"][0]["tutorial"]
    tutorial["actions"] = [{
        "title": "Activar la opción", "operation": "configure",
        "location": "En la configuración del target principal.",
        "instruction": "Activa la opción de compilación indicada.",
        "why": "Permite que el target incluya el archivo.",
    }]
    assert "no_code_reason" in " ".join(validate_plan(plan, ACS))
    tutorial["no_code_reason"] = "La configuración se realiza en la interfaz del IDE, sin pegar código."
    assert validate_plan(plan, ACS) == []
    from devtools.runtime.plan import render_manual_implementation_plan
    assert tutorial["no_code_reason"] in render_manual_implementation_plan(plan, work_item())


def test_guide_distinguishes_replacement_and_removal_and_escapes_code_fences() -> None:
    plan = good_plan()
    actions = plan["implementation_steps"][0]["tutorial"]["actions"]
    actions[0].update(operation="replace", instruction="Sustituye la clase existente por este contenido.")
    actions[1].update(
        operation="remove", instruction="Elimina únicamente este fragmento.", code="```old```",
        explanations=[{"fragment": "```", "meaning": "Marca el fragmento anterior que se retira."}],
    )
    assert validate_plan(plan, ACS) == []
    from devtools.runtime.plan import render_manual_implementation_plan
    manual = render_manual_implementation_plan(plan, work_item())
    assert "Qué hacer (sustituir)" in manual and "Fragmento que debes retirar" in manual
    assert "````kotlin\n```old```\n````" in manual
    assert "```` ``` ````: Marca el fragmento" in manual


def ios_guide_plan() -> dict:
    plan = good_plan()
    plan["tutorial_overview"]["environments"] = [{"module": "ios", "profile": "ios-uikit"}]
    step = plan["implementation_steps"][0]
    step.update(file="ios/Entities/Countdown.swift", target="Countdown", code_language="swift")
    plan["changes"][0]["files"] = [step["file"]]
    step["tutorial"]["actions"] = [{
        "title": "Crear el tipo en Xcode", "operation": "create",
        "location": "En Xcode, en el grupo Entities.",
        "instruction": "Usa File > New > File y selecciona el target de la aplicación.",
        "why": "El cálculo tendrá una ubicación propia.",
        "symbol": "Countdown", "code": "struct Countdown {}",
        "explanations": [{"fragment": "struct Countdown", "meaning": "Declara el tipo."}],
    }]
    return plan


def pbx_registration_action() -> dict:
    code = "0123456789ABCDEF01234567 /* Countdown.swift in Sources */ = {isa = PBXBuildFile; };"
    return {
        "title": "Registrar el archivo", "operation": "insert",
        "location": "En project.pbxproj, sección PBXBuildFile.",
        "instruction": "Inserta la referencia de compilación.",
        "why": "Relaciona el archivo con la fase de fuentes.",
        "symbol": "PBXBuildFile", "code": code,
        "explanations": [{"fragment": "isa = PBXBuildFile", "meaning": "Declara la referencia."}],
    }


@pytest.mark.parametrize("profile", ["ios-uikit", "ios-swiftui"])
def test_ios_manual_guide_defaults_to_xcode(profile: str) -> None:
    from devtools.runtime.plan import render_manual_implementation_plan

    plan = ios_guide_plan()
    plan["tutorial_overview"]["environments"][0]["profile"] = profile
    assert validate_plan(plan, ACS) == []
    manual = render_manual_implementation_plan(plan, work_item())
    assert "Xcode" in manual and "File > New > File" in manual
    assert "Target Membership" in manual and "Compile Sources" in manual
    assert "project.pbxproj" in manual
    assert manual.index("Entornos de trabajo") < manual.index("## Pasos de implementación")


def test_ios_manual_guide_honors_an_explicit_alternative_editor() -> None:
    from devtools.runtime.plan import render_manual_implementation_plan

    plan = ios_guide_plan()
    plan["tutorial_overview"]["environments"][0]["ide"] = "Visual Studio Code"
    step = plan["implementation_steps"][0]
    step["tutorial"]["actions"][0].update(
        title="Crear el tipo en Visual Studio Code",
        location="En Visual Studio Code, dentro de ios/Entities.",
        instruction="Crea Countdown.swift y escribe el contenido.",
    )
    step["tutorial"]["actions"].append(pbx_registration_action())
    assert validate_plan(plan, ACS) == []
    manual = render_manual_implementation_plan(plan, work_item())
    assert "Visual Studio Code" in manual
    assert "Xcode (por defecto)" not in manual
    assert "File > New > File" not in manual
    assert "isa = PBXBuildFile" in manual


def test_xcode_plan_rejects_manual_pbx_registration_but_accepts_ide_configuration() -> None:
    plan = ios_guide_plan()
    actions = plan["implementation_steps"][0]["tutorial"]["actions"]
    actions.append(pbx_registration_action())
    problems = validate_plan(plan, ACS)
    assert any("implementation_steps[0].tutorial.actions[1]" in p and "Xcode" in p for p in problems)

    actions.pop()
    actions.append({
        "title": "Comprobar el target", "operation": "inspect",
        "location": "En Xcode, en File Inspector y Compile Sources.",
        "instruction": "Verifica el target sin editar project.pbxproj a mano.",
        "why": "Evita duplicados en la app y la extensión.",
    })
    actions.append({
        "title": "Configurar el target", "operation": "configure",
        "location": "En Xcode, en Build Settings del target.",
        "instruction": "Selecciona la configuración de compilación requerida.",
        "why": "El ajuste no se crea automáticamente con el archivo.",
    })
    assert validate_plan(plan, ACS) == []


@pytest.mark.parametrize("section, code", [
    ("PBXFileReference", "AABBCCDDEEFF001122334455 = {isa = PBXFileReference; };"),
    ("PBXGroup", "AABBCCDDEEFF001122334455 /* Countdown.swift */,"),
    ("PBXSourcesBuildPhase", "AABBCCDDEEFF001122334455 /* Countdown.swift in Sources */,"),
])
def test_xcode_plan_rejects_each_generated_pbx_registration(section: str, code: str) -> None:
    plan = ios_guide_plan()
    action = pbx_registration_action()
    action.update(
        location=f"En project.pbxproj, sección {section}.",
        symbol=section, code=code,
        explanations=[{"fragment": "AABBCCDDEEFF001122334455", "meaning": "Identifica la referencia."}],
    )
    plan["implementation_steps"][0]["tutorial"]["actions"].append(action)
    assert any("Xcode" in problem for problem in validate_plan(plan, ACS))


@pytest.mark.parametrize("ide", ["Xcode", "xcode", "Xcode 16.4"])
def test_explicit_xcode_versions_keep_the_registration_guard(ide: str) -> None:
    from devtools.runtime.plan import render_manual_implementation_plan

    plan = ios_guide_plan()
    plan["tutorial_overview"]["environments"][0]["ide"] = ide
    assert f"`{ide}` (indicado)" in render_manual_implementation_plan(plan, work_item())
    plan["implementation_steps"][0]["tutorial"]["actions"].append(pbx_registration_action())
    assert any("Xcode" in problem for problem in validate_plan(plan, ACS))


def test_xcode_registration_blocks_cli_plan_validation_and_render(tmp_path: Path) -> None:
    plan = ios_guide_plan()
    plan["implementation_steps"][0]["tutorial"]["actions"].append(pbx_registration_action())
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    args = ["--project-dir", str(tmp_path), "--plan", str(plan_file), "--work-item", str(item_file)]
    runner = CliRunner()
    validation = runner.invoke(main, ["plan", "validate", *args, "--evidence"])
    assert validation.exit_code != 0 and "Xcode" in validation.output
    rendering = runner.invoke(main, ["plan", "render", *args, "--output", str(tmp_path / "plan.md")])
    assert rendering.exit_code != 0 and "Xcode" in rendering.output
    assert not (tmp_path / "PLAN DE IMPLEMENTACIÓN MANUAL.md").exists()


def test_xcode_registration_check_only_applies_to_the_ios_module() -> None:
    plan = ios_guide_plan()
    plan["implementation_steps"][1]["tutorial"]["actions"].append(pbx_registration_action())
    assert validate_plan(plan, ACS) == []


def test_ios_manual_guide_renders_optional_alternative_appendix_and_hashes_it(tmp_path: Path) -> None:
    plan = ios_guide_plan()
    plan["tutorial_appendices"] = [{
        "title": "Registro con otro IDE", "context": "Solo si no se utiliza Xcode.",
        "actions": [pbx_registration_action()],
    }]
    assert validate_plan(plan, ACS) == []
    original_hash = plan_hash(plan)
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    args = [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(tmp_path / "implementation-plan.md"), "--json",
    ]
    runner = CliRunner()
    rendered = runner.invoke(main, args)
    assert rendered.exit_code == 0, rendered.output
    assert json.loads(rendered.output)["plan_hash"] == original_hash
    manual = (tmp_path / "PLAN DE IMPLEMENTACIÓN MANUAL.md").read_text(encoding="utf-8")
    assert manual.index("## Al terminar") < manual.index("## Apéndices opcionales")
    assert "Registro con otro IDE" in manual and "isa = PBXBuildFile" in manual
    assert runner.invoke(main, [*args, "--check"]).exit_code == 0

    plan["tutorial_appendices"][0]["context"] = "Otro texto sujeto a aprobación."
    assert plan_hash(plan) != original_hash
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    rejected = runner.invoke(main, [*args, "--check"])
    assert rejected.exit_code != 0 and "no corresponde" in rejected.output


@pytest.mark.parametrize("value, expected", [
    ("Xcode", "environments"),
    ([{"module": "ios", "profile": "desconocido"}], "profile"),
    ([{"module": "ios", "profile": []}], "profile"),
    ([{"module": "ios", "profile": {}}], "profile"),
    ([{"module": [], "profile": "ios-uikit"}], "module"),
    ([{"module": "ios", "profile": "ios-uikit", "ide": ""}], "ide"),
    ([{"module": "ios", "profile": "ios-uikit", "ide": []}], "ide"),
    ([{"module": "../ios", "profile": "ios-uikit"}], "module"),
    ([{"module": "ios", "profile": "ios-uikit"}, {"module": "ios", "profile": "ios-swiftui"}], "module"),
])
def test_manual_guide_rejects_invalid_environments(value, expected: str) -> None:
    plan = ios_guide_plan()
    plan["tutorial_overview"]["environments"] = value
    assert expected in " ".join(validate_plan(plan, ACS))


def test_manual_guide_rejects_invalid_appendix() -> None:
    plan = ios_guide_plan()
    plan["tutorial_appendices"] = [{"title": "Otro IDE", "context": "Opcional", "actions": [{}]}]
    problems = " ".join(validate_plan(plan, ACS))
    assert "tutorial_appendices[0].actions[0]" in problems


def test_old_and_non_ios_manual_guides_do_not_gain_an_xcode_default() -> None:
    from devtools.runtime.plan import render_manual_implementation_plan

    plan = good_plan()
    old_manual = render_manual_implementation_plan(plan, work_item())
    plan["tutorial_overview"]["environments"] = [{"module": ".", "profile": "android-compose"}]
    assert validate_plan(plan, ACS) == []
    assert render_manual_implementation_plan(plan, work_item()) == old_manual
    assert "Xcode" not in old_manual


def test_nested_other_stack_does_not_inherit_the_ios_environment() -> None:
    plan = ios_guide_plan()
    plan["tutorial_overview"]["environments"].append({
        "module": "ios/shared", "profile": "kmp",
    })
    step = plan["implementation_steps"][0]
    step["file"] = "ios/shared/Shared.kt"
    plan["changes"][0]["files"] = [step["file"]]
    step["tutorial"]["actions"].append(pbx_registration_action())
    assert validate_plan(plan, ACS) == []


def test_ios_modules_can_use_distinct_editors() -> None:
    from devtools.runtime.plan import render_manual_implementation_plan

    plan = ios_guide_plan()
    plan["tutorial_overview"]["environments"].append({
        "module": "ios/widget", "profile": "ios-swiftui", "ide": "Visual Studio Code",
    })
    step = plan["implementation_steps"][0]
    step["file"] = "ios/widget/Countdown.swift"
    plan["changes"][0]["files"] = [step["file"]]
    step["tutorial"]["actions"][0].update(
        title="Crear el tipo en Visual Studio Code",
        location="En Visual Studio Code, dentro de ios/widget.",
        instruction="Crea Countdown.swift y escribe el contenido.",
    )
    step["tutorial"]["actions"].append(pbx_registration_action())
    assert validate_plan(plan, ACS) == []
    manual = render_manual_implementation_plan(plan, work_item())
    assert "Xcode (por defecto)" in manual and "Visual Studio Code" in manual


def test_manual_guide_editor_choice_changes_approval_hash() -> None:
    plan = ios_guide_plan()
    original = plan_hash(plan)
    plan["tutorial_overview"]["environments"][0]["ide"] = "Visual Studio Code"
    assert plan_hash(plan) != original


def test_documented_swift_tutorial_matches_the_plan_contract() -> None:
    reference = (Path(__file__).resolve().parents[2] / "skills" / "global" /
                 "devkit-run-initialization" / "references" / "manual-guide.md").read_text(encoding="utf-8")
    blocks = reference.split("```json\n")
    overview = json.loads(blocks[1].split("\n```", 1)[0])
    step = json.loads(blocks[2].split("\n```", 1)[0])
    plan = good_plan()
    plan["tutorial_overview"] = overview
    plan["implementation_steps"] = [step]
    plan["changes"] = [{
        "id": "C1", "title": "Cuenta", "files": [step["file"]],
        "acceptance_criteria": ["AC-1"], "tests": ["T1"], "risks": ["R1"],
    }]
    plan["tests"] = [{"id": "T1", "title": "Fin de la cuenta", "type": "unit", "covers": ["AC-1"]}]
    plan.update(json.loads(blocks[3].split("\n```", 1)[0]))
    assert validate_plan(plan, ["AC-1"]) == []
    from devtools.runtime.plan import render_manual_implementation_plan
    manual = render_manual_implementation_plan(plan, work_item())
    assert "File > New > File" in manual and "```swift\nstruct Countdown" in manual
    assert "`elapsed >= duration`: Devuelve true" in manual
    assert "Resultado esperado" in manual and "`T1` — Fin de la cuenta" in manual
    assert manual.index("## Al terminar") < manual.index("Uso de otro IDE")


def test_initialization_manual_skill_matches_workspace_copy() -> None:
    root = Path(__file__).resolve().parents[2]
    source = root / "skills" / "global" / "devkit-run-initialization"
    workspace = root / ".github" / "skills" / "devkit-run-initialization"
    for relative in ("SKILL.md", "references/manual-guide.md"):
        assert (source / relative).read_bytes() == (workspace / relative).read_bytes()


def test_plan_v3_does_not_hide_legacy_code_fields() -> None:
    plan = good_plan()
    plan["implementation_steps"][0]["functions"] = [
        {"name": "execute", "signature": "fun execute()", "code": "fun execute() = Unit"}
    ]
    assert "implementation_steps[0].functions" in " ".join(validate_plan(plan, ACS))


def test_plan_v3_requires_a_step_for_every_change_and_named_tests() -> None:
    plan = good_plan()
    plan["implementation_steps"].pop()
    plan["tests"][0].pop("title")
    problems = " ".join(validate_plan(plan, ACS))
    assert "C2: ningún paso de implementación" in problems
    assert "tests[0].title" in problems


def test_tutorial_steps_still_form_resumable_manual_units() -> None:
    from devtools.runtime.units import units_from_plan
    units = units_from_plan(good_plan(), owner="human")
    assert [unit["id"] for unit in units] == ["P1", "P2"]
    assert [(unit["files"], unit["tests"], unit["owner"]) for unit in units] == [
        (["src/Login.kt"], ["T1"], "human"),
        (["src/Lock.kt"], ["T2"], "human"),
    ]


def test_plan_legacy_read_compatibility_requires_explicit_opt_in() -> None:
    plan = legacy_plan()
    assert any("schema_version" in problem for problem in validate_plan(plan, ACS))
    assert validate_plan(plan, ACS, allow_legacy=True) == []
    del plan["implementation_steps"]
    assert validate_plan(plan, ACS, allow_legacy=True) == []


def test_plan_render_supports_legacy_guide_with_warning(tmp_path: Path) -> None:
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(legacy_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    output = tmp_path / "implementation-plan.md"
    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(output),
    ])
    assert result.exit_code == 0, result.output
    assert "formato anterior" in result.output
    manual = (tmp_path / "PLAN DE IMPLEMENTACIÓN MANUAL.md").read_text(encoding="utf-8")
    assert "formato anterior" in manual and "`execute`" in manual


def test_plan_render_rejects_legacy_without_manual_steps_before_writing(tmp_path: Path) -> None:
    plan = legacy_plan()
    del plan["implementation_steps"]
    plan_file, item_file = tmp_path / "plan.json", tmp_path / "work-item.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    output = tmp_path / "implementation-plan.md"
    result = CliRunner().invoke(main, [
        "plan", "render", "--project-dir", str(tmp_path), "--plan", str(plan_file),
        "--work-item", str(item_file), "--output", str(output),
    ])
    assert result.exit_code != 0 and "no incluye pasos manuales" in result.output
    assert not output.exists()


def test_plan_rejects_non_objects() -> None:
    assert validate_plan([], ACS) == ["el plan debe ser un objeto JSON"]
    assert validate_plan({"schema_version": 3}, ACS)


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
    broken = good_plan()
    del broken["implementation_steps"][0]["tutorial"]["checks"]
    (repo / "plan.json").write_text(json.dumps(broken))
    result = run_cli("plan", "request-approval", "--project-dir", str(repo), state.run_id, *args)
    assert result.exit_code != 0 and "tutorial.checks" in result.output
    (repo / "plan.json").write_text(json.dumps(legacy_plan()))
    result = run_cli("plan", "request-approval", "--project-dir", str(repo), state.run_id, *args)
    assert result.exit_code != 0 and "schema_version: debe ser 3" in result.output
    assert len(store.load(state.run_id).approvals) == 1


def test_approval_and_development_gate_freeze_expanded_card_flows(repo: Path) -> None:
    plan_data = good_plan()
    plan_data["test_cards"] = [{
        "id": "TC-LOGIN", "title": "Login", "ac_refs": ["AC-1"], "layer": "e2e",
        "automation": "full", "device": "emulator",
        "steps": [{"kind": "use", "flow": "login"}],
    }]
    plan_file, item_file = repo / "plan.json", repo / "wi.json"
    plan_file.write_text(json.dumps(plan_data))
    item_file.write_text(json.dumps(work_item()))
    flow_dir = repo / ".devkit/testcards/flows"
    flow_dir.mkdir(parents=True)
    flow_file = flow_dir / "login.json"
    flow = {"id": "login", "title": "Login", "params": [], "steps": [
        {"kind": "action", "do": "launch"},
        {"kind": "assert", "check": "logcat_contains", "expect": "login_ok"},
    ]}
    flow_file.write_text(json.dumps(flow))
    args = ["--project-dir", str(repo), "--plan", str(plan_file), "--work-item", str(item_file)]
    rendered = run_cli("plan", "render", *args, "--output", str(repo / "docs/plan.md"), "--json")
    assert rendered.exit_code == 0, rendered.output
    expected = json.loads(rendered.output)["plan_hash"]
    validated = run_cli("plan", "validate", *args, "--evidence")
    assert validated.exit_code == 0 and json.loads(validated.output)["inputs_hash"] == expected
    params = run_cli("plan", "approval-params", "--project-dir", str(repo), "--plan", str(plan_file))
    assert params.exit_code == 0 and json.loads(params.output)["plan_approval"] == expected
    assert expected != plan_hash(plan_data)

    store = FileStateStore(repo / ".devkit/runs")
    service = RunService(store)
    state = service.start("12", "feature/us-12-login", ProjectSettings())
    stored = store.load(state.run_id)
    stored.current_state = "INIT.PLAN"
    store.save(stored, stored.version)
    requested = run_cli("plan", "request-approval", *args, state.run_id)
    assert requested.exit_code == 0, requested.output
    approval = service.list_approvals(state.run_id)[0]
    assert approval["params_hash"] == expected
    service.decide_approval(state.run_id, approval["id"], True, {"user": "tester", "interactive": True})
    initialized = run_cli("unit", "init", state.run_id, "--project-dir", str(repo), "--plan", str(plan_file))
    assert initialized.exit_code == 0, initialized.output
    current_args = ["gate", "plan-current", state.run_id, "--project-dir", str(repo),
                    "--plan", str(plan_file), "--evidence"]
    current = run_cli(*current_args)
    assert current.exit_code == 0, current.output

    flow["steps"][1]["expect"] = "other_result"
    flow_file.write_text(json.dumps(flow))
    assert run_cli(*current_args).exit_code != 0


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_init_review_documents_survive_approval_and_remain_accessible_at_ready(repo: Path, mode: str) -> None:
    plan_file, item_file = repo / "plan.json", repo / "wi.json"
    plan_file.write_text(json.dumps(good_plan()), encoding="utf-8")
    item_file.write_text(json.dumps(work_item()), encoding="utf-8")
    output = repo / "docs" / "revisión con espacios" / "implementation-plan.md"
    args = [
        "--project-dir", str(repo), "--plan", str(plan_file), "--work-item", str(item_file),
    ]
    render_args = ["plan", "render", *args, "--output", str(output), "--json"]
    rendered = run_cli(*render_args)
    assert rendered.exit_code == 0, rendered.output
    data = json.loads(rendered.output)
    validation = run_cli("plan", "validate", *args, "--evidence")
    assert validation.exit_code == 0, validation.output

    store = FileStateStore(repo / ".devkit" / "runs")
    service = RunService(store)
    run_id = service.start("12", "feature/us-12-login", ProjectSettings()).run_id
    walk_to(service, run_id, "INIT.PLAN")
    requested = run_cli("plan", "request-approval", *args, run_id)
    assert requested.exit_code == 0, requested.output
    approval = service.list_approvals(run_id)[-1]
    assert approval["params_hash"] == data["plan_hash"] and approval["status"] == "pending"
    granted = run_cli("run", "--project-dir", str(repo), "grant", run_id, approval["id"],
                      "--user-message", "Apruebo los tres documentos")
    assert granted.exit_code == 0, granted.output

    paths = [
        str(plan_file.resolve()), str(item_file.resolve()),
        data["documents"]["manual_guide"], data["documents"]["implementation_plan"], data["documents"]["test_plan"],
    ]
    payload = step_result(
        run_id, "INIT.PLAN", gates=[], evidence=[json.loads(validation.output)],
        artifacts=paths, approval_params={"plan_approval": data["plan_hash"]},
    )
    service.checkpoint(run_id, payload)

    status_result = run_cli("run", "--project-dir", str(repo), "status", run_id, "--json")
    assert status_result.exit_code == 0, status_result.output
    status = json.loads(status_result.output)
    assert status["current_state"] == "INIT.READY" and status["execution_mode"] is None
    saved = [entry["uri"] for entry in status["artifacts"] if (
        entry["state"] == "INIT.PLAN" and entry["checkpoint"] == status["last_safe_checkpoint"]
    )]
    assert saved == paths and all(Path(path).is_file() for path in saved)
    checked = run_cli(*render_args, "--check")
    assert checked.exit_code == 0 and json.loads(checked.output) == data
    approvals_result = run_cli("run", "--project-dir", str(repo), "approvals", run_id, "--json")
    approvals = json.loads(approvals_result.output)
    assert any(a["action"] == "plan_approval" and a["status"] == "consumed"
               and a["params_hash"] == data["plan_hash"] for a in approvals)

    selected = run_cli("dev", "mode", "set", run_id, mode, "--project-dir", str(repo))
    assert selected.exit_code == 0, selected.output
    area = run_cli("run", "--project-dir", str(repo), "request-area-approval", run_id, "--json")
    assert area.exit_code == 0, area.output
    area_data = json.loads(area.output)
    assert service.get(run_id).current_state == "INIT.READY"
    accepted = run_cli("run", "--project-dir", str(repo), "grant", run_id, area_data["id"],
                       "--user-message", f"Autorizo DEV en modo {mode}")
    assert accepted.exit_code == 0, accepted.output
    advanced = service.checkpoint(run_id, step_result(
        run_id, "INIT.READY", approval_params=area_data["approval_params"],
    ))
    assert advanced.current_state == "DEV.PREPARE" and advanced.execution_mode == mode


@pytest.mark.parametrize("with_steps", [True, False])
def test_approved_legacy_plan_can_continue_dev_with_work_item(repo: Path, with_steps: bool) -> None:
    from devtools.runtime.git import GitPort
    from devtools.runtime.units import UnitStore, units_from_plan

    plan = legacy_plan()
    if not with_steps:
        del plan["implementation_steps"]
    plan_path = repo / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    item_path = repo / "work-item.json"
    item_path.write_text(json.dumps({
        **work_item(), "description": "Login", "updated_at": "2026-01-01",
        "url": "", "state": "opened", "labels": [],
    }), encoding="utf-8")
    service = RunService(FileStateStore(repo / ".devkit" / "runs"), git=GitPort(repo))
    state = service.start("12", "feature/us-12-login", ProjectSettings())
    UnitStore(repo / ".devkit" / "runs" / state.run_id).save(units_from_plan(plan))
    args = [
        "gate", "plan-current", state.run_id, "--project-dir", str(repo),
        "--plan", str(plan_path), "--work-item", str(item_path), "--evidence",
    ]
    not_approved = run_cli(*args)
    assert not_approved.exit_code == 1 and "aprobado" in json.loads(not_approved.output)["summary"]
    pending = service.request_approval(state.run_id, "plan_approval", plan_hash(plan), "test")
    service.decide_approval(state.run_id, pending["id"], True, {"user": "tester", "interactive": True})
    approved = run_cli(*args)
    assert approved.exit_code == 0, approved.output
    assert json.loads(approved.output)["status"] == "passed"


def test_new_tutorial_changes_invalidate_approved_plan(repo: Path) -> None:
    from devtools.runtime.git import GitPort
    from devtools.runtime.units import UnitStore, units_from_plan

    plan = good_plan()
    plan_path = repo / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    item_path = repo / "work-item.json"
    item_path.write_text(json.dumps({
        **work_item(), "description": "Login", "updated_at": "2026-01-01",
        "url": "", "state": "opened", "labels": [],
    }), encoding="utf-8")
    service = RunService(FileStateStore(repo / ".devkit" / "runs"), git=GitPort(repo))
    state = service.start("12", "feature/us-12-login", ProjectSettings())
    UnitStore(repo / ".devkit" / "runs" / state.run_id).save(units_from_plan(plan))
    pending = service.request_approval(state.run_id, "plan_approval", plan_hash(plan), "test")
    service.decide_approval(state.run_id, pending["id"], True, {"user": "tester", "interactive": True})
    args = [
        "gate", "plan-current", state.run_id, "--project-dir", str(repo),
        "--plan", str(plan_path), "--work-item", str(item_path), "--evidence",
    ]
    assert run_cli(*args).exit_code == 0
    plan["implementation_steps"][0]["tutorial"]["actions"][1]["why"] = "Motivo cambiado."
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    rejected = run_cli(*args)
    assert rejected.exit_code == 1 and "hash distinto" in json.loads(rejected.output)["summary"]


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
