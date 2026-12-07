from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner
from devtools.cli import main
from devtools.runtime import (
    cardexec,
    machine,
    multirepo,
    multirepo_gates,
    multirepo_integration,
    qa,
    scm_git,
)
from devtools.runtime.errors import PolicyViolation, TransitionError, ValidationError
from devtools.runtime.github_api import GitHubConfig, GitHubScm
from devtools.runtime.models import RunState
from devtools.runtime.ports import ChangeRequest, Pipeline
from devtools.runtime.repositories import RepositoryCoordinator
from devtools.runtime.service import RunService
from devtools.runtime.staticcheck import REQUIRED_REVIEW_CHECKS
from devtools.runtime.store import FileStateStore
from devtools.runtime.units import units_from_plan


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=Tester", "-c", "user.email=test@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        cwd=root, check=True, capture_output=True, text=True,
    ).stdout.strip()


def invoke(root: Path, *args: str):
    return CliRunner().invoke(main, [*args, "--project-dir", str(root)])


def run(root: Path, *args: str):
    return CliRunner().invoke(main, ["run", "--project-dir", str(root), *args])


def write_config(root: Path, data: dict) -> None:
    path = root / ".devkit" / "project.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def set_step(store: FileStateStore, run_id: str, step: str) -> None:
    with store.lock(run_id):
        state = store.load(run_id)
        expected = state.version
        state.current_state = step
        store.save(state, expected)


def checkpoint(service: RunService, run_id: str, evidence: list[dict], **extra) -> None:
    state = service.get(run_id)
    service.checkpoint(run_id, {
        "run_id": run_id, "state": state.current_state, "status": "passed",
        "summary": "validated", "evidence": evidence, **extra,
    })


def approve(service: RunService, run_id: str, action: str, digest: str) -> str:
    request = service.request_approval(run_id, action, digest, "test approval")
    service.decide_approval(run_id, request["id"], True, {"user": "tester", "interactive": True})
    return request["id"]


@pytest.fixture
def setup(tmp_path: Path, request):
    root = tmp_path / "coordinador ñ"
    root.mkdir()
    names = {"api": "archivo acción.py", "app": "móvil con espacio.py"}
    repos = {}
    remotes = {}
    for repo_id, filename in names.items():
        repo = tmp_path / f"repo {repo_id} ñ"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "develop")
        (repo / ".gitignore").write_text(".devkit/\n", encoding="utf-8")
        (repo / "base.txt").write_text(f"base {repo_id}\n", encoding="utf-8")
        (repo / "pyproject.toml").write_text(f"[project]\nname = '{repo_id}'\n", encoding="utf-8")
        (repo / "README.md").write_text(f"project {repo_id}\n", encoding="utf-8")
        (repo / "ARCHITECTURE.md").write_text(f"architecture {repo_id}\n", encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "base")
        remote = tmp_path / f"remote-{repo_id}.git"
        git(tmp_path, "init", "-q", "--bare", str(remote))
        git(repo, "remote", "add", "origin", str(remote))
        command = {"id": "check", "argv": [sys.executable, "-c", "print('passed')"]}
        junit = (
            "from pathlib import Path; "
            f"assert Path({filename!r}).is_file(); "
            "p=Path('.devkit/gates/junit.xml'); p.parent.mkdir(parents=True, exist_ok=True); "
            "p.write_text('<testsuite tests=\"1\" failures=\"0\" errors=\"0\"/>')"
        )
        config = {
            "baseline": {"commands": [command]},
            "gates": {
                "build": {"commands": [command]},
                "static_analysis": {"commands": [command]},
                "unit_tests": {
                    "commands": [{"id": "tests", "argv": [sys.executable, "-c", junit]}],
                    "junit": [".devkit/gates/junit.xml"],
                },
            },
        }
        if getattr(request, "param", False) and repo_id == "app":
            config["testing"] = {"unit_tests": {"policy": "not_applicable", "reason": "No unit-testable code"}}
        write_config(repo, config)
        repos[repo_id] = repo
        remotes[repo_id] = remote
    qa_commands = [
        {"id": f"case-{repo_id}", "case_id": f"TC-AC-{index}", "repo_id": repo_id,
         "argv": [sys.executable, "-c", f"from pathlib import Path; assert Path({name!r}).is_file(); print('ok')"]}
        for index, (repo_id, name) in enumerate(names.items(), 1)
    ]
    write_config(root, {
        "repository": {"repos": {repo_id: f"../{repo.name}" for repo_id, repo in repos.items()}},
        "qa": {"approved_frameworks": {"integration": "pytest"}, "commands": qa_commands},
        "knowledge": {"min_confidence": 0.9},
    })
    started = run(root, "start", "--us", "US-MULTI", "--multi-repo", "--json")
    assert started.exit_code == 0, started.output
    run_id = json.loads(started.output)["run_id"]
    store = FileStateStore(root / ".devkit" / "runs")
    service = RunService(store)
    coordinator = RepositoryCoordinator(root)
    for repo_id in names:
        requested = coordinator.request_branch(run_id, repo_id, "feature/shared")
        service.decide_approval(run_id, requested["id"], True, {"user": "tester", "interactive": True})
        coordinator.create_branch(run_id, repo_id, "feature/shared", requested["id"])
    yield root, names, repos, remotes, store, service, run_id


