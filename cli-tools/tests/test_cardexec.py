from __future__ import annotations

import base64
import hashlib
import hmac
import json
from pathlib import Path
from urllib.error import URLError

import pytest

from devtools.runtime import cardexec, qa
from devtools.runtime.devicerunner import AndroidRunner
from devtools.runtime.errors import PolicyViolation

from .test_testcards import NFC_STEP, card


class FakeDevice:
    """Dispositivo simulado: el logcat crece con el tiempo y el usuario 'acerca la tarjeta' en `nfc_at`."""

    def __init__(self, nfc_at: float | None = None, ui: str = "Bienvenido") -> None:
        self.clock, self.nfc_at, self.ui, self.calls = 0.0, nfc_at, ui, []

    def clear_logcat(self, device): self.calls.append("clear")
    def launch(self, device, app_id): self.calls.append(f"launch {app_id}")
    def input(self, device, kind, *args): self.calls.append(f"input {kind} {' '.join(args)}")
    def ui_state(self, device): return self.ui

    def logcat(self, device):
        return "I NfcTagDiscovered id=1" if self.nfc_at is not None and self.clock >= self.nfc_at else "I boot"

    def capture(self, device, destination):
        destination.write_bytes(b"png")
        return destination

    def collect_trace(self, device, destination, seconds):
        destination.write_bytes(b"trace")
        return destination

    def sleep(self, seconds): self.clock += seconds
    def monotonic(self): return self.clock


def executor(device: FakeDevice, tmp_path: Path, notes: list) -> cardexec.CardExecutor:
    return cardexec.CardExecutor(device, "emu", "com.acme.app", tmp_path / "evidence",
                                 lambda i, t: notes.append((i, t)),
                                 sleep=device.sleep, monotonic=device.monotonic, poll_s=1.0, trace_seconds=1)


def test_full_card_passes_and_collects_requested_evidence(tmp_path):
    device = FakeDevice()
    case = executor(device, tmp_path, []).run(card(evidence=["logcat", "screenshot", "layout"]))
    assert case["status"] == "passed" and "launch com.acme.app" in device.calls
    names = {Path(a).name for a in case["artifacts"]}
    assert {"logcat.txt", "layout.json", "final.png"} <= names


def test_failed_assertion_is_a_product_defect_and_captures_evidence_anyway(tmp_path):
    case = executor(FakeDevice(ui="Error"), tmp_path, []).run(card(evidence=[]))
    assert case["status"] == "failed" and case["classification"] == "product_defect"
    assert {"logcat.txt", "final.png"} <= {Path(a).name for a in case["artifacts"]}


def test_user_action_is_confirmed_by_the_logcat_signal(tmp_path):
    notes: list = []
    nfc = card(automation="assisted", device="physical", requires=["nfc"], steps=card()["steps"] + [NFC_STEP])
    case = executor(FakeDevice(nfc_at=3), tmp_path, notes).run(nfc)
    assert case["status"] == "passed" and notes == [("Acerca la tarjeta NFC", 60)]
    assert case["user_actions"][0]["outcome"] == "confirmed" and case["user_actions"][0]["waited_s"] >= 3


def test_user_action_timeout_is_an_environment_failure(tmp_path):
    nfc = card(automation="assisted", device="physical", steps=[{**NFC_STEP, "timeout_s": 3}, *card()["steps"]])
    case = executor(FakeDevice(nfc_at=None), tmp_path, []).run(nfc)
    assert case["status"] == "failed" and case["classification"] == "environment"
    assert case["user_actions"][0]["outcome"] == "timeout"
    assert qa.blocking_failures({"cases": [case]}) == ["TC-1"]


def test_trace_evidence_is_collected(tmp_path):
    case = executor(FakeDevice(), tmp_path, []).run(card(evidence=["trace"]))
    assert any(a.endswith("trace.pftrace") for a in case["artifacts"])


def test_select_cards_skips_non_device_manual_and_unattended_assisted():
    cards = [card(id="A"), card(id="B", device="none", layer="integration"),
             card(id="C", automation="assisted", device="physical", steps=card()["steps"] + [NFC_STEP]),
             card(id="D", automation="manual", device="physical")]
    runnable, skipped = cardexec.select_cards(cards, (), allow_assisted=False)
    assert [c["id"] for c in runnable] == ["A"] and {s["case_id"] for s in skipped} == {"B", "C", "D"}
    assert [c["id"] for c in cardexec.select_cards(cards, (), True)[0]] == ["A", "C"]


def test_report_markdown_and_validation(tmp_path):
    case = executor(FakeDevice(), tmp_path, []).run(card())
    report = cardexec.build_report({"build_sha": "tree1", "os": "Android 14", "device": "emu", "seed": "1",
                                    "environment_id": "test-env", "target_version": "app:1",
                                    "producer": "devkit-qa-android-card-runner", "runner_version": "0.1.0"}, [case])
    assert qa.validate_report(report, evidence_root=tmp_path) == []
    text = cardexec.render_markdown(report, "run-1")
    assert "`TC-1`" in text and "tree1" in text


