from __future__ import annotations

import base64
import hashlib
import hmac
import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from click.testing import CliRunner
from devtools.cli import main
from devtools.commands import qa_cmd
from devtools.runtime import journey as jr
from devtools.runtime import qa
from devtools.runtime.devicerunner import (
    AndroidRunner,
    IosRunner,
    cleanup_pending,
    runner_for,
)
from devtools.runtime.errors import PolicyViolation, ValidationError
from devtools.runtime.git import GitPort
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore
from devtools.runtime.workspace import diff_hash

from tests.helpers import approve

FW = ("--framework", "integration=rest-assured", "--framework", "e2e=espresso")
APPROVED = {"integration": "rest-assured", "e2e": "espresso"}
ACS = [{"id": "AC-1", "text": "El usuario ve el saldo en la pantalla"},
       {"id": "AC-2", "text": "El login falla sin red"},
       {"id": "AC-3", "text": "Calcula el total"}]
SHA = "a" * 40


def invoke(*args: str, **kwargs: Any):
    return CliRunner().invoke(main, list(args), **kwargs)


@pytest.fixture
def env(tmp_path: Path) -> dict[str, Any]:
    subprocess.run(["git", "init", "-q", "-b", "feature/us-1"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i"],
                   cwd=tmp_path, check=True)
    service = RunService(FileStateStore(tmp_path / ".devkit" / "runs"), git=GitPort(tmp_path))
    run_id = service.start("US-1", "feature/us-1", ProjectSettings()).run_id
    ac = tmp_path / "ac.json"
    ac.write_text(json.dumps(ACS))
    return {"root": tmp_path, "run": run_id, "ac": ac, "service": service}


def plan(env: dict[str, Any], *extra: str):
    run_dir = env["root"] / ".devkit/runs" / env["run"]
    artifact = run_dir / "artifacts/gates/unit_tests-reports/junit.xml"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text("<testsuite tests='1' failures='0' errors='0'/>")
    gate = run_dir / "artifacts/gates/unit_tests.json"
    gate.parent.mkdir(parents=True, exist_ok=True)
    gate.write_text(json.dumps({"status": "passed", "report_artifacts": [{
        "path": artifact.relative_to(env["root"]).as_posix(),
        "sha256": __import__("hashlib").sha256(artifact.read_bytes()).hexdigest()}]}))
    return invoke("qa", "plan", env["run"], "--acceptance", str(env["ac"]), "--build-sha", SHA,
                  "--project-dir", str(env["root"]), *FW, *extra)


# -- plan, capas y matriz ------------------------------------------------------------

def test_plan_covers_every_ac_and_selects_layers(env: dict[str, Any]) -> None:
    out = plan(env, "--evidence")
    assert out.exit_code == 0, out.output
    cases = {c["ac_refs"][0]: c for c in json.loads((env["root"] / ".devkit/runs" / env["run"]
                                                    / "qa/test-plan.json").read_text())["cases"]}
    assert cases["AC-1"]["layer"] == "e2e" and cases["AC-2"]["layer"] == "e2e"
    assert cases["AC-2"]["critical"] and cases["AC-3"]["layer"] == "integration"
    assert '"qa_plan"' in out.output


def test_plan_never_introduces_unapproved_framework(env: dict[str, Any]) -> None:
    with pytest.raises(PolicyViolation, match="integration/e2e"):
        qa.build_plan(ACS, [], {"unit": "junit"}, False, SHA)


def test_qa_matrix_preserves_required_card_evidence() -> None:
    card = {"id": "TC-MANUAL", "ac_refs": ["AC-1"], "title": "Cleanup", "layer": "e2e",
            "automation": "manual", "device": "ios", "evidence": ["screenshot", "trace"]}
    matrix = qa.build_plan(ACS, [], APPROVED, False, SHA, [card])
    assert matrix["cases"][0]["evidence"] == ["screenshot", "trace"]


def test_qa_plan_requires_passed_dev_unit_gate_with_intact_report(env: dict[str, Any]) -> None:
    missing = invoke("qa", "plan", env["run"], "--acceptance", str(env["ac"]), "--build-sha", SHA,
                     "--project-dir", str(env["root"]), *FW)
    assert missing.exit_code != 0 and "falta la evidencia DEV.GATES unit_tests" in missing.output
    plan(env)
    artifact = env["root"] / ".devkit/runs" / env["run"] / "artifacts/gates/unit_tests-reports/junit.xml"
    artifact.write_text("<testsuite tests='0'/>")
    stale = invoke("qa", "plan", env["run"], "--acceptance", str(env["ac"]), "--build-sha", SHA,
                   "--project-dir", str(env["root"]), *FW)
    assert stale.exit_code != 0 and "hash inválido del informe nativo DEV" in stale.output


def test_validate_matrix_problems() -> None:
    bad = {"cases": [{"id": "T1", "layer": "unit", "framework": "junit", "ac_refs": ["AC-1"],
                      "automation": "full"}]}
    problems = qa.validate_matrix(bad, ["AC-1", "AC-9"], APPROVED)
    assert any("uno de" in p for p in problems) and any("AC-9" in p for p in problems)
    many = {"cases": [{"id": f"T{i}", "layer": "e2e", "framework": "espresso", "ac_refs": ["A"],
                       "automation": "full"} for i in range(4)]}
    assert qa.validate_matrix(many, ["A"], APPROVED) == []


def test_cases_gate(env: dict[str, Any]) -> None:
    plan(env)
    ok = invoke("qa", "cases", env["run"], "--acceptance", str(env["ac"]), "--project-dir", str(env["root"]), *FW,
                "--evidence")
    assert ok.exit_code == 0 and '"qa_cases"' in ok.output
    extra = env["root"] / "ac2.json"
    extra.write_text(json.dumps([*ACS, {"id": "AC-9", "text": "x"}]))
    bad = invoke("qa", "cases", env["run"], "--acceptance", str(extra), "--project-dir", str(env["root"]), *FW)
    assert bad.exit_code == 1


# -- ejecución, triage y reanudación --------------------------------------------------

def report(cases: list[dict[str, Any]], qdir: Path) -> dict[str, Any]:
    for case in cases:
        case.setdefault("execution_mode", "automated")
        case.setdefault("runner", {"name": "devkit-qa-android-card-runner", "version": "0.1.0"})
        case.setdefault("started_at", "2026-01-01T00:00:00+00:00")
        case.setdefault("finished_at", "2026-01-01T00:00:01+00:00")
        case.setdefault("steps", [{"index": 0, "status": "passed"}])
        artifact = qdir / "evidence" / case["case_id"] / "execution.txt"
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text("runner output")
        case.setdefault("artifacts", [artifact.relative_to(qdir).as_posix()])
        case.setdefault("artifact_hashes", {
            case["artifacts"][0]: __import__("hashlib").sha256(artifact.read_bytes()).hexdigest()})
    return {"build_sha": SHA, "os": "Android 14", "device": "pixel-api34", "seed": "42",
            "environment_id": "local-android", "target_version": "app:1.2.3",
            "producer": "devkit-qa-android-card-runner", "runner_version": "0.1.0", "cases": cases}


def write_report(env: dict[str, Any], cases: list[dict[str, Any]]) -> Path:
    qdir = env["root"] / ".devkit/runs" / env["run"] / "qa"
    path = qdir / "raw-report.json"
    qdir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report(cases, qdir)))
    (qdir / "environment.json").write_text(json.dumps({
        "environment_id": "local-android", "target_version": "app:1.2.3", "build_sha": SHA}))
    return path