def gate_both(store: FileStateStore, run_id: str, names: dict, gate: str, reports: dict | None = None):
    for repo_id in names:
        record = multirepo_gates.execute(store, run_id, repo_id, gate, findings_report=(reports or {}).get(repo_id))
        assert record["status"] in ("passed", "not_applicable"), record
    return multirepo_gates.aggregate(store, store.load(run_id), gate)


def test_init_aggregates_each_external_repository_and_respects_access_rules(setup, monkeypatch):
    root, names, repos, _, store, service, run_id = setup
    policy = root / ".devkit" / "policies" / "access.rules"
    policy.parent.mkdir(parents=True)
    policy.write_text("hidden README.md\n", encoding="utf-8")
    local_policy = repos["api"] / ".devkit" / "policies" / "access.rules"
    local_policy.parent.mkdir(parents=True)
    local_policy.write_text("hidden pyproject.toml\n", encoding="utf-8")
    app = Path(service.get(run_id).repositories["app"]["checkout"]) / "mobile"
    app.mkdir()
    (app / "build.gradle.kts").write_text("plugins { id(\"com.android.application\") }\n", encoding="utf-8")
    (app / "Main.kt").write_text("class Main\n", encoding="utf-8")
    assert invoke(root, "stack", "detect", "--evidence").exit_code != 0
    hidden_stack = invoke(root, "multirepo", "gate", run_id, "project_inventory", "--repo", "api")
    assert hidden_stack.exit_code != 0 and "pyproject.toml" in hidden_stack.output
    local_policy.write_text("hidden ARCHITECTURE.md\n", encoding="utf-8")
    attestation = invoke(root, "qa", "attest", run_id, "--case", "TC1")
    assert attestation.exit_code != 0 and "atestación QA manual multirrepositorio no está soportada" in attestation.output
    with monkeypatch.context() as patch:
        def broken_hash(*_args):
            raise PolicyViolation("no se puede verificar el checkout")

        patch.setattr(multirepo, "combined_tree_hash", broken_hash)
        failed_qa = invoke(root, "qa", "run-configured", run_id, "--build-sha", "sha256:" + "a" * 64,
                           "--environment-id", "test", "--target-version", "1")
        assert failed_qa.exit_code != 0 and "Error:" in failed_qa.output
        assert "no se puede verificar el checkout" in failed_qa.output

    first = multirepo_gates.execute(store, run_id, "api", "project_inventory")
    fake = {
        "gate_id": "project_inventory", "status": "passed", "tool": "test",
        "inputs_hash": "sha256:" + first["artifact_sha256"], "started_at": first["started_at"],
        "finished_at": first["finished_at"], "summary": "one repository",
    }
    with pytest.raises(TransitionError, match="app"):
        checkpoint(service, run_id, [fake])
    multirepo_gates.execute(store, run_id, "app", "project_inventory")
    checkpoint(service, run_id, [multirepo_gates.aggregate(store, service.get(run_id), "project_inventory")])
    assert service.get(run_id).current_state == "INIT.STACK_DETECT"

    unresolved = invoke(root, "multirepo", "gate", run_id, "stack_detection", "--repo", "app")
    assert unresolved.exit_code != 0
    for repo_id, extra in (("api", ()), ("app", ("--resolve", "mobile=android-compose"))):
        result = invoke(root, "multirepo", "gate", run_id, "stack_detection", "--repo", repo_id, *extra)
        assert result.exit_code == 0, result.output
        artifact = root / json.loads(result.output)["artifact"]
        profiles = json.loads(artifact.read_text(encoding="utf-8"))["detection"]["profiles"]
        assert profiles == (["python"] if repo_id == "api" else ["android-compose", "python"])
    checkpoint(service, run_id, [multirepo_gates.aggregate(store, service.get(run_id), "stack_detection")])
    config = invoke(root, "config", "validate", "--evidence")
    assert config.exit_code == 0, config.output
    checkpoint(service, run_id, [json.loads(config.output)])

    checked_profiles = []

    def available(_checkout, profiles, *, roots):
        checked_profiles.append((profiles, roots))
        return {"status": "ready", "profiles": profiles}

    monkeypatch.setattr(multirepo_gates, "resolve_capabilities", available)
    checkpoint(service, run_id, [gate_both(store, run_id, names, "capability_manifest")])
    assert [profiles for profiles, _ in checked_profiles] == [["python"], ["android-compose", "python"]]
    assert all(root / ".github" / "skills" in roots.skills for _, roots in checked_profiles)

    set_step(store, run_id, "INIT.CONTEXT")
    for repo_id in names:
        record = multirepo_gates.execute(store, run_id, repo_id, "project_context")
        report = json.loads((root / record["artifact"]).read_text(encoding="utf-8"))
        context = report["context"]
        assert any(item["path"] == "README.md" for item in context["excluded"])
        assert all(item["path"] != "README.md" for item in context["sources"])
        if repo_id == "api":
            assert any(item["path"] == "ARCHITECTURE.md" for item in context["excluded"])
            assert all(item["path"] != "ARCHITECTURE.md" for item in context["sources"])
    context_evidence = multirepo_gates.aggregate(store, service.get(run_id), "project_context")
    now = service._now()
    documentation = {
        "gate_id": "documentation_context", "status": "passed", "tool": "test", "inputs_hash": "sha256:" + "a" * 64,
        "started_at": now, "finished_at": now, "summary": "documentation checked",
    }
    checkpoint(service, run_id, [context_evidence, documentation])
    assert service.get(run_id).current_state == "INIT.PLAN"