def test_android_runner_new_commands_are_fixed_argv(tmp_path):
    calls: list[list[str]] = []

    def run(argv, timeout):
        calls.append(argv)
        return 0, "I tag: ok\n"

    runner = AndroidRunner(run)
    runner.launch("emu", "com.acme.app")
    runner.clear_logcat("emu")
    assert "ok" in runner.logcat("emu")
    runner.collect_trace("emu", tmp_path / "t.pftrace", seconds=999)
    assert any(c[:5] == ["adb", "-s", "emu", "shell", "perfetto"] and "60s" in c for c in calls)
    assert any(c[3] == "pull" for c in calls if len(c) > 3)
    with pytest.raises(PolicyViolation):
        runner.launch("emu", "app; rm -rf /")


class FakeHttpResponse:
    def __init__(self, status: int, payload: str) -> None:
        self.status = status
        self.headers = {"Content-Type": "application/json"}
        self.payload = payload.encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self, _limit: int) -> bytes:
        return self.payload


def http_card(**over):
    base = {
        "id": "TC-HTTP", "ac_refs": ["AC-1"], "automation": "full", "device": "none",
        "steps": [
            {"kind": "http_request", "method": "POST", "path": "/v1/score",
             "headers": {"Authorization": "env:QA_TOKEN"}, "json": {"sample": "synthetic"}},
            {"kind": "http_assert", "check": "status", "expect": 200},
            {"kind": "http_assert", "check": "json_equals", "path": "count", "expect": 0},
            {"kind": "http_assert", "check": "json_equals", "path": "enabled", "expect": False},
            {"kind": "http_assert", "check": "json_equals", "path": "nullable", "expect": None},
            {"kind": "http_assert", "check": "json_absent", "path": "missing"},
        ],
    }
    return {**base, **over}


def test_http_card_passes_json_oracles_and_redacts_credentials(tmp_path, monkeypatch):
    secret = "synthetic-QA-secret-value"
    monkeypatch.setenv("QA_TOKEN", secret)
    requests = []

    def open_url(request, timeout):
        requests.append((request, timeout))
        return FakeHttpResponse(200, f'{{"count":0,"enabled":false,"nullable":null,"token":"{secret}"}}')

    executor = cardexec.HttpCardExecutor("https://qa.example.test", {"qa.example.test"},
                                         tmp_path / "evidence", open_url=open_url)
    case = executor.run(http_card())
    evidence = (tmp_path / "evidence/TC-HTTP/http-exchange.json").read_text()

    assert case["status"] == "passed"
    assert requests[0][0].get_header("Authorization") == secret and requests[0][1] == 15
    assert secret not in evidence and "[REDACTED:qa_field]" in evidence
    assert qa.validate_report({
        "build_sha": "tree", "os": "Linux", "device": "none", "seed": "0", "environment_id": "qa",
        "target_version": "service:1", "producer": "devkit-qa-http-card-runner", "runner_version": "0.1.0",
        "cases": [case],
    }, evidence_root=tmp_path) == []


def test_http_status_mismatch_and_unavailable_service_fail_explicitly(tmp_path, monkeypatch):
    monkeypatch.setenv("QA_TOKEN", "synthetic-token")
    executor = cardexec.HttpCardExecutor(
        "http://localhost:8080", {"localhost:8080"}, tmp_path / "evidence",
        open_url=lambda *_args, **_kwargs: FakeHttpResponse(503, '{"error":"down"}'),
    )
    case = executor.run(http_card(steps=[
        http_card()["steps"][0], {"kind": "http_assert", "check": "status", "expect": 200}]))
    assert case["status"] == "failed" and case["classification"] == "product_defect"

    unavailable = cardexec.HttpCardExecutor(
        "http://localhost:8080", {"localhost:8080"}, tmp_path / "other",
        open_url=lambda *_args, **_kwargs: (_ for _ in ()).throw(URLError("not reachable")),
    ).run(http_card(steps=[http_card()["steps"][0], {"kind": "http_assert", "check": "status", "expect": 200}]))
    assert unavailable["status"] == "failed" and unavailable["classification"] == "environment"
    assert "not reachable" not in unavailable["error"]


@pytest.mark.parametrize("response_body", ["not-json", '{"different":1}'])
def test_http_json_assertion_fails_for_invalid_or_missing_value(tmp_path, monkeypatch, response_body):
    monkeypatch.setenv("QA_TOKEN", "synthetic-token")
    executor = cardexec.HttpCardExecutor(
        "http://localhost:8080", {"localhost:8080"}, tmp_path / response_body.replace("/", "_"),
        open_url=lambda *_args, **_kwargs: FakeHttpResponse(200, response_body),
    )
    case = executor.run(http_card(steps=[
        http_card()["steps"][0], {"kind": "http_assert", "check": "json_equals", "path": "count", "expect": 0}]))

    assert case["status"] == "failed" and case["classification"] == "product_defect"


