from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime.access import AccessRules
from devtools.runtime.devloop import CorrectionJournal
from devtools.runtime.devsmoke import load_smoke_steps, run_device_smoke, touches_ui
from devtools.runtime.errors import PolicyViolation, ValidationError
from devtools.runtime.findings import DecisionStore, evaluate_findings, finding_key, parse_legacy_markdown
from devtools.runtime.gaterun import changed_coverage, load_gate_spec, parse_coverage, parse_junit, run_gate
from devtools.runtime.models import Evidence
from devtools.runtime.scope import check_no_relaxation, check_scope
from devtools.runtime.units import UnitStore, units_from_plan, validate_units
from devtools.runtime.workspace import Workspace, diff_hash

PY = sys.executable


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=repo, check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "feature/work")
    (tmp_path / "a.py").write_text("a = 1\n")
    (tmp_path / "build.gradle.kts").write_text("val minCoverage = 80\n")
    (tmp_path / ".gitignore").write_text(".devkit/\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "init")
    (tmp_path / ".devkit" / "runs" / "run-one").mkdir(parents=True)
    return tmp_path


def assert_valid_evidence(text: str) -> None:
    problems: list[str] = []
    Evidence.parse(json.loads(text), "evidence", problems)
    assert problems == []


def cli(repo: Path, *args: str):
    return CliRunner().invoke(main, [*args, "--project-dir", str(repo)])


PLAN = {"changes": [{"id": "C1", "title": "t", "files": ["a.py"], "acceptance_criteria": ["AC-1"], "tests": ["T1"]},
                    {"id": "C2", "title": "u", "files": ["b.py"], "acceptance_criteria": ["AC-2"], "tests": ["T2"]}]}


# ---------------------------------------------------------------- workspace

def test_workspace_create_and_remove_idempotent(repo: Path) -> None:
    ws = Workspace(repo, "run-one")
    info = ws.create()
    assert ws.exists() and info
    (ws.path / "x.py").write_text("x\n")
    assert ws.status()
    ws.remove()
    ws.remove()
    assert not ws.exists()
    branches = subprocess.run(["git", "branch", "--list", "devkit/*"], cwd=repo, capture_output=True, text=True).stdout
    assert branches.strip() == ""


def test_workspace_rejects_bad_run_id(repo: Path) -> None:
    with pytest.raises(PolicyViolation):
        Workspace(repo, "../evil")


def test_diff_hash_changes_with_content_and_includes_untracked(repo: Path) -> None:
    h0 = diff_hash(repo, "HEAD", ["a.py", "n.py"])
    (repo / "n.py").write_text("1\n")
    h1 = diff_hash(repo, "HEAD", ["a.py", "n.py"])
    (repo / "n.py").write_text("2\n")
    assert len({h0, h1, diff_hash(repo, "HEAD", ["a.py", "n.py"])}) == 3


# ---------------------------------------------------------------- units

def test_units_validation_and_resume(tmp_path: Path) -> None:
    units = units_from_plan(PLAN)
    assert validate_units(units, ["AC-1", "AC-2"]) == []
    assert validate_units(units, ["AC-1", "AC-2", "AC-3"])
    store = UnitStore(tmp_path)
    store.save(units)
    assert store.pending() == ["C1", "C2"]
    with pytest.raises(ValidationError):
        store.update("C1", status="done")
    store.update("C1", status="done", diff_hash="sha256:" + "a" * 64)
    assert store.pending() == ["C2"]
    assert store.resume_point()


# ---------------------------------------------------------------- scope / relaxation

def test_scope_flags_out_of_scope_and_protected(repo: Path) -> None:
    (repo / "a.py").write_text("a = 2\n")
    (repo / "other.py").write_text("o\n")
    rules = AccessRules(repo, "")
    report = check_scope(repo, "HEAD", ["a.py"], rules)
    assert report["out_of_scope"] == ["other.py"] and not report["passed"]
    assert check_scope(repo, "HEAD", ["a.py", "other.py"], rules)["passed"]
    assert not check_scope(repo, "HEAD", ["*"], rules, ("a.py",))["passed"]


def test_relaxation_detects_suppression_threshold_and_config(repo: Path) -> None:
    (repo / "a.py").write_text("a = 1  # noqa\n")
    (repo / "build.gradle.kts").write_text("val minCoverage = 40\n")
    (repo / "detekt.yml").write_text("build:\n  maxIssues: 99\n")
    git(repo, "add", "detekt.yml")
    git(repo, "commit", "-q", "-m", "detekt")
    (repo / "detekt.yml").write_text("build:\n  maxIssues: 100\n")
    rules = {f["rule"] for f in check_no_relaxation(repo, "HEAD")["findings"]}
    assert {"suppression", "quality_config_changed"} <= rules
    assert any("umbral" in str(f) or f["rule"].startswith("threshold") for f in check_no_relaxation(repo, "HEAD")["findings"])


def test_relaxation_clean_change_passes(repo: Path) -> None:
    (repo / "a.py").write_text("a = 3\n")
    assert check_no_relaxation(repo, "HEAD")["passed"]


# ---------------------------------------------------------------- findings

LEGACY = """# Informe
| Severidad | Fichero | Descripción |
|---|---|---|
| HIGH | src/A.kt:10 | función demasiado larga |
| LOW | src/B.kt:5 | nombre poco descriptivo |
"""


def test_legacy_markdown_parse_and_evaluate(tmp_path: Path) -> None:
    data = parse_legacy_markdown(LEGACY, "clean_code")
    sev = {f["severity"] for f in data["findings"]}
    assert "HIGH" in sev and "LOW" in sev
    outcome = evaluate_findings(data, {})
    assert not outcome["passed"] and outcome["blocking"] and outcome["pending_decisions"]


def test_decisions_require_justification_and_unblock(tmp_path: Path) -> None:
    data = {"findings": [{"id": "F-1", "severity": "LOW", "status": "open"}]}
    store = DecisionStore(tmp_path)
    with pytest.raises(ValidationError):
        store.record("F-1", "ignore", "corto")
    store.record("F-1", "accept_debt", "deuda aceptada por el equipo")
    assert evaluate_findings(data, store.load())["passed"]


def test_high_medium_exception_requires_valid_expiring_approval(tmp_path: Path) -> None:
    finding = {"id": "F-HIGH", "severity": "HIGH", "status": "open"}
    data = {"findings": [finding]}
    store = DecisionStore(tmp_path)
    exception = {"justification": "SDK heredado requiere Context global", "approved_by": "reviewer",
                 "approval_id": "ap-0001", "approved_at": datetime.now(timezone.utc).isoformat(),
                 "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
    store.record_exception("F-HIGH", exception)

    active = evaluate_findings(data, {}, store.load_exceptions())
    assert active["passed"] and active["approved_exceptions"][0]["approved_by"] == "reviewer"

    expired = evaluate_findings(data, {}, store.load_exceptions(),
                                now=datetime.now(timezone.utc) + timedelta(hours=2))
    assert not expired["passed"]
    assert expired["blocking"] == ["F-HIGH"]
    assert expired["expired_exceptions"] == ["F-HIGH"]


def test_preexisting_high_finding_does_not_block_without_closing_it() -> None:
    data = {"findings": [{"id": "F-LEGACY", "severity": "HIGH", "status": "open",
                          "origin": "analyzer", "legacy_baseline": True}]}

    outcome = evaluate_findings(data, {})

    assert outcome["passed"]
    assert outcome["legacy_baseline"] == ["F-LEGACY"]


def test_manual_finding_cannot_claim_legacy_baseline() -> None:
    data = {"findings": [{"id": "F-MANUAL", "severity": "HIGH", "status": "open",
                          "origin": "manual", "legacy_baseline": True}]}

    outcome = evaluate_findings(data, {})

    assert not outcome["passed"]
    assert outcome["blocking"] == ["F-MANUAL"]


def test_finding_key_is_line_independent() -> None:
    assert finding_key("clean_code", "A.kt", "rule", "msg") == finding_key("clean_code", "A.kt", "rule", "msg")


# ---------------------------------------------------------------- gate parsing and running

def test_parse_junit_and_coverage(tmp_path: Path) -> None:
    (tmp_path / "r.xml").write_text('<testsuites><testsuite tests="3" failures="1" errors="0" skipped="1"/></testsuites>')
    assert parse_junit(tmp_path, ("*.xml",)) == {"files": 1, "tests": 3, "failures": 1, "errors": 0, "skipped": 1}
    (tmp_path / "cov.xml").write_text(
        '<coverage><packages><package><classes><class filename="a.py"><lines>'
        '<line number="1" hits="1"/><line number="2" hits="0"/></lines></class></classes></package></packages></coverage>')
    cov = parse_coverage(tmp_path, "cov.xml")
    assert cov["total"] == 2 and cov["covered"] == 1
    changed = changed_coverage(cov["files"], {"a.py": {1, 2}})
    assert changed["percent"] == 50.0


def _write_project(repo: Path, text: str) -> None:
    (repo / ".devkit").mkdir(exist_ok=True)
    (repo / ".devkit" / "project.yaml").write_text(text)


def test_run_gate_passes_and_fails(repo: Path) -> None:
    _write_project(repo, f"gates:\n  build:\n    commands:\n      - id: ok\n        argv: ['{PY}', '-c', 'print(1)']\n"
                         f"  static_analysis:\n    commands:\n      - id: bad\n        argv: ['{PY}', '-c', 'raise SystemExit(2)']\n")
    ok = run_gate(repo, "HEAD", load_gate_spec(repo, "build", None))
    bad = run_gate(repo, "HEAD", load_gate_spec(repo, "static_analysis", None))
    assert ok["status"] == "passed" and bad["status"] == "failed"
    assert ok["inputs_hash"].startswith("sha256:")


def test_unit_tests_gate_requires_junit(repo: Path) -> None:
    _write_project(repo, f"gates:\n  unit_tests:\n    junit: ['out/*.xml']\n    commands:\n"
                         f"      - id: t\n        argv: ['{PY}', '-c', 'print(1)']\n")
    report = run_gate(repo, "HEAD", load_gate_spec(repo, "unit_tests", None))
    assert report["status"] == "failed" and "JUnit" in " ".join(report["reasons"])


def test_missing_gate_spec_is_none_for_ios(repo: Path) -> None:
    assert load_gate_spec(repo, "build", "ios-swiftui") is None
    assert load_gate_spec(repo, "build", "python") is not None


# ---------------------------------------------------------------- correction loop

def _entry(journal: CorrectionJournal, cause: str, result: str = "failed"):
    return journal.record(gate="unit_tests", root_cause=cause, hypothesis="h", change="c", evidence="e", result=result)


def test_correction_limit_and_same_cause(tmp_path: Path) -> None:
    journal = CorrectionJournal(tmp_path, 3)
    _entry(journal, "null en parser")
    _entry(journal, "otra causa")
    assert not journal.status()["escalate"]
    _entry(journal, "tercera causa")
    assert journal.status()["escalate"]
    with pytest.raises(PolicyViolation):
        _entry(journal, "cuarta")


def test_correction_same_root_cause_escalates(tmp_path: Path) -> None:
    journal = CorrectionJournal(tmp_path, 5)
    _entry(journal, "Null en parser")
    _entry(journal, "null en  parser")
    assert journal.status()["escalate"]


def test_correction_resolved_does_not_escalate(tmp_path: Path) -> None:
    journal = CorrectionJournal(tmp_path, 2)
    _entry(journal, "a")
    _entry(journal, "b", "passed")
    status = journal.status()
    assert status["resolved"] and not status["escalate"]


def test_correction_requires_all_fields(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        CorrectionJournal(tmp_path).record(gate="build", root_cause="", hypothesis="h", change="c", evidence="e",
                                           result="failed")


# ---------------------------------------------------------------- device smoke

def test_touches_ui(repo: Path) -> None:
    (repo / "A.kt").write_text("@Composable fun A() {}\n")
    assert touches_ui(repo, ["A.kt"])
    assert touches_ui(repo, ["app/src/main/res/layout/x.xml"])
    assert not touches_ui(repo, ["a.py"])


def test_device_smoke_paths(repo: Path) -> None:
    assert run_device_smoke(repo, [], {}, False)["status"] == "not_applicable"
    assert run_device_smoke(repo, [], {}, True)["status"] == "blocked"
    _write_project(repo, "mobile:\n  device_smoke:\n    steps:\n      - id: s\n        argv: ['no-such-android-cli-xyz']\n")
    steps, artifacts = load_smoke_steps(repo)
    assert run_device_smoke(repo, steps, artifacts, True)["status"] == "degraded"


def test_device_smoke_passes_with_capture(repo: Path) -> None:
    _write_project(repo, f"mobile:\n  device_smoke:\n    steps:\n      - id: s\n        artifact: shot.png\n"
                         f"        argv: ['{PY}', '-c', 'open(\"shot.png\",\"wb\").write(b\"x\")']\n")
    steps, artifacts = load_smoke_steps(repo)
    report = run_device_smoke(repo, steps, artifacts, True)
    assert report["status"] == "passed" and report["artifacts"][0]["sha256"]


def test_device_smoke_rejects_unsafe_artifact(repo: Path) -> None:
    _write_project(repo, "mobile:\n  device_smoke:\n    steps:\n      - id: s\n        artifact: ../x.png\n        argv: ['a']\n")
    with pytest.raises(ValidationError):
        load_smoke_steps(repo)


# ---------------------------------------------------------------- CLI

def test_cli_gate_run_emits_valid_evidence(repo: Path) -> None:
    _write_project(repo, f"gates:\n  build:\n    commands:\n      - id: ok\n        argv: ['{PY}', '-c', 'print(1)']\n")
    result = cli(repo, "gate", "run", "run-one", "build", "--evidence")
    assert result.exit_code == 0, result.output
    assert_valid_evidence(result.output)
    assert (repo / ".devkit/runs/run-one/artifacts/gates/build.json").is_file()


def test_cli_unit_gate_persists_hashed_junit_report(repo: Path) -> None:
    script = "from pathlib import Path; p=Path('out'); p.mkdir(exist_ok=True); " \
             "(p/'junit.xml').write_text('<testsuite tests=\"1\" failures=\"0\" errors=\"0\"/>')"
    _write_project(repo, f"gates:\n  unit_tests:\n    junit: ['out/*.xml']\n    commands:\n"
                         f"      - id: tests\n        argv: ['{PY}', '-c', {json.dumps(script)}]\n")
    result = cli(repo, "gate", "run", "run-one", "unit_tests", "--evidence")
    assert result.exit_code == 0, result.output
    gate = json.loads((repo / ".devkit/runs/run-one/artifacts/gates/unit_tests.json").read_text())
    artifact = gate["report_artifacts"][0]
    persisted = repo / artifact["path"]
    assert persisted.is_file()
    import hashlib
    assert hashlib.sha256(persisted.read_bytes()).hexdigest() == artifact["sha256"]


def test_cli_gate_run_without_spec_is_blocked(repo: Path) -> None:
    result = cli(repo, "gate", "run", "run-one", "build", "--profile", "ios-swiftui")
    assert result.exit_code != 0 and "BLOCKED" in result.output


def test_cli_relaxation_fails_and_never_prints_values(repo: Path) -> None:
    (repo / "a.py").write_text("a = 1  # noqa\n")
    result = cli(repo, "gate", "relaxation", "run-one", "--evidence")
    assert result.exit_code == 1
    assert_valid_evidence(result.output)
    assert json.loads(result.output)["status"] == "failed"


def test_cli_scope_gate(repo: Path) -> None:
    plan = repo / ".devkit" / "plan.json"
    plan.write_text(json.dumps(PLAN))
    (repo / "a.py").write_text("a = 2\n")
    assert cli(repo, "gate", "scope", "run-one", "--plan", str(plan), "--profile", "python").exit_code == 0
    (repo / "z.py").write_text("z\n")
    assert cli(repo, "gate", "scope", "run-one", "--plan", str(plan), "--profile", "python").exit_code == 1


def test_cli_smoke_degraded_exit_code_and_accept(repo: Path) -> None:
    _write_project(repo, "mobile:\n  device_smoke:\n    steps:\n      - id: s\n        argv: ['no-such-android-cli-xyz']\n")
    (repo / "A.kt").write_text("@Composable fun A() {}\n")
    assert cli(repo, "gate", "smoke", "run-one").exit_code == 3
    accepted = cli(repo, "gate", "smoke", "run-one", "--accept-degraded", "--evidence")
    assert accepted.exit_code == 0
    assert "DEGRADADO" in json.loads(accepted.output)["summary"]


def test_cli_unit_and_decision_and_correction(repo: Path) -> None:
    plan = repo / ".devkit" / "plan.json"
    plan.write_text(json.dumps(PLAN))
    assert cli(repo, "unit", "init", "run-one", "--plan", str(plan)).exit_code == 0
    assert cli(repo, "unit", "init", "run-one", "--plan", str(plan)).exit_code != 0
    (repo / "a.py").write_text("a = 5\n")
    assert cli(repo, "unit", "set", "run-one", "C1", "--status", "done").exit_code == 0
    assert "done" in cli(repo, "unit", "list", "run-one").output
    assert cli(repo, "decision", "record", "run-one", "F-1", "--decision", "ignore").exit_code != 0
    assert cli(repo, "decision", "record", "run-one", "F-1", "--decision", "ignore",
               "--justification", "falso positivo documentado").exit_code == 0
    args = ["correction", "record", "run-one", "--gate", "build", "--root-cause", "x", "--hypothesis", "h",
            "--change", "c", "--evidence", "e", "--result", "failed"]
    assert cli(repo, *args).exit_code == 0
    assert cli(repo, *args).exit_code == 2


def test_cli_findings_check(repo: Path) -> None:
    report = repo / ".devkit" / "report.md"
    report.write_text(LEGACY)
    result = cli(repo, "findings", "check", "run-one", str(report), "--source", "clean_code", "--evidence")
    assert result.exit_code == 1
    assert_valid_evidence(result.output)


def test_high_finding_exception_requires_run_approval_and_is_persisted(repo: Path) -> None:
    from devtools.runtime.git import GitPort
    from devtools.runtime.service import RunService
    from devtools.runtime.store import FileStateStore

    started = CliRunner().invoke(main, ["run", "--project-dir", str(repo), "start", "--us", "US-88", "--json"])
    assert started.exit_code == 0, started.output
    run_id = json.loads(started.output)["run_id"]
    finding = {"id": "F-ARCH-HIGH", "severity": "HIGH", "status": "open", "file": "app/usecase/X.kt",
               "rule": "CA-FWK-001", "message": "framework dependency"}
    history_path = repo / ".devkit" / "runs" / run_id / "artifacts" / "quality" / "architecture-iterations.json"
    history_path.parent.mkdir(parents=True)
    history_path.write_text(json.dumps({"schema_version": 1, "source": "architecture", "iterations": [
        {"findings": [finding]}]}))

    requested = cli(repo, "decision", "request-exception", run_id, "F-ARCH-HIGH", "--justification",
                    "SDK legacy contract cannot be migrated in this story")
    assert requested.exit_code == 0, requested.output
    approval_id = re.search(r"Aprobación (ap-\d+)", requested.output).group(1)
    service = RunService(FileStateStore(repo / ".devkit" / "runs"), git=GitPort(repo))
    service.decide_approval(run_id, approval_id, True, {"user": "quality-reviewer", "interactive": True})

    applied = cli(repo, "decision", "apply-exception", run_id, "F-ARCH-HIGH", approval_id)
    assert applied.exit_code == 0, applied.output
    stored = DecisionStore(repo / ".devkit" / "runs" / run_id).load_exceptions()["F-ARCH-HIGH"]
    assert stored["approved_by"] == "quality-reviewer"
    assert stored["approval_id"] == approval_id


def test_cli_workspace_roundtrip(repo: Path) -> None:
    assert cli(repo, "workspace", "create", "run-one").exit_code == 0
    assert (repo / ".devkit/runs/run-one/worktree").is_dir()
    assert cli(repo, "workspace", "remove", "run-one").exit_code == 0
    assert not (repo / ".devkit/runs/run-one/worktree").exists()


def test_cli_plan_current_requires_approved_plan_and_units(repo: Path) -> None:
    started = CliRunner().invoke(main, ["run", "--project-dir", str(repo), "start", "--us", "42", "--json"])
    assert started.exit_code == 0, started.output
    run_id = json.loads(started.output)["run_id"]
    plan = repo / ".devkit" / "plan.json"
    plan.write_text(json.dumps(PLAN))
    result = cli(repo, "gate", "plan-current", run_id, "--plan", str(plan), "--evidence")
    assert result.exit_code == 1
    evidence = json.loads(result.output)
    assert evidence["status"] == "failed" and "aprobado" in evidence["summary"]


def test_cli_plan_current_passes_when_approved_with_units(repo: Path) -> None:
    from devtools.runtime.git import GitPort
    from devtools.runtime.plan import plan_hash
    from devtools.runtime.service import RunService
    from devtools.runtime.store import FileStateStore

    started = CliRunner().invoke(main, ["run", "--project-dir", str(repo), "start", "--us", "43", "--json"])
    run_id = json.loads(started.output)["run_id"]
    service = RunService(FileStateStore(repo / ".devkit" / "runs"), git=GitPort(repo))
    pending = service.request_approval(run_id, "plan_approval", plan_hash(PLAN), "test")
    service.decide_approval(run_id, pending["id"], True, {"user": "tester", "interactive": True})
    plan = repo / ".devkit" / "plan.json"
    plan.write_text(json.dumps(PLAN))
    assert cli(repo, "unit", "init", run_id, "--plan", str(plan)).exit_code == 0
    result = cli(repo, "gate", "plan-current", run_id, "--plan", str(plan), "--evidence")
    assert result.exit_code == 0, result.output
    assert_valid_evidence(result.output)


# ---------------------------------------------------------------- lifecycle.mode

def test_lifecycle_mode_default_and_validation(repo: Path) -> None:
    assert cli(repo, "config", "mode").output.strip() == "runtime"
    (repo / ".devkit").mkdir(exist_ok=True)
    (repo / ".devkit" / "project.yaml").write_text("agent:\n  enabled: true\n")
    assert cli(repo, "config", "mode").output.strip() == "runtime"
    _write_project(repo, "lifecycle:\n  mode: runtime\n")
    assert cli(repo, "config", "mode").output.strip() == "runtime"
    _write_project(repo, "lifecycle:\n  mode: turbo\n")
    assert cli(repo, "config", "mode").exit_code != 0
    assert cli(repo, "config", "validate").exit_code == 1


def test_protected_write_needs_exact_human_approval(repo: Path) -> None:
    from devtools.runtime.access import protected_write_hash

    (repo / "docker-compose.yml").write_text("services: {}\n")
    (repo / "infra").mkdir()
    (repo / "infra" / "main.tf").write_text("x\n")
    rules = AccessRules(repo, "allow docker-compose.yml\nallow **")
    blocked = check_scope(repo, "HEAD", ["*", "**"], rules, run_id="r1")
    assert not blocked["passed"] and blocked["unlockable"] == ["docker-compose.yml", "infra/main.tf"]

    other = frozenset({protected_write_hash("r1", ["docker-compose.yml"]), protected_write_hash("r2", blocked["unlockable"])})
    assert not check_scope(repo, "HEAD", ["*", "**"], rules, run_id="r1", approved_hashes=other)["passed"]

    exact = frozenset({protected_write_hash("r1", blocked["unlockable"])})
    report = check_scope(repo, "HEAD", ["*", "**"], rules, run_id="r1", approved_hashes=exact)
    assert report["passed"] and report["unlocked_with_approval"]


def test_secrets_and_devkit_policy_are_never_unlockable(repo: Path) -> None:
    from devtools.runtime.access import protected_write_hash

    (repo / ".devkit" / "policies").mkdir(parents=True)
    (repo / ".devkit" / "policies" / "access.rules").write_text("allow **\n")
    (repo / ".env").write_text("K=1\n")
    report = check_scope(repo, "HEAD", ["**", "*"], AccessRules(repo, ""), run_id="r1")
    assert report["unlockable"] == [] and not report["passed"]
    everything = frozenset({protected_write_hash("r1", [".env", ".devkit/policies/access.rules"])})
    assert not check_scope(repo, "HEAD", ["**", "*"], AccessRules(repo, ""), run_id="r1", approved_hashes=everything)["passed"]


def _secrets(repo: Path, *args: str):
    return CliRunner().invoke(main, ["secrets", "--project-dir", str(repo), *args])


def _secret_setup(repo: Path):
    from devtools.runtime.git import GitPort
    from devtools.runtime.service import RunService
    from devtools.runtime.store import FileStateStore

    started = CliRunner().invoke(main, ["run", "--project-dir", str(repo), "start", "--us", "US-89", "--json"])
    run_id = json.loads(started.output)["run_id"]
    secret = "AKIA" + "ABCDEFGHIJKLMNOP"
    (repo / "legacy.txt").write_text(f"key={secret}\n")
    failed = _secrets(repo, "scan", "legacy.txt", "--run-id", run_id)
    assert failed.exit_code == 1 and secret not in failed.output
    finding_id = re.search(r"\[(SEC-[0-9a-f]+)\]", failed.output).group(1)
    service = RunService(FileStateStore(repo / ".devkit" / "runs"), git=GitPort(repo))
    return run_id, finding_id, service, secret


def _request(repo: Path, run_id: str, finding_id: str):
    requested = _secrets(repo, "request-exception", run_id, finding_id, "legacy.txt",
                         "--justification", "verified fixture, not a real credential")
    assert requested.exit_code == 0, requested.output
    return re.search(r"Aprobación (ap-\d+)", requested.output).group(1)


def test_secrets_exception_needs_human_grant_and_passes_scan(repo: Path) -> None:
    run_id, finding_id, service, secret = _secret_setup(repo)
    approval_id = _request(repo, run_id, finding_id)
    pending = _secrets(repo, "apply-exception", run_id, finding_id, approval_id, "legacy.txt")
    assert pending.exit_code != 0 and not (repo / ".devkit/runs" / run_id / "secrets-exceptions.json").exists()
    service.decide_approval(run_id, approval_id, True, {"user": "sec-reviewer", "interactive": True})
    applied = _secrets(repo, "apply-exception", run_id, finding_id, approval_id, "legacy.txt")
    assert applied.exit_code == 0, applied.output
    assert _secrets(repo, "scan", "legacy.txt").exit_code == 1  # sin --run-id no se aplica
    ok = _secrets(repo, "scan", "legacy.txt", "--run-id", run_id, "--evidence")
    evidence = json.loads(ok.output)
    assert ok.exit_code == 0 and evidence["status"] == "passed" and secret not in ok.output
    assert "1 con excepción aprobada" in evidence["summary"]
    assert finding_id in evidence["summary"]


def test_secrets_exception_does_not_survive_file_change_or_cover_new_findings(repo: Path) -> None:
    run_id, finding_id, service, _ = _secret_setup(repo)
    approval_id = _request(repo, run_id, finding_id)
    service.decide_approval(run_id, approval_id, True, {"user": "sec-reviewer", "interactive": True})
    assert _secrets(repo, "apply-exception", run_id, finding_id, approval_id, "legacy.txt").exit_code == 0
    (repo / "legacy.txt").write_text("# edited\nkey=" + "AKIA" + "ABCDEFGHIJKLMNOP\n")
    assert _secrets(repo, "scan", "legacy.txt", "--run-id", run_id).exit_code == 1
    (repo / "legacy.txt").write_text("key=" + "AKIA" + "ABCDEFGHIJKLMNOP\n")
    (repo / "other.txt").write_text("t=" + "glpat-" + "a1B2c3D4e5F6g7H8i9J0\n")
    assert _secrets(repo, "scan", "legacy.txt", "other.txt", "--run-id", run_id).exit_code == 1


def test_secrets_exception_expires_and_rejects_other_actions(repo: Path) -> None:
    run_id, finding_id, service, _ = _secret_setup(repo)
    approval_id = _request(repo, run_id, finding_id)
    service.decide_approval(run_id, approval_id, True, {"user": "sec-reviewer", "interactive": True})
    assert _secrets(repo, "apply-exception", run_id, finding_id, approval_id, "legacy.txt").exit_code == 0
    path = repo / ".devkit/runs" / run_id / "secrets-exceptions.json"
    data = json.loads(path.read_text())
    data[finding_id]["expires_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    path.write_text(json.dumps(data))
    assert _secrets(repo, "scan", "legacy.txt", "--run-id", run_id).exit_code == 1
    other = service.request_approval(run_id, "plan_approval", "sha256:" + "0" * 64, "x")
    service.decide_approval(run_id, other["id"], True, {"user": "u", "interactive": True})
    assert _secrets(repo, "apply-exception", run_id, finding_id, other["id"], "legacy.txt").exit_code != 0
    too_long = _secrets(repo, "request-exception", run_id, finding_id, "legacy.txt",
                        "--justification", "verified fixture, not real", "--ttl-hours", "169")
    assert too_long.exit_code != 0