def test_multirepo_ci_repair_cannot_advance_with_unscoped_evidence(setup):
    _, _, _, _, store, service, run_id = setup
    set_step(store, run_id, "INT.CI_REPAIR")
    now = service._now()
    evidence = {
        "gate_id": "repair_verified", "status": "passed", "tool": "test", "inputs_hash": "sha256:" + "a" * 64,
        "started_at": now, "finished_at": now, "summary": "unscoped repair",
    }
    with pytest.raises(TransitionError, match="INT.CI_REPAIR multirrepositorio no está soportado"):
        checkpoint(service, run_id, [evidence])
    assert service.get(run_id).current_state == "INT.CI_REPAIR"


def test_learn_rework_preserves_changes_and_reopens_validation(setup):
    root, names, _, _, store, service, run_id = setup
    with store.lock(run_id):
        state = store.load(run_id)
        expected = state.version
        state.current_state = "LEARN.READY"
        state.completed_steps.append({"id": "QA.EXECUTE"})
        state.gates["build"] = {"status": "passed", "state": "DEV.GATES"}
        state.gates["plan_current"] = {"status": "passed", "state": "DEV.PREPARE"}
        state.gates["knowledge_candidates"] = {"status": "passed", "state": "LEARN.HARVEST"}
        store.save(state, expected)
    checkout = Path(state.repositories["api"]["checkout"])
    changed = checkout / names["api"]
    changed.write_text("pending changes\n", encoding="utf-8")
    evidence = store._dir(run_id) / "qa" / "evidence" / "caso con espacio ñ" / "command.log"
    evidence.parent.mkdir(parents=True)
    evidence.write_text("original QA evidence\n", encoding="utf-8")
    transition = machine.area_transition_hash(run_id, "LEARN.READY", "INT.COMMIT")
    approval_id = approve(service, run_id, "area_transition", transition)

    outcome = run(root, "rework", run_id, "--reason", "revalidar documentación")
    assert outcome.exit_code == 0, outcome.output
    state = service.get(run_id)
    assert state.current_state == "DEV.IMPLEMENT"
    assert changed.read_text(encoding="utf-8") == "pending changes\n"
    assert {"build", "knowledge_candidates"}.issubset(state.stale_gates)
    assert "plan_current" not in state.stale_gates
    assert next(item for item in state.approvals if item["id"] == approval_id)["status"] == "expired"
    assert multirepo.qa_problems(store, state) == []
    snapshot = next(item for item in state.artifacts if item.get("kind") == "qa_snapshot")
    archived = store._dir(run_id) / snapshot["uri"] / "evidence" / "caso con espacio ñ" / "command.log"
    evidence.write_text("new QA evidence\n", encoding="utf-8")
    assert archived.read_text(encoding="utf-8") == "original QA evidence\n"
    archived.write_text("tampered\n", encoding="utf-8")
    assert any("evidencia QA histórica modificada" in problem for problem in multirepo.qa_problems(store, state))


