from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime import journey as jr, qa
from devtools.runtime.devicerunner import AndroidRunner, IosRunner, cleanup_pending, runner_for
from devtools.runtime.errors import PolicyViolation, ValidationError
from devtools.runtime.git import GitPort
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore
from tests.helpers import approve

FW = ("--framework", "unit=junit", "--framework", "integration=junit", "--framework", "ui_component=compose-test",
      "--framework", "e2e=espresso")
APPROVED = {"unit": "junit", "integration": "junit", "ui_component": "compose-test", "e2e": "espresso"}
ACS = [{"id": "AC-1", "text": "El usuario ve el saldo en la pantalla"},
       {"id": "AC-2", "text": "El login falla sin red"},
       {"id": "AC-3", "text": "Calcula el total"}]
SHA = "a" * 40


def invoke(*args: str):
    return CliRunner().invoke(main, list(args))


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
    return invoke("qa", "plan", env["run"], "--acceptance", str(env["ac"]), "--build-sha", SHA,
                  "--project-dir", str(env["root"]), *FW, *extra)


# -- plan, capas y matriz ------------------------------------------------------------

def test_plan_covers_every_ac_and_selects_layers(env: dict[str, Any]) -> None:
    out = plan(env, "--evidence")
    assert out.exit_code == 0, out.output
    cases = {c["ac_refs"][0]: c for c in json.loads((env["root"] / ".devkit/runs" / env["run"]
                                                    / "qa/test-plan.json").read_text())["cases"]}
    assert cases["AC-1"]["layer"] == "ui_component" and cases["AC-2"]["layer"] == "integration"
    assert cases["AC-2"]["critical"] and cases["AC-3"]["layer"] == "unit"
    assert '"qa_plan"' in out.output


def test_plan_never_introduces_unapproved_framework(env: dict[str, Any]) -> None:
    out = invoke("qa", "plan", env["run"], "--acceptance", str(env["ac"]), "--build-sha", SHA,
                 "--project-dir", str(env["root"]), "--framework", "e2e=espresso")
    assert out.exit_code == 1


def test_validate_matrix_problems() -> None:
    bad = {"cases": [{"id": "T1", "layer": "e2e", "framework": "maestro", "ac_refs": ["AC-1"]}]}
    problems = qa.validate_matrix(bad, ["AC-1", "AC-9"], APPROVED)
    assert any("no está aprobado" in p for p in problems) and any("AC-9" in p for p in problems)
    many = {"cases": [{"id": f"T{i}", "layer": "e2e", "framework": "espresso", "ac_refs": ["A"]} for i in range(4)]}
    assert any("E2E" in p for p in qa.validate_matrix(many, ["A"], APPROVED))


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

def report(cases: list[dict[str, Any]]) -> dict[str, Any]:
    return {"build_sha": SHA, "os": "Android 14", "device": "pixel-api34", "seed": "42", "cases": cases}


def write_report(env: dict[str, Any], cases: list[dict[str, Any]]) -> Path:
    path = env["root"] / "raw.json"
    path.write_text(json.dumps(report(cases)))
    return path


def execute(env: dict[str, Any], cases: list[dict[str, Any]], *extra: str):
    return invoke("qa", "execute", env["run"], "--report", str(write_report(env, cases)),
                  "--project-dir", str(env["root"]), *extra)


def passing(case_id: str) -> dict[str, Any]:
    return {"case_id": case_id, "status": "passed", "commands": ["adb shell input tap 1 1"]}


def test_execute_requires_all_cases_and_metadata(env: dict[str, Any]) -> None:
    plan(env)
    assert execute(env, [passing("TC-AC-1")]).exit_code == 1  # faltan casos
    bad = env["root"] / "meta.json"
    bad.write_text(json.dumps({"cases": [passing("TC-AC-1")]}))
    assert invoke("qa", "execute", env["run"], "--report", str(bad), "--project-dir", str(env["root"])).exit_code == 1


def test_execute_triage_blocks_product_defect_but_not_flaky_or_env(env: dict[str, Any]) -> None:
    plan(env)
    cases = [passing("TC-AC-1"),
             {"case_id": "TC-AC-2", "status": "failed", "error": "emulator offline: adb: device offline"},
             {"case_id": "TC-AC-3", "status": "failed", "error": "boom", "attempt_results": ["failed", "passed"]}]
    ok = execute(env, cases, "--evidence")
    assert ok.exit_code == 0, ok.output
    saved = json.loads((env["root"] / ".devkit/runs" / env["run"] / "qa/execution-report.json").read_text())
    assert {c["case_id"]: c.get("classification") for c in saved["cases"]} == {
        "TC-AC-1": None, "TC-AC-2": "environment", "TC-AC-3": "flaky_test"}
    cases[2] = {"case_id": "TC-AC-3", "status": "failed", "error": "expected 5 but was 4"}
    bad = execute(env, cases)
    assert bad.exit_code == 1 and "TC-AC-3" in bad.output
    defect = env["root"] / ".devkit/runs" / env["run"] / "qa/defects/TC-AC-3.md"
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


def test_defect_markdown_redacts_secrets() -> None:
    text = qa.defect_markdown({"case_id": "T", "error": "password = 'S3cretValue99!x'", "commands": ["c"]},
                              report([]), "run-1")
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
    assert [s["layer"] for s in suite] == ["unit"]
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
    assert qa.validate_report(report_) == []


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