def test_http_runner_rejects_unapproved_target_and_missing_credential(tmp_path, monkeypatch):
    with pytest.raises(PolicyViolation, match="host no figura"):
        cardexec.HttpCardExecutor("https://outside.example", {"qa.example"}, tmp_path / "evidence")

    monkeypatch.delenv("QA_TOKEN", raising=False)
    executor = cardexec.HttpCardExecutor(
        "http://localhost", {"localhost"}, tmp_path / "evidence",
        open_url=lambda *_args, **_kwargs: pytest.fail("no request should be sent"),
    )
    case = executor.run(http_card())
    assert case["status"] == "failed" and case["classification"] == "environment"
    assert "falta la variable de entorno QA_TOKEN" in case["error"]


def test_http_runner_signs_hmac_v1_over_canonical_path_and_exact_json_body(tmp_path, monkeypatch):
    monkeypatch.setenv("QA_TOKEN", "synthetic-token")
    monkeypatch.setenv("INTERNAL_AUTH_SERVICE_ID", "middleware")
    monkeypatch.setenv("INTERNAL_AUTH_KEY_ID", "qa-key")
    secret = "local-synthetic-hmac-secret"
    monkeypatch.setenv("INTERNAL_AUTH_SECRET", secret)
    observed = {}

    def open_url(request, timeout):
        assert timeout == 15
        body = request.data or b""
        timestamp = request.get_header("X-timestamp")
        query = "a=1&b=2"
        path_and_query = f"{request.selector.split('?')[0]}?{query}"
        canonical = "\n".join(("POST", path_and_query, hashlib.sha256(body).hexdigest(),
                               timestamp, "middleware"))
        expected = base64.b64encode(hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).digest()).decode()
        observed.update(url=request.full_url, signature=request.get_header("X-signature"),
                        expected=expected, version=request.get_header("X-signature-version"))
        return FakeHttpResponse(200, '{"count":0}')

    signed_card = http_card(steps=[
        {"kind": "http_request", "method": "POST", "path": "/v1/score?b=2&a=1",
         "headers": {"Authorization": "env:QA_TOKEN"}, "json": {"sample": "synthetic"},
         "auth": {"scheme": "hmac-sha256-v1", "service_id": "env:INTERNAL_AUTH_SERVICE_ID",
                  "key_id": "env:INTERNAL_AUTH_KEY_ID", "secret": "env:INTERNAL_AUTH_SECRET"}},
        {"kind": "http_assert", "check": "status", "expect": 200},
    ])
    executor = cardexec.HttpCardExecutor("http://localhost:8080", {"localhost:8080"},
                                         tmp_path / "evidence", open_url=open_url)

    case = executor.run(signed_card)

    assert case["status"] == "passed"
    assert observed["url"].endswith("/v1/score?a=1&b=2")
    assert observed["signature"] == observed["expected"]
    assert observed["version"] == "v1"
    evidence = (tmp_path / "evidence/TC-HTTP/http-exchange.json").read_text()
    assert secret not in evidence and "synthetic-token" not in evidence


def test_qa_plan_uses_cards_as_cases_and_derives_the_rest():
    acs = [{"id": "AC-1", "text": "Login con tarjeta"}, {"id": "AC-2", "text": "Texto simple"}]
    plan = qa.build_plan(acs, [], {"e2e": "espresso", "unit": "junit"}, False, "tree1", [card()])
    ids = [c["id"] for c in plan["cases"]]
    assert ids == ["TC-1", "TC-AC-2"] and plan["cases"][0]["card"] is True
    assert qa.validate_matrix(plan, ["AC-1", "AC-2"], {"e2e": "espresso", "unit": "junit"}) == []
    with pytest.raises(PolicyViolation):
        qa.build_plan(acs, [], {"unit": "junit"}, False, "tree1", [card()])


def test_stale_qa_report_blocks_integration(tmp_path):
    import subprocess

    from devtools.runtime.workspace import diff_hash

    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    (repo / "a.kt").write_text("v1")
    run_dir = tmp_path / "run"
    tested = diff_hash(repo, "HEAD")
    qa.write_json(run_dir / "qa" / "execution-report.json", {"build_sha": tested})
    qa.assert_report_current(run_dir, diff_hash(repo, "HEAD"))
    (repo / "a.kt").write_text("v2")
    with pytest.raises(PolicyViolation, match="obsoleto"):
        qa.assert_report_current(run_dir, diff_hash(repo, "HEAD"))


def test_reports_not_bound_to_a_content_hash_or_missing_are_not_enforced(tmp_path):
    qa.assert_report_current(tmp_path / "none", "sha256:x")
    qa.write_json(tmp_path / "qa" / "execution-report.json", {"build_sha": "abc123"})
    with pytest.raises(PolicyViolation, match="hash verificable"):
        qa.assert_report_current(tmp_path, "sha256:other")