def test_full_two_repository_flow_recovery_and_qa(setup, monkeypatch, tmp_path: Path):
    root, names, repos, _remotes, store, service, run_id = setup
    app_doc = "guía técnica.md"
    state = service.get(run_id)
    assert {key: value["base_sha"] for key, value in state.repositories.items()} == {
        key: git(repo, "rev-parse", "develop") for key, repo in repos.items()
    }

    set_step(store, run_id, "INIT.BASELINE")
    first = multirepo_gates.execute(store, run_id, "api", "baseline_report")
    with pytest.raises(ValidationError, match="app"):
        multirepo_gates.aggregate(store, service.get(run_id), "baseline_report")
    second = multirepo_gates.execute(store, run_id, "app", "baseline_report")
    artifact = root / first["artifact"]
    original_artifact = artifact.read_bytes()
    artifact.write_bytes(original_artifact + b" ")
    with pytest.raises(ValidationError, match="modificado"):
        multirepo_gates.aggregate(store, service.get(run_id), "baseline_report")
    artifact.write_bytes(original_artifact)
    checkpoint(service, run_id, [multirepo_gates.aggregate(store, service.get(run_id), "baseline_report")])
    assert first["artifact"] != second["artifact"]

    plan = {
        "changes": [
            {"id": "C1", "repo_id": "api", "title": "API", "files": [names["api"], "test caja.py"],
             "acceptance_criteria": ["AC-1"], "tests": ["T1"]},
            {"id": "C2", "repo_id": "app", "title": "App", "files": [names["app"], app_doc],
             "acceptance_criteria": ["AC-2"], "tests": ["T2"]},
        ],
        "implementation_steps": [
            {"id": "P1", "change_id": "C1", "title": "API", "file": names["api"],
             "files": [names["api"], "test caja.py"], "test_refs": ["T1"]},
            {"id": "P2", "change_id": "C2", "title": "App", "file": names["app"],
             "files": [names["app"], app_doc], "test_refs": ["T2"]},
        ],
        "test_cards": [
            {"id": f"TC-AC-{index}", "title": f"Contrato {repo_id}", "ac_refs": [f"AC-{index}"],
             "layer": "integration", "automation": "full", "device": "none",
             "steps": [
                 {"kind": "http_request", "method": "GET", "path": f"/{repo_id}"},
                 {"kind": "http_assert", "check": "status", "expect": 200},
                 {"kind": "http_assert", "check": "json_equals", "path": "repo", "expect": repo_id},
             ]}
            for index, repo_id in enumerate(names, 1)
        ],
    }
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    set_step(store, run_id, "INIT.PLAN")
    digest = multirepo.save_plan(store, run_id, plan)
    approve(service, run_id, "plan_approval", digest)
    now = service._now()
    checkpoint(service, run_id, [{
        "gate_id": "plan_traceability", "status": "passed", "tool": "test", "inputs_hash": digest,
        "started_at": now, "finished_at": now, "summary": "validated",
    }], approval_params={"plan_approval": digest})
    service.set_execution_mode(run_id, "auto")
    transition = machine.area_transition_hash(run_id, "INIT.READY", "DEV.PREPARE", "auto")
    approve(service, run_id, "area_transition", transition)
    checkpoint(service, run_id, [], next_state="DEV.PREPARE", approval_params={"area_transition": transition})

    initialized = invoke(root, "unit", "init", run_id, "--plan", str(plan_file))
    assert initialized.exit_code == 0, initialized.output
    listed = invoke(root, "unit", "list", run_id)
    assert listed.exit_code == 0, listed.output
    assert "repo=api" in listed.output and "test caja.py" in listed.output
    assert "repo=app" in listed.output and names["app"] in listed.output
    current = invoke(root, "gate", "plan-current", run_id, "--plan", str(plan_file), "--evidence")
    assert current.exit_code == 0, current.output
    checkpoint(service, run_id, [json.loads(current.output)])

    state = service.get(run_id)
    for repo_id, name in names.items():
        checkout = Path(state.repositories[repo_id]["checkout"])
        (checkout / name).write_text("def widget():\n    return 'ok'\n", encoding="utf-8")
    (Path(state.repositories["api"]["checkout"]) / "test caja.py").write_text(
        "def test_widget():\n    assert True\n", encoding="utf-8"
    )
    (Path(state.repositories["app"]["checkout"]) / app_doc).write_text(
        "# Guía\n\n[Base](base.txt)\n", encoding="utf-8"
    )
    for unit in ("P1", "P2"):
        done = invoke(root, "unit", "set", run_id, unit, "--status", "done")
        assert done.exit_code == 0, done.output
    path = Path(state.repositories["api"]["checkout"]) / "test caja.py"
    original = path.read_text(encoding="utf-8")
    path.write_text(original + "# changed\n", encoding="utf-8")
    assert any("modificados" in problem for problem in multirepo.unit_problems(store, service.get(run_id), require_done=True))
    path.write_text(original, encoding="utf-8")
    checkpoint(service, run_id, [
        gate_both(store, run_id, names, gate) for gate in ("scope", "no_quality_relaxation")
    ])

    evidence = []
    for gate in ("build", "static_analysis", "unit_tests", "secrets_scan"):
        evidence.append(gate_both(store, run_id, names, gate))
    for gate in ("clean_code", "architecture"):
        reports = {}
        for repo_id, name in names.items():
            path = tmp_path / f"{repo_id}-{gate}.json"
            files = [name, *(["test caja.py"] if repo_id == "api" else [app_doc])]
            report = {"schema_version": 1, "source": gate, "findings": [],
                      "review": {"reviewed_files": files, "checks": {
                          key: {"status": "checked", "evidence": f"{name}:1 `widget` revisado"}
                          for key in REQUIRED_REVIEW_CHECKS[gate]
                      }}}
            path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
            reports[repo_id] = path
        evidence.append(gate_both(store, run_id, names, gate, reports))
    checkpoint(service, run_id, evidence)
    transition = machine.area_transition_hash(run_id, "DEV.READY", "QA.PLAN")
    approve(service, run_id, "area_transition", transition)
    checkpoint(service, run_id, [], next_state="QA.PLAN", approval_params={"area_transition": transition})

    tree = invoke(root, "qa", "tree-hash", run_id)
    assert tree.exit_code == 0, tree.output
    tree_hash = tree.output.strip()
    acs = tmp_path / "acceptance.json"
    acs.write_text(json.dumps([{"id": "AC-1", "text": "API"}, {"id": "AC-2", "text": "App"}]))
    qa_plan = invoke(root, "qa", "plan", run_id, "--acceptance", str(acs), "--cards", str(plan_file),
                     "--build-sha", tree_hash, "--evidence")
    assert qa_plan.exit_code == 0, qa_plan.output
    checkpoint(service, run_id, [json.loads(qa_plan.output)])
    cases = invoke(root, "qa", "cases", run_id, "--acceptance", str(acs), "--evidence")
    assert cases.exit_code == 0, cases.output
    checkpoint(service, run_id, [json.loads(cases.output)])
    configuration = root / ".devkit" / "project.yaml"
    original_config = configuration.read_text(encoding="utf-8")
    invalid_config = yaml.safe_load(original_config)
    invalid_config["qa"]["commands"][1]["repo_id"] = "missing"
    configuration.write_text(yaml.safe_dump(invalid_config, allow_unicode=True), encoding="utf-8")
    invalid_qa = invoke(root, "qa", "run-configured", run_id, "--build-sha", tree_hash,
                        "--environment-id", "test", "--target-version", "1")
    assert invalid_qa.exit_code != 0 and "repositorio desconocido" in invalid_qa.output
    assert not (store._dir(run_id) / "qa" / "evidence" / "TC-AC-1" / "command.log").exists()
    safe_config = yaml.safe_load(original_config)
    safe_config["qa"]["http"] = {"allowed_hosts": ["localhost"]}
    configuration.write_text(yaml.safe_dump(safe_config, allow_unicode=True), encoding="utf-8")
    unbound = invoke(root, "qa", "run-configured", run_id, "--build-sha", tree_hash,
                     "--environment-id", "test", "--target-version", "1")
    assert unbound.exit_code != 0 and "oráculo aprobado" in unbound.output

    def fake_request(_self, step, _secrets, transcript):
        body = {"repo": step["path"].lstrip("/")}
        transcript.append({"status": 200, "response": body})
        return 200, body

    monkeypatch.setattr(cardexec.HttpCardExecutor, "_request", fake_request)
    executed = invoke(root, "qa", "run-http-cards", run_id, "--cards", str(plan_file),
                      "--base-url", "http://localhost", "--build-sha", tree_hash,
                      "--environment-id", "test", "--target-version", "1")
    assert executed.exit_code == 0, executed.output
    qdir = store._dir(run_id) / "qa"
    qa_result = invoke(root, "qa", "execute", run_id, "--report", str(qdir / "raw-report.json"), "--evidence")
    assert qa_result.exit_code == 0, qa_result.output
    checkpoint(service, run_id, [json.loads(qa_result.output)])
    assert {case["case_id"] for case in qa.read_json(qdir / "execution-report.json", "QA")["cases"]} == {
        "TC-AC-1", "TC-AC-2"}
    path = Path(service.get(run_id).repositories["app"]["checkout"]) / names["app"]
    original = path.read_text(encoding="utf-8")
    path.write_text(original + "# changed after QA\n", encoding="utf-8")
    assert any("cambiaron" in problem for problem in multirepo.qa_problems(store, service.get(run_id)))
    original_log = (qdir / "evidence" / "TC-AC-1" / "http-exchange.json").read_bytes()
    rework = run(root, "rework", run_id, "--reason", "revalidar el cambio posterior a QA")
    assert rework.exit_code == 0, rework.output
    state = service.get(run_id)
    assert state.current_state == "DEV.IMPLEMENT"
    snapshot = next(item for item in state.artifacts if item.get("kind") == "qa_snapshot")
    archived_log = store._dir(run_id) / snapshot["uri"] / "evidence" / "TC-AC-1" / "http-exchange.json"
    done = invoke(root, "unit", "set", run_id, "P2", "--status", "done")
    assert done.exit_code == 0, done.output
    checkpoint(service, run_id, [gate_both(store, run_id, names, gate)
                                 for gate in ("scope", "no_quality_relaxation")])
    evidence = [gate_both(store, run_id, names, gate)
                for gate in ("build", "static_analysis", "unit_tests", "secrets_scan")]
    for gate in ("clean_code", "architecture"):
        evidence.append(gate_both(store, run_id, names, gate, {
            repo_id: tmp_path / f"{repo_id}-{gate}.json" for repo_id in names
        }))
    checkpoint(service, run_id, evidence)
    transition = machine.area_transition_hash(run_id, "DEV.READY", "QA.PLAN")
    approve(service, run_id, "area_transition", transition)
    checkpoint(service, run_id, [], next_state="QA.PLAN", approval_params={"area_transition": transition})
    tree = invoke(root, "qa", "tree-hash", run_id)
    assert tree.exit_code == 0, tree.output
    tree_hash = tree.output.strip()
    qa_plan = invoke(root, "qa", "plan", run_id, "--acceptance", str(acs), "--cards", str(plan_file),
                     "--build-sha", tree_hash, "--evidence")
    assert qa_plan.exit_code == 0, qa_plan.output
    checkpoint(service, run_id, [json.loads(qa_plan.output)])
    cases = invoke(root, "qa", "cases", run_id, "--acceptance", str(acs), "--evidence")
    assert cases.exit_code == 0, cases.output
    checkpoint(service, run_id, [json.loads(cases.output)])
    executed = invoke(root, "qa", "run-http-cards", run_id, "--cards", str(plan_file),
                      "--base-url", "http://localhost", "--build-sha", tree_hash,
                      "--environment-id", "test", "--target-version", "1")
    assert executed.exit_code == 0, executed.output
    qa_result = invoke(root, "qa", "execute", run_id, "--report", str(qdir / "raw-report.json"), "--evidence")
    assert qa_result.exit_code == 0, qa_result.output
    checkpoint(service, run_id, [json.loads(qa_result.output)])
    assert archived_log.read_bytes() == original_log
    assert path.read_text(encoding="utf-8") == original + "# changed after QA\n"

    regression = invoke(root, "qa", "regression", "propose", run_id, "--evidence")
    assert regression.exit_code == 0, regression.output
    checkpoint(service, run_id, [json.loads(regression.output)])
    transition = machine.area_transition_hash(run_id, "QA.READY", "LEARN.HARVEST")
    approve(service, run_id, "area_transition", transition)
    checkpoint(service, run_id, [], next_state="LEARN.HARVEST", approval_params={"area_transition": transition})

    signals = invoke(root, "multirepo", "signals", run_id, "--repo", "api")
    assert signals.exit_code == 0, signals.output
    assert names["api"] in json.loads(signals.output)["changed_files"]
    candidate = {"id": "KN-API", "kind": "contract", "title": "API contract",
                 "summary": "Contract change in the API", "files": [names["api"]]}
    doc_candidate = {"id": "KN-APP", "kind": "decision", "title": "App guide",
                     "summary": "Documentation of the app", "files": [app_doc]}
    candidates = {}
    for repo_id, content in (("api", [candidate]), ("app", [doc_candidate])):
        file = tmp_path / f"{repo_id}-candidates.json"
        file.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        candidates[repo_id] = file
    wrong = multirepo_gates.execute(store, run_id, "app", "knowledge_candidates", input_file=candidates["api"])
    assert wrong["status"] == "failed"
    multirepo_gates.execute(store, run_id, "api", "knowledge_candidates", input_file=candidates["api"])
    with pytest.raises(ValidationError, match="app"):
        multirepo_gates.aggregate(store, service.get(run_id), "knowledge_candidates")
    service.pause(run_id, "interrupted during LEARN")
    service.resume(run_id, "resume LEARN")
    multirepo_gates.execute(store, run_id, "app", "knowledge_candidates", input_file=candidates["app"])
    checkpoint(service, run_id, [multirepo_gates.aggregate(store, service.get(run_id), "knowledge_candidates")])

    classifications = {
        "api": [{"candidate_id": "KN-API", "type": "platform-skill", "target": "devkit-multirepo-test-contract",
                 "confidence": 0.9, "reuse_evidence": ["Other clients use this contract"]}],
        "app": [{"candidate_id": "KN-APP", "type": "doc-update", "target": app_doc}],
    }
    low_confidence = tmp_path / "low-confidence.json"
    low_confidence.write_text(json.dumps([{**classifications["api"][0], "confidence": 0.8}]), encoding="utf-8")
    assert multirepo_gates.execute(
        store, run_id, "api", "knowledge_classification", input_file=low_confidence,
    )["status"] == "failed"
    for repo_id, content in classifications.items():
        file = tmp_path / f"{repo_id}-classification.json"
        file.write_text(json.dumps(content), encoding="utf-8")
        record = multirepo_gates.execute(store, run_id, repo_id, "knowledge_classification", input_file=file)
        assert record["status"] == "passed"
    checkpoint(service, run_id, [multirepo_gates.aggregate(store, service.get(run_id), "knowledge_classification")])
    checkpoint(service, run_id, [gate_both(store, run_id, names, "docs_synced")])
    proposal = (store._dir(run_id) / "repositories" / "api" / "knowledge" / "skill-proposals"
                / "devkit-multirepo-test-contract")
    (proposal / "references").mkdir(parents=True)
    skill = proposal / "SKILL.md"
    skill.write_text(
        "---\nname: devkit-multirepo-test-contract\ndescription: A reusable contract example for clients\n"
        "triggers: [contract]\nnon_triggers: [unrelated]\n---\n"
        + "\n".join(f"## {heading}\n\nExample\n" for heading in (
            "Purpose", "When to use", "When NOT to use", "Inputs", "Steps",
            "Expected outputs", "Validation", "Examples")),
        encoding="utf-8",
    )
    (proposal / "references" / "overview.md").write_text("```mermaid\ngraph TD\nA-->B\n```\n", encoding="utf-8")
    checkpoint(service, run_id, [gate_both(store, run_id, names, "skill_validated")])
    assert service.get(run_id).current_state == "LEARN.READY"
    transition = machine.area_transition_hash(run_id, "LEARN.READY", "INT.COMMIT")
    approve(service, run_id, "area_transition", transition)
    original_skill = skill.read_bytes()
    skill.write_bytes(original_skill + b"\nChanged after validation.\n")
    with pytest.raises(TransitionError, match="evidencia de conocimiento"):
        checkpoint(service, run_id, [], next_state="INT.COMMIT", approval_params={"area_transition": transition})
    skill.write_bytes(original_skill)
    checkpoint(service, run_id, [], next_state="INT.COMMIT", approval_params={"area_transition": transition})
    original_commit = scm_git.commit_group
    interrupted = False

    def interrupted_commit(*args, **kwargs):
        nonlocal interrupted
        result = original_commit(*args, **kwargs)
        if not interrupted:
            interrupted = True
            raise KeyboardInterrupt()
        return result

    monkeypatch.setattr(scm_git, "commit_group", interrupted_commit)
    with pytest.raises(KeyboardInterrupt):
        multirepo_integration.commit(store, run_id, "api")
    service.pause(run_id, "interrupted")
    resumed = service.resume(run_id, "resume")
    assert not resumed.stale_gates
    assert any(item["code"] == "commit_completion_pending" for item in resumed.recovery["last_reconciliation"])
    monkeypatch.setattr(scm_git, "commit_group", original_commit)
    api_commit = multirepo_integration.commit(store, run_id, "api")
    app_commit = multirepo_integration.commit(store, run_id, "app")
    assert api_commit["sha"] != app_commit["sha"]
    assert multirepo_integration.commit(store, run_id, "api")["sha"] == api_commit["sha"]
    checkpoint(service, run_id, [multirepo_integration.aggregate(store, service.get(run_id), "commit_recorded")])
    original_push = scm_git.push
    interrupted_push = False

    def interrupted_publication(*args, **kwargs):
        nonlocal interrupted_push
        result = original_push(*args, **kwargs)
        if not interrupted_push:
            interrupted_push = True
            raise KeyboardInterrupt()
        return result

    monkeypatch.setattr(scm_git, "push", interrupted_publication)
    with pytest.raises(KeyboardInterrupt):
        multirepo_integration.push(store, run_id, "api", "origin", None)
    monkeypatch.setattr(scm_git, "push", original_push)
    for repo_id in names:
        multirepo_integration.push(store, run_id, repo_id, "origin", None)
    checkpoint(service, run_id, [multirepo_integration.aggregate(store, service.get(run_id), "push_recorded")])

    scms = {}
    requests = {}
    for index, repo_id in enumerate(names, 1):
        git(repos[repo_id], "remote", "set-url", "origin", f"https://github.com/acme/{repo_id}.git")
        scm = GitHubScm(GitHubConfig(f"acme/{repo_id}", "TOKEN"), {}, None)
        sha = service.get(run_id).repositories[repo_id]["integration"]["push"]["sha"]
        request = ChangeRequest(str(index), f"https://github.com/acme/{repo_id}/pull/{index}",
                                "feature/shared", "develop", True, "open", sha)
        monkeypatch.setattr(scm, "remote_head", lambda branch, sha=sha: sha)
        scms[repo_id], requests[repo_id] = scm, request
        if repo_id == "api":
            wrong = GitHubScm(GitHubConfig("acme/unrelated", "TOKEN"), {}, None)
            with pytest.raises(PolicyViolation, match="no coincide"):
                multirepo_integration.change_request(
                    store, run_id, repo_id, wrong, "github", "default", "Title", "Description", None
                )
        attempts = []

        def create_request(*args, request=request, attempts=attempts, **kwargs):
            attempts.append(request.id)
            if len(attempts) == 1:
                raise KeyboardInterrupt()
            return request

        monkeypatch.setattr(scm, "create_change_request", create_request)
        with pytest.raises(KeyboardInterrupt):
            multirepo_integration.change_request(
                store, run_id, repo_id, scm, "github", "default", "Title", "Description", None
            )
        multirepo_integration.change_request(
            store, run_id, repo_id, scm, "github", "default", "Title", "Description", None
        )
        assert attempts == [request.id, request.id]
    checkpoint(service, run_id, [multirepo_integration.aggregate(store, service.get(run_id), "mr_recorded")])

    class FakeCi:
        def pipeline_for_sha(self, branch, sha):
            return Pipeline("1", sha, "success")

    ci = FakeCi()
    for repo_id in names:
        multirepo_integration.check_ci(store, run_id, repo_id, scms[repo_id], ci, "github", "default")
    checkpoint(service, run_id, [multirepo_integration.aggregate(store, service.get(run_id), "ci_green")])
    for repo_id in names:
        request = requests[repo_id]
        current = [request]
        monkeypatch.setattr(scms[repo_id], "get_change_request", lambda mr_id, current=current: current[0])

        def do_merge(mr_id, sha, current=current):
            old = current[0]
            current[0] = ChangeRequest(old.id, old.url, old.source_branch, old.target_branch, False, "merged", sha)
            return current[0]

        monkeypatch.setattr(scms[repo_id], "merge_change_request", do_merge)
        approval = multirepo_integration.request_merge(store, run_id, repo_id)
        service.decide_approval(run_id, approval["id"], True, {"user": "tester", "interactive": True})
        multirepo_integration.merge(store, run_id, repo_id, scms[repo_id], ci, "github", "default", approval["id"])
    checkpoint(service, run_id, [multirepo_integration.aggregate(store, service.get(run_id), "merge_verified")])
    assert service.get(run_id).current_state == "INT.READY"