def execute(env: dict[str, Any], cases: list[dict[str, Any]], *extra: str):
    return invoke("qa", "execute", env["run"], "--report", str(write_report(env, cases)),
                  "--project-dir", str(env["root"]), *extra)


def passing(case_id: str) -> dict[str, Any]:
    return {"case_id": case_id, "status": "passed", "commands": ["adb shell input tap 1 1"],
            "steps": [{"index": 0, "status": "passed"}]}


def test_execute_requires_all_cases_and_metadata(env: dict[str, Any]) -> None:
    plan(env)
    assert execute(env, [passing("TC-AC-1")]).exit_code == 1  # faltan casos
    bad = env["root"] / "meta.json"
    bad.write_text(json.dumps({"cases": [passing("TC-AC-1")]}))
    assert invoke("qa", "execute", env["run"], "--report", str(bad), "--project-dir", str(env["root"])).exit_code == 1


def test_execute_rejects_missing_or_modified_evidence(env: dict[str, Any]) -> None:
    plan(env)
    path = write_report(env, [passing("TC-AC-1"), passing("TC-AC-2"), passing("TC-AC-3")])
    report_data = json.loads(path.read_text())
    artifact = env["root"] / ".devkit/runs" / env["run"] / "qa" / report_data["cases"][0]["artifacts"][0]
    artifact.write_text("tampered")
    result = invoke("qa", "execute", env["run"], "--report", str(path), "--project-dir", str(env["root"]))
    assert result.exit_code == 1 and "hash incorrecto" in result.output