def test_project_skill_must_match_validated_multirepo_draft(tmp_path: Path, monkeypatch):
    store = FileStateStore(tmp_path / ".devkit" / "runs")
    state = RunState("run-test", "US-1", "feature/test", "active", "LEARN.SKILL_DRAFT", "", "")
    name = "devkit-skill-example"
    proposal = store._dir(state.run_id) / "repositories" / "api" / "knowledge" / "skill-proposals" / name
    checkout = tmp_path / "checkout"
    installed = checkout / ".github" / "skills" / name
    content = (
        f"---\nname: {name}\ndescription: A reusable example for this project\n"
        "triggers: [example]\nnon_triggers: [unrelated]\n---\n"
        + "\n".join(f"## {heading}\n\nExample\n" for heading in (
            "Purpose", "When to use", "When NOT to use", "Inputs", "Steps",
            "Expected outputs", "Validation", "Examples"))
    )
    for directory in (proposal, installed):
        (directory / "references").mkdir(parents=True)
        (directory / "SKILL.md").write_text(content, encoding="utf-8")
        (directory / "references" / "overview.md").write_text("```mermaid\ngraph TD\nA-->B\n```\n", encoding="utf-8")
    monkeypatch.setattr(multirepo_gates, "changed_files", lambda *_: [f".github/skills/{name}/SKILL.md"])
    monkeypatch.setattr(multirepo_gates, "_previous_report", lambda *_: {
        "items": [{"type": "project-skill", "target": name}],
    })
    args = (store, state, "api", {"base_sha": "base"}, checkout, "skill_validated", None)
    assert multirepo_gates._learn_gate(*args)["status"] == "passed"
    (installed / "SKILL.md").write_text(content + "\nChanged\n", encoding="utf-8")
    report = multirepo_gates._learn_gate(*args)
    assert report["status"] == "failed"
    assert any("no coincide" in problem for problem in report["problems"])


def test_qa_snapshot_resumes_after_interruption_and_rejects_tampering(tmp_path: Path, monkeypatch):
    store = FileStateStore(tmp_path / ".devkit" / "runs")
    state = RunState("run-test", "US-1", "feature/test", "active", "LEARN.READY", "", "")
    qa_dir = store._dir(state.run_id) / "qa"
    qa_dir.mkdir(parents=True)
    (qa_dir / "evidencia ñ.txt").write_text("first", encoding="utf-8")
    (qa_dir / "otra evidencia.txt").write_text("second", encoding="utf-8")
    original_link = multirepo.os.link
    calls = 0

    def interrupted(source, target):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise KeyboardInterrupt()
        return original_link(source, target)

    monkeypatch.setattr(multirepo.os, "link", interrupted)
    with pytest.raises(KeyboardInterrupt):
        multirepo.snapshot_qa(store, state)
    monkeypatch.setattr(multirepo.os, "link", original_link)
    assert (qa_dir / "evidencia ñ.txt").read_text(encoding="utf-8") == "first"
    (store._dir(state.run_id) / "qa-history" / ".qa-copy-interrupted").write_text("partial", encoding="utf-8")
    snapshot_uri = multirepo.snapshot_qa(store, state)
    assert snapshot_uri is not None
    snapshot = store._dir(state.run_id) / snapshot_uri
    assert (snapshot / "otra evidencia.txt").read_text(encoding="utf-8") == "second"
    (snapshot / "evidencia ñ.txt").write_text("modified", encoding="utf-8")
    with pytest.raises(PolicyViolation, match="otro contenido"):
        multirepo.snapshot_qa(store, state)