def test_skipped_case_cannot_pass_qa(env: dict[str, Any]) -> None:
    plan(env)
    cases = [passing("TC-AC-1"), passing("TC-AC-2"),
             {"case_id": "TC-AC-3", "status": "skipped", "reason": "sin runner"}]
    result = execute(env, cases)
    assert result.exit_code == 1 and "no se ejecutó" in result.output


def test_manual_execution_requires_attestation_and_captured_evidence(env: dict[str, Any]) -> None:
    run_dir = env["root"] / ".devkit/runs" / env["run"] / "qa"
    run_dir.mkdir(parents=True, exist_ok=True)
    matrix = {"build_sha": SHA, "cases": [
        {"id": "TC-MANUAL", "ac_refs": ["AC-1"], "layer": "integration",
         "framework": "manual-checklist", "automation": "manual"}]}
    (run_dir / "traceability-matrix.json").write_text(json.dumps(matrix))
    config = {"qa": {"target": "https://stage.example", "commands": []}}
    import yaml
    (env["root"] / ".devkit/project.yaml").write_text(yaml.safe_dump(config))
    prepared = invoke("qa", "run-configured", env["run"], "--build-sha", SHA,
                      "--environment-id", "stage-bank", "--target-version", "app:1.2.3",
                      "--project-dir", str(env["root"]))
    assert prepared.exit_code == 1 and "TC-MANUAL" in prepared.output
    report_path = run_dir / "raw-report.json"
    report_data = json.loads(report_path.read_text())
    assert report_data["cases"][0]["status"] == "pending_human"
    evidence = env["root"] / "proof.png"
    evidence.write_bytes(b"screen capture")
    attested = invoke("qa", "attest", env["run"], "--case", "TC-MANUAL", "--actor", "tester@example",
                      "--expected", "Reserva confirmada", "--actual", "Reserva confirmada", "--result", "passed",
                      "--artifact", str(evidence), "--project-dir", str(env["root"]), input="y\n")
    assert attested.exit_code == 0, attested.output
    executed = invoke("qa", "execute", env["run"], "--report", str(report_path),
                      "--project-dir", str(env["root"]), "--evidence")
    assert executed.exit_code == 0, executed.output
    saved = json.loads((run_dir / "execution-report.json").read_text())
    assert saved["cases"][0]["execution_mode"] == "manual"
    assert saved["cases"][0]["attestation"]["actor"] == "tester@example"


def test_manual_only_campaign_ignores_foreign_project_qa_configuration(env: dict[str, Any]) -> None:
    run_dir = env["root"] / ".devkit/runs" / env["run"] / "qa"
    run_dir.mkdir(parents=True, exist_ok=True)
    matrix = {"build_sha": SHA, "cases": [
        {"id": "TC-MANUAL-A", "ac_refs": ["AC-1"], "layer": "integration",
         "framework": "manual-checklist", "automation": "manual"},
        {"id": "TC-MANUAL-B", "ac_refs": ["AC-2"], "layer": "e2e",
         "framework": "manual-checklist", "automation": "manual"}]}
    (run_dir / "traceability-matrix.json").write_text(json.dumps(matrix))
    config = {"qa": {
        "target": "https://other-story.example",
        "commands": [{"case_id": "TC-OTHER", "argv": ["not-a-command"]}],
        "services": [{"name": "other-story", "container": "other-story-container"}]}}
    import yaml
    (env["root"] / ".devkit/project.yaml").write_text(yaml.safe_dump(config))

    prepared = invoke("qa", "run-configured", env["run"], "--build-sha", SHA,
                      "--environment-id", "isolated-us15", "--target-version", "middleware:current",
                      "--manual-only", "--project-dir", str(env["root"]))

    assert prepared.exit_code == 1, prepared.output
    raw = json.loads((run_dir / "raw-report.json").read_text())
    assert raw["producer"] == "devkit-qa-command-runner"
    assert [case["status"] for case in raw["cases"]] == ["pending_human", "pending_human"]
    environment = json.loads((run_dir / "environment.json").read_text())
    assert environment["target"] is None
    assert environment["services"] == []


def test_manual_only_campaign_rejects_non_manual_plan(env: dict[str, Any]) -> None:
    run_dir = env["root"] / ".devkit/runs" / env["run"] / "qa"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "traceability-matrix.json").write_text(json.dumps({
        "build_sha": SHA, "cases": [
            {"id": "TC-AUTO", "ac_refs": ["AC-1"], "automation": "full"}]}))

    result = invoke("qa", "run-configured", env["run"], "--build-sha", SHA,
                    "--environment-id", "isolated-us15", "--target-version", "middleware:current",
                    "--manual-only", "--project-dir", str(env["root"]))

    assert result.exit_code != 0
    assert "--manual-only requiere que todos los casos" in result.output


@pytest.mark.parametrize("mutation", [None, "pending", "missing_approval", "wrong_case", "build", "artifact",
                                      "checkpoint_artifact", "failed"])
@pytest.mark.parametrize("channel", ["chat", "terminal"])
def test_chat_manual_qa_records_exact_case_and_validates_build(env: dict[str, Any], mutation: str | None,
                                                             channel: str) -> None:
    from tests.helpers import manual_package, result, walk_to

    root = env["root"]
    service = env["service"]
    state = service.start("US-QA", "feature/us-1", ProjectSettings(), area="QA", adopt=True, reason="test fixture")
    service.checkpoint(state.run_id, result(state.run_id, state.current_state,
                                          gates=state.requirements[state.current_state]))
    walk_to(service, state.run_id, "QA.EXECUTE")
    state = service.get(state.run_id)
    qdir = root / ".devkit/runs" / state.run_id / "qa"
    qdir.mkdir(parents=True, exist_ok=True)
    build_sha = diff_hash(root, "HEAD")
    ids = ["TC-MANUAL", "TC-PENDING"] if mutation == "pending" else ["TC-MANUAL"]
    matrix = {"build_sha": build_sha, "cases": [
        {"id": case_id, "automation": "manual", "ac_refs": ["AC-1"], "layer": "e2e",
         "framework": "manual-checklist"} for case_id in ids]}
    (qdir / "traceability-matrix.json").write_text(json.dumps(matrix))
    import yaml
    (root / ".devkit/project.yaml").write_text(yaml.safe_dump({
        "agent": {"approval_channel": "chat"}, "qa": {"target": "https://stage.example", "commands": []}}))
    prepared = invoke("qa", "run-configured", state.run_id, "--build-sha", build_sha,
                      "--environment-id", "stage", "--target-version", "app:1.2.3", "--os", "iOS 18.0",
                      "--device", "simulator-1", "--project-dir", str(root))
    assert prepared.exit_code == 1, prepared.output
    raw_path = qdir / "raw-report.json"
    path = manual_package(root, state, matrix, "qa", ["TC-MANUAL"])
    if mutation == "failed":
        report = json.loads(path.read_text())
        report["cases"][0]["result"] = "failed"
        path.write_text(json.dumps(report))
    args = ("qa", "attest", state.run_id, "--case", "TC-MANUAL", "--manual-report", str(path),
            "--project-dir", str(root))
    requested = invoke(*args, "--request-approval")
    assert requested.exit_code == 0, requested.output
    approval_id = json.loads(requested.output)["approval"]["id"]
    if mutation == "missing_approval":
        rejected = invoke(*args, "--approval-id", approval_id)
        assert rejected.exit_code != 0
        assert json.loads(raw_path.read_text())["cases"][0]["status"] == "pending_human"
        return
    if channel == "chat":
        granted = invoke("run", "--project-dir", str(root), "grant", state.run_id, approval_id,
                         "--user-message", "Confirmo el caso manual y su resultado observado")
        assert granted.exit_code == 0, granted.output
    else:
        service.decide_approval(state.run_id, approval_id, True, {"user": "human-tester", "interactive": True})
    if mutation == "wrong_case":
        changed = json.loads(path.read_text())
        changed["cases"][0]["actual"] = "A different observed result"
        path.write_text(json.dumps(changed))
    if mutation == "build":
        environment = json.loads((qdir / "environment.json").read_text())
        environment["target_version"] = "another-build"
        (qdir / "environment.json").write_text(json.dumps(environment))
    attested = invoke(*args, "--approval-id", approval_id)
    if mutation in ("wrong_case", "build"):
        assert attested.exit_code != 0, attested.output
        assert json.loads(raw_path.read_text())["cases"][0]["status"] == "pending_human"
        return
    assert attested.exit_code == 0, attested.output
    saved = json.loads(raw_path.read_text())
    assert saved["cases"][0]["attestation"]["decided_by"].get("channel", "terminal") == channel
    if mutation == "pending":
        assert saved["cases"][1]["status"] == "pending_human"
    if mutation == "artifact":
        (qdir / saved["cases"][0]["artifacts"][0]).write_bytes(b"altered capture")
    executed = invoke("qa", "execute", state.run_id, "--report", str(raw_path), "--project-dir", str(root), "--evidence")
    if mutation in ("pending", "artifact", "failed"):
        assert executed.exit_code != 0, executed.output
        if mutation == "failed":
            assert json.loads((qdir / "execution-report.json").read_text())["cases"][0]["status"] == "failed"
    else:
        assert executed.exit_code == 0, executed.output
        payload = result(state.run_id, "QA.EXECUTE")
        payload["evidence"] = [json.loads(executed.output)]
        if mutation == "checkpoint_artifact":
            (qdir / saved["cases"][0]["artifacts"][0]).write_bytes(b"altered after execute")
            from devtools.runtime.errors import TransitionError
            with pytest.raises(TransitionError, match="manual"):
                service.checkpoint(state.run_id, payload)
        else:
            assert service.checkpoint(state.run_id, payload).current_state == "QA.REGRESSION"