def test_schema_one_rejects_silent_multirepository_migration(setup):
    _, _, _, _, _, service, run_id = setup
    data = service.get(run_id).to_dict()
    data["schema_version"] = 1
    with pytest.raises(ValidationError, match="migración"):
        RunState.from_dict(data)


def test_plan_revision_survives_interrupted_state_save(setup, monkeypatch):
    _, names, _, _, store, service, run_id = setup
    plan = {"changes": [
        {"id": f"C{index}", "repo_id": repo_id, "title": repo_id, "files": [name],
         "acceptance_criteria": [f"AC-{index}"], "tests": [f"T{index}"]}
        for index, (repo_id, name) in enumerate(names.items(), 1)
    ]}
    set_step(store, run_id, "INIT.PLAN")
    digest = multirepo.save_plan(store, run_id, plan)
    updated = json.loads(json.dumps(plan))
    updated["changes"][0]["title"] = "new revision"

    def interrupt(*args, **kwargs):
        raise OSError("interrupted state write")

    monkeypatch.setattr(store, "save", interrupt)
    with pytest.raises(OSError, match="interrupted"):
        multirepo.save_plan(store, run_id, updated)
    state = service.get(run_id)
    assert state.multirepo_plan_hash == digest
    assert multirepo.load_plan(store, state) == plan