def test_configured_command_requires_binding_and_docker_evidence_is_captured(env: dict[str, Any],
                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = env["root"] / ".devkit/runs" / env["run"] / "qa"
    run_dir.mkdir(parents=True, exist_ok=True)
    matrix = {"build_sha": SHA, "cases": [
        {"id": "TC-API", "ac_refs": ["AC-1"], "layer": "integration",
         "framework": "pytest", "automation": "full"}]}
    (run_dir / "traceability-matrix.json").write_text(json.dumps(matrix))
    (env["root"] / ".devkit").mkdir(exist_ok=True)
    config = {"qa": {
        "target": "http://127.0.0.1:8080",
        "commands": [{"case_id": "TC-API", "id": "test_api", "argv": [
            "python3", "-c", "print('API integration passed')"]}],
        "services": [{"name": "api", "container": "api-container"}]}}
    import yaml
    (env["root"] / ".devkit/project.yaml").write_text(yaml.safe_dump(config))
    real_which = shutil.which
    monkeypatch.setattr("devtools.commands.qa_cmd.shutil.which",
                        lambda name, *args, **kwargs: "/usr/bin/docker" if name == "docker"
                        else real_which(name, *args, **kwargs))

    def fake_run(argv, **kwargs):
        if argv[1] == "inspect":
            return SimpleNamespace(returncode=0, stdout='{"Status":"running"}|service:1.2', stderr="")
        if argv[1] == "logs":
            return SimpleNamespace(returncode=0, stdout="service ready", stderr="")
        return SimpleNamespace(returncode=0, stdout="API integration passed\n", stderr="")

    monkeypatch.setattr("devtools.commands.qa_cmd.subprocess",
                        SimpleNamespace(run=fake_run, TimeoutExpired=subprocess.TimeoutExpired,
                                        DEVNULL=subprocess.DEVNULL))
    command_result = invoke("qa", "run-configured", env["run"], "--build-sha", SHA,
                            "--environment-id", "local-docker", "--target-version", "api:1.2",
                            "--project-dir", str(env["root"]))
    assert command_result.exit_code != 0 and "oráculo aprobado" in command_result.output
    assert not (run_dir / "raw-report.json").exists()
    case = {"case_id": "TC-API", "artifacts": [], "artifact_hashes": {}}
    snapshots, problems = qa_cmd._docker_service_evidence(
        config["qa"]["services"], "2026-01-01T00:00:00Z", run_dir, case)
    assert not problems and snapshots[0]["state_image"].endswith("service:1.2")
    assert any("docker-api-logs.txt" in item for item in case["artifacts"])
    assert all(hashlib.sha256((run_dir / item).read_bytes()).hexdigest() == case["artifact_hashes"][item]
               for item in case["artifacts"])


def test_http_cards_run_against_allowlisted_host_and_pass_qa_execute(env: dict[str, Any],
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request_body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            timestamp = self.headers.get("X-Timestamp", "")
            canonical = "\n".join((self.command, self.path, hashlib.sha256(request_body).hexdigest(),
                                   timestamp, self.headers.get("X-Service-Id", "")))
            expected = base64.b64encode(hmac.new(
                b"local-hmac-test-secret", canonical.encode(), hashlib.sha256,
            ).digest()).decode()
            authenticated = (
                self.headers.get("X-Service-Id") == "middleware"
                and self.headers.get("X-Key-Id") == "test-key"
                and self.headers.get("X-Signature-Version") == "v1"
                and hmac.compare_digest(self.headers.get("X-Signature", ""), expected)
            )
            status = 200 if authenticated else 401
            body = json.dumps({"result": 0, "enabled": False, "nullable": None}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("QA_TOKEN", "synthetic-token")
    monkeypatch.setenv("INTERNAL_AUTH_SERVICE_ID", "middleware")
    monkeypatch.setenv("INTERNAL_AUTH_KEY_ID", "test-key")
    monkeypatch.setenv("INTERNAL_AUTH_SECRET", "local-hmac-test-secret")
    try:
        cards = {"test_cards": [{
            "id": "TC-HTTP", "title": "HTTP contrato", "ac_refs": ["AC-1", "AC-2", "AC-3"],
            "layer": "integration", "automation": "full", "device": "none",
            "steps": [
                {"kind": "http_request", "method": "POST", "path": "/v1/score",
                 "headers": {"Authorization": "env:QA_TOKEN"}, "json": {"sample": "synthetic"},
                 "auth": {"scheme": "hmac-sha256-v1", "service_id": "env:INTERNAL_AUTH_SERVICE_ID",
                          "key_id": "env:INTERNAL_AUTH_KEY_ID", "secret": "env:INTERNAL_AUTH_SECRET"}},
                {"kind": "http_assert", "check": "status", "expect": 200},
                {"kind": "http_assert", "check": "json_equals", "path": "result", "expect": 0},
                {"kind": "http_assert", "check": "json_equals", "path": "enabled", "expect": False},
                {"kind": "http_assert", "check": "json_equals", "path": "nullable", "expect": None},
                {"kind": "http_assert", "check": "json_absent", "path": "missing"},
            ],
        }]}
        cards_file = env["root"] / "plan.json"
        cards_file.write_text(json.dumps(cards))
        from devtools.runtime.plan import plan_hash
        digest = plan_hash(cards)
        approval = approve(env["service"], env["run"], "plan_approval", digest)
        store = env["service"].store
        state = store.load(env["run"])
        next(item for item in state.approvals if item["id"] == approval["id"])["status"] = "consumed"
        state.qa_policy = {"cards": 1, "required": True, "plan_hash": digest}
        store.save(state, state.version)
        planned = plan(env, "--cards", str(cards_file))
        assert planned.exit_code == 0, planned.output
        port = server.server_address[1]
        config = {"qa": {"http": {"allowed_hosts": [f"127.0.0.1:{port}"]}}}
        import yaml
        (env["root"] / ".devkit").mkdir(exist_ok=True)
        (env["root"] / ".devkit/project.yaml").write_text(yaml.safe_dump(config))

        run = invoke("qa", "run-http-cards", env["run"], "--cards", str(cards_file),
                     "--base-url", f"http://127.0.0.1:{port}", "--build-sha", SHA,
                     "--environment-id", "local-http", "--target-version", "api:test",
                     "--project-dir", str(env["root"]))
        assert run.exit_code == 0, run.output
        raw_path = env["root"] / ".devkit/runs" / env["run"] / "qa/raw-report.json"
        raw = json.loads(raw_path.read_text())
        assert raw["producer"] == "devkit-qa-http-card-runner"
        assert raw["cases"][0]["status"] == "passed"
        executed = invoke("qa", "execute", env["run"], "--report", str(raw_path),
                          "--project-dir", str(env["root"]), "--evidence")
        assert executed.exit_code == 0, executed.output
        manifest = json.loads((raw_path.parent / "evidence-manifest.json").read_text())
        assert manifest["init_plan_hash"] == digest
        assert manifest["cases"][0]["card_hash"] == raw["cases"][0]["card_hash"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_docker_evidence_timeout_is_reported_without_aborting_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(*args: Any, **kwargs: Any):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"], output=b"partial", stderr=b"waiting")

    monkeypatch.setattr(qa_cmd.subprocess, "run", timeout)
    result = qa_cmd._docker_read(["docker", "logs", "container"], 1)
    assert result == (124, "partial", "waiting\nDocker evidence collection timed out")


def test_execute_triage_blocks_all_failed_cases_and_reports_classification(env: dict[str, Any]) -> None:
    plan(env)
    cases = [passing("TC-AC-1"),
             {"case_id": "TC-AC-2", "status": "failed", "error": "emulator offline: adb: device offline"},
             {"case_id": "TC-AC-3", "status": "failed", "error": "boom", "attempt_results": ["failed", "passed"]}]
    ok = execute(env, cases, "--evidence")
    assert ok.exit_code == 1, ok.output
    saved = json.loads((env["root"] / ".devkit/runs" / env["run"] / "qa/execution-report.json").read_text())
    assert {c["case_id"]: c.get("classification") for c in saved["cases"]} == {
        "TC-AC-1": None, "TC-AC-2": "environment", "TC-AC-3": "flaky_test"}
    defect = env["root"] / ".devkit/runs" / env["run"] / "qa/defects/TC-AC-2.md"
    assert defect.is_file() and SHA in defect.read_text()


def test_pending_cases_skip_done_for_same_sha(env: dict[str, Any]) -> None:
    plan(env)
    execute(env, [passing("TC-AC-1"), passing("TC-AC-2"), passing("TC-AC-3")])
    same = invoke("qa", "pending", env["run"], "--build-sha", SHA, "--project-dir", str(env["root"]))
    other = invoke("qa", "pending", env["run"], "--build-sha", "b" * 40, "--project-dir", str(env["root"]))
    assert json.loads(same.output) == [] and len(json.loads(other.output)) == 3


def test_classifier_cases() -> None:
    assert qa.classify_failure("no such element: id/btn")["classification"] == "invalid_test"
    assert qa.classify_failure("x", ["failed", "failed"])["classification"] == "product_defect"
    assert qa.classify_failure("x", ["passed", "failed"])["classification"] == "flaky_test"


def test_defect_markdown_redacts_secrets(tmp_path: Path) -> None:
    text = qa.defect_markdown({"case_id": "T", "error": "password = 'S3cretValue99!x'", "commands": ["c"]},
                              report([], tmp_path), "run-1")
    assert "S3cretValue99" not in text and SHA in text


# -- regresión y aprobación humana ----------------------------------------------------

def test_regression_needs_human_approval_and_dedupes(env: dict[str, Any]) -> None:
    plan(env)
    execute(env, [passing("TC-AC-1"), passing("TC-AC-2"), passing("TC-AC-3")])
    prop = invoke("qa", "regression", "propose", env["run"], "--project-dir", str(env["root"]), "--evidence")
    assert prop.exit_code == 0 and '"regression_proposal"' in prop.output
    base = ["qa", "regression", "promote", env["run"], "--case", "TC-AC-3", "--project-dir", str(env["root"])]
    assert invoke(*base).exit_code == 1  # sin aprobación
    assert not (env["root"] / "qa/regression/index.json").exists()
    service = env["service"]
    # el run está en INIT: se concede la aprobación en el estado actual con el hash de los casos
    pending = service.request_approval(env["run"], "promote_regression", qa.digest(["TC-AC-3"]), "test")
    service.decide_approval(env["run"], pending["id"], True, {"user": "t", "interactive": True})
    done = invoke(*base)
    assert done.exit_code == 0, done.output
    suite = json.loads((env["root"] / "qa/regression/index.json").read_text())
    assert [s["layer"] for s in suite] == ["integration"]
    second = invoke("qa", "regression", "propose", env["run"], "--project-dir", str(env["root"]))
    assert second.exit_code == 0
    proposal = json.loads((env["root"] / ".devkit/runs" / env["run"] / "qa/regression-proposal.json").read_text())
    assert [d["case_id"] for d in proposal["duplicates"]] == ["TC-AC-3"]


def test_promote_rejects_other_case_hash(env: dict[str, Any]) -> None:
    plan(env)
    execute(env, [passing("TC-AC-1"), passing("TC-AC-2"), passing("TC-AC-3")])
    invoke("qa", "regression", "propose", env["run"], "--project-dir", str(env["root"]))
    approve(env["service"], env["run"], "promote_regression", qa.digest(["TC-AC-3"]))
    out = invoke("qa", "regression", "promote", env["run"], "--case", "TC-AC-1", "--project-dir", str(env["root"]))
    assert out.exit_code == 1


# -- journeys y replay -------------------------------------------------------------------

JOURNEY = '<journey id="J1" ac="AC-1"><action id="a1">Abrir la app</action><action id="a2" ac="AC-2">Login sin red</action></journey>'


def test_journey_parse_and_report() -> None:
    parsed = jr.parse_journey(JOURNEY)
    report_ = jr.journey_to_report(parsed, {"a1": {"result": "PASSED", "commands": ["c1"], "artifacts": ["s.png"]}},
                                   {"build_sha": SHA, "os": "A14", "device": "p", "seed": "1"})
    assert [c["status"] for c in report_["cases"]] == ["passed", "skipped"]
    assert report_["cases"][1]["ac_refs"] == ["AC-2"] and report_["cases"][0]["artifacts"] == ["s.png"]


def test_journey_rejects_entities_and_missing_ac() -> None:
    with pytest.raises(ValidationError):
        jr.parse_journey('<!DOCTYPE x [<!ENTITY e "x">]><journey id="a"><action ac="A">t</action></journey>')
    with pytest.raises(ValidationError, match="ac"):
        jr.parse_journey('<journey id="a"><action>t</action></journey>')


def test_replay_prefers_selectors_and_whitelists() -> None:
    steps = jr.build_replay([{"kind": "tap", "args": ["10", "20"], "selector": "id/ok"}, {"kind": "tap", "args": ["1", "2"]}],
                            {"id/ok": (10, 20)})
    assert steps[0]["selector"] == "id/ok" and steps[0]["args"] == [] and steps[1]["fragile"]
    with pytest.raises(ValidationError):
        jr.build_replay([{"kind": "rm"}])
    assert jr.replay_is_stable([True, True, True]) and not jr.replay_is_stable([False, True, True])


def test_journey_cli(env: dict[str, Any]) -> None:
    f = env["root"] / "j.xml"
    f.write_text(JOURNEY)
    assert invoke("qa", "journey", "parse", str(f)).exit_code == 0
    res = env["root"] / "res.json"
    res.write_text(json.dumps({"a1": {"result": "PASSED"}}))
    out = invoke("qa", "journey", "report", str(f), "--results", str(res), "--build-sha", SHA, "--os", "A14",
                 "--device", "p", "--seed", "1")
    assert out.exit_code == 0 and "J1.a1" in out.output


# -- runners de dispositivo ----------------------------------------------------------------

class Recorder:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], timeout: int) -> tuple[int, str]:
        self.calls.append(argv)
        return 0, "udid-1\n" if argv[:3] == ["xcrun", "simctl", "create"] else "ok"


def test_android_runner_whitelist_and_cleanup(tmp_path: Path) -> None:
    rec = Recorder()
    runner = AndroidRunner(rec, tmp_path)
    runner.provision("pixel")
    runner.input("pixel", "tap", "1", "2")
    with pytest.raises(PolicyViolation):
        runner.input("pixel", "install", "evil.apk")
    assert all(c[0] != "sh" for c in rec.calls)
    assert cleanup_pending(tmp_path.parent / "none") is None
    # cleanup usa el estado de qa/ del run
    run_dir = tmp_path / "run"
    r2 = AndroidRunner(rec, run_dir / "qa")
    r2.provision("pixel")
    assert cleanup_pending(run_dir, rec)["cleaned"] == "true"
    assert ["android", "emulator", "remove", "pixel"] in rec.calls and not (run_dir / "qa/device.json").exists()


def test_ios_runner_and_unknown_platform(tmp_path: Path) -> None:
    rec = Recorder()
    runner = IosRunner(rec, tmp_path)
    assert runner.provision("iPhone 15") == "udid-1"
    with pytest.raises(PolicyViolation):
        runner.input("udid-1", "tap")
    with pytest.raises(PolicyViolation):
        runner_for("windows")


def test_runner_failure_is_policy_violation(tmp_path: Path) -> None:
    runner = AndroidRunner(lambda argv, t: (1, "boom"), tmp_path)
    with pytest.raises(PolicyViolation):
        runner.provision("p")


def test_abort_cleans_ephemeral_device(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = env["root"] / ".devkit/runs" / env["run"]
    rec = Recorder()
    AndroidRunner(rec, run_dir / "qa").provision("pixel")
    from devtools.runtime import devicerunner
    monkeypatch.setattr(devicerunner, "subprocess_exec", rec)
    out = invoke("run", "--project-dir", str(env["root"]), "abort", env["run"], "--reason", "x")
    assert out.exit_code == 0, out.output
    assert not (run_dir / "qa/device.json").exists()