@pytest.mark.parametrize("setup", [True], indirect=True)
def test_unit_tests_policy_and_results_are_aggregated_per_repo(setup):
    root, names, _, _, store, service, run_id = setup
    plan = {"changes": [
        {"id": f"C{index}", "repo_id": repo_id, "title": repo_id, "files": [name],
         "acceptance_criteria": [f"AC-{index}"], "tests": [f"T{index}"]}
        for index, (repo_id, name) in enumerate(names.items(), 1)
    ]}
    set_step(store, run_id, "INIT.PLAN")
    multirepo.save_plan(store, run_id, plan)
    state = service.get(run_id)
    for repo_id, name in names.items():
        (Path(state.repositories[repo_id]["checkout"]) / name).write_text("print('ok')\n", encoding="utf-8")
    api = multirepo_gates.execute(store, run_id, "api", "unit_tests")
    app = multirepo_gates.execute(store, run_id, "app", "unit_tests")
    assert api["status"] == "passed"
    assert app["status"] == "not_applicable"
    combined = multirepo_gates.aggregate(store, service.get(run_id), "unit_tests")
    assert combined["status"] == "passed"
    assert "api: passed" in combined["summary"] and "app: not_applicable" in combined["summary"]
    assert qa.dev_unit_evidence_problems(store._dir(run_id)) == []
    artifact = root / api["artifact"]
    artifact.write_text("changed", encoding="utf-8")
    assert qa.dev_unit_evidence_problems(store._dir(run_id))


def test_plan_requires_all_files_and_a_unit_for_each_repository():
    plan = {
        "changes": [
            {"id": "C1", "repo_id": "api", "title": "API", "files": ["archivo ñ.py", "test con espacio.py"],
             "acceptance_criteria": ["AC-1"], "tests": ["T1"]},
            {"id": "C2", "repo_id": "app", "title": "App", "files": ["app.py"],
             "acceptance_criteria": ["AC-2"], "tests": ["T2"]},
        ],
        "implementation_steps": [
            {"id": "P1", "change_id": "C1", "title": "API", "file": "archivo ñ.py", "test_refs": ["T1"]},
            {"id": "P2", "change_id": "C2", "title": "App", "file": "app.py", "test_refs": ["T2"]},
        ],
    }
    with pytest.raises(ValidationError, match="archivos de las unidades"):
        units_from_plan(plan, repositories={"api", "app"})
    plan["implementation_steps"][0]["files"] = ["archivo ñ.py", "test con espacio.py"]
    assert len(units_from_plan(plan, repositories={"api", "app"})) == 2
    with pytest.raises(ValidationError, match="ninguna unidad"):
        units_from_plan(plan, repositories={"api", "app", "missing"})
    plan["changes"][0]["files"] = ["../outside.py"]
    with pytest.raises(ValidationError, match="rutas literales"):
        units_from_plan(plan, repositories={"api", "app"})
