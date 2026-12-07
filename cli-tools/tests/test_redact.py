from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner
from devtools.cli import main
from devtools.runtime.redact import (
    find_secrets,
    redact,
    redact_json,
    scan_file,
    scan_paths,
)

# Valores sintéticos con el formato de cada proveedor; no son credenciales reales.
AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
GITLAB = "glpat-" + "a1B2c3D4e5F6g7H8i9J0"
GITHUB = "ghp_" + "a" * 36
SLACK = "xoxb-" + "1234567890-abcdef"
GOOGLE = "AIza" + "S" * 35
JWT = "eyJhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "abcdefghijklmnop"
PEM = "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----"


@pytest.mark.parametrize(
    "text, kind",
    [
        (f"key={AWS}", "aws_access_key"),
        (f"export T={GITLAB}", "gitlab_token"),
        (f"t = '{GITHUB}'", "github_token"),
        (f"hook {SLACK}", "slack_token"),
        (f"k: {GOOGLE}", "google_api_key"),
        (f"auth {JWT}", "jwt"),
        ("Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345", "bearer_token"),
        ("git clone https://user:s3cr3tpass@host/repo.git", "url_credentials"),
        ('password = "hunter2hunter2"', "credential_assignment"),
        ('"apiKey": "abc123def456ghi"', "credential_assignment"),
        ("storePassword=Abc12345!", "credential_assignment"),
        (PEM, "private_key"),
    ],
)
def test_known_secret_formats_are_found(text, kind):
    assert kind in {f.kind for f in find_secrets(text)}


@pytest.mark.parametrize(
    "text",
    [
        "val password: String",
        "token_ref: GITLAB_TOKEN_REF",
        "password = ${DB_PASSWORD}",
        "password: <your password>",
        "secret = $SECRET",
        "tokenizer = Tokenizer",
        "sha256:" + "a" * 64,
        "plain prose without anything",
    ],
)
def test_placeholders_and_types_are_not_flagged(text):
    assert find_secrets(text) == []


@pytest.mark.parametrize(
    "text",
    [
        '"@csstools/css-tokenizer": "8.1.0"',
        '"@inquirer/password": "2.1.0"',
        '{"@scope/access-key-helper": {"version": "1.0.0"}}',
    ],
)
def test_dependency_names_containing_secret_keywords_are_not_flagged(text):
    assert find_secrets(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "val password = request.password",
        "password = getPasswordFromVault()",
        "token = tokenProvider.currentToken",
        "const passwordError = 'login.password.error'",
        "password_error_message = invalid_password_message",
        'passwordField = "inputPassword"',
        'password: "changeme123"',
        "api_key_header = X-Api-Key-Header",
        "if (password == confirmPassword) {",
        'val secret = "aaaaaaaaaaaa"',
        'tokenUrl = "https://example.com/oauth/token"',
    ],
)
def test_code_expressions_and_metadata_are_not_flagged(text):
    assert find_secrets(text, "src/Login.kt") == []


def test_unquoted_values_count_only_in_config_files():
    assert find_secrets("storePassword=Abc12345!", "gradle.properties")
    assert find_secrets("val storePassword = Abc12345!", "Build.kt") == []
    assert find_secrets('val storePassword = "Abc12345!"', "Build.kt")


def test_generic_credentials_are_ignored_in_tests_but_provider_formats_are_not():
    assert find_secrets('password = "hunter2hunter2"', "src/test/LoginTest.kt") == []
    assert find_secrets(f"key={AWS}", "src/test/LoginTest.kt")


def test_findings_report_the_line_but_never_the_value():
    findings = find_secrets(f"uno\ndos\nkey={AWS}\n")
    assert findings and findings[0].line == 3
    assert AWS not in repr(findings)


def test_redact_hides_values_and_keeps_context():
    clean, count = redact('password = "hunter2hunter2"\ncurl -H "Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345"')
    assert "hunter2hunter2" not in clean and "abcdefghij" not in clean
    assert "password" in clean and "[REDACTED:credential_assignment]" in clean and count == 2


def test_redact_whole_pem_block():
    clean, count = redact(f"antes\n{PEM}\ndespués")
    assert "MIIEow" not in clean and clean.startswith("antes") and clean.endswith("después") and count == 1


def test_redact_json_covers_nested_values_not_keys():
    data = {"summary": f"usé {GITLAB}", "items": [f"t={AWS}", 3, None], "nested": {"ok": "limpio"}}
    clean, count = redact_json(data)
    assert count == 2 and GITLAB not in json.dumps(clean) and AWS not in json.dumps(clean)
    assert clean["nested"] == {"ok": "limpio"} and clean["items"][1:] == [3, None]


def test_scan_file_skips_binary_and_large_files(tmp_path):
    (tmp_path / "bin").write_bytes(b"\x00\x01" + AWS.encode())
    (tmp_path / "big.txt").write_text("a" * 1_100_000)
    assert scan_file(tmp_path / "bin") is None
    assert scan_file(tmp_path / "big.txt") is None
    assert scan_file(tmp_path / "missing") is None


def test_scan_package_lock_ignores_dependency_names_but_scans_other_values(tmp_path):
    lockfile = tmp_path / "package-lock.json"
    lockfile.write_text(
        '{\n  "dependencies": {\n'
        '    "js-tokens": "4.0.0",\n'
        '    "@csstools/css-tokenizer": "8.1.0"\n'
        '  },\n  "password": "hunter2hunter2"\n}\n'
    )
    findings = scan_file(lockfile)
    assert [(finding.kind, finding.line) for finding in findings] == [("credential_assignment", 6)]


def test_scan_paths_reports_files_lines_and_skips(tmp_path):
    (tmp_path / "ok.txt").write_text("nada\n")
    (tmp_path / "bad.env").write_text(f"x=1\nkey={AWS}\n")
    (tmp_path / "bin").write_bytes(b"\x00")
    report = scan_paths(tmp_path, ["ok.txt", "bad.env", "bin", "no-existe"])
    assert report.scanned == 2 and report.skipped == ["bin"]
    assert [(p, f.line, f.kind) for p, f in report.findings] == [("bad.env", 2, "aws_access_key")]


# -- integración con el runtime ------------------------------------------------

def test_secrets_never_reach_state_or_events(service, settings, store):
    from .helpers import result

    run_id = service.start("US-1", "feature/x", settings).run_id
    payload = result(run_id, "INIT.DISCOVER", summary=f"usé {GITLAB}", resume_hint=f"token: {GITHUB}")
    state = service.checkpoint(run_id, payload)
    raw = (store.root / run_id / "state.json").read_text() + (store.root / run_id / "events.jsonl").read_text()
    assert GITLAB not in raw and GITHUB not in raw
    assert state.recovery["resume_hint"] == "token: [REDACTED:github_token]"
    accepted = next(e for e in store.read_events(run_id) if e["type"] == "checkpoint_accepted")
    assert accepted["payload"]["redactions"] == 2


def test_secrets_in_notes_details_and_reasons_are_redacted(service, settings, store):
    run_id = service.start("US-1", "feature/x", settings).run_id
    service.pause(run_id, f"clave {AWS}")
    service.record_action(run_id, "comment", "c1", details=f"api_key={GITHUB}")
    service.request_approval(run_id, "plan_approval", "sha256:" + "a" * 64, reason=f"pw {GITLAB}")
    everything = "".join(p.read_text() for p in (store.root / run_id).glob("*") if p.is_file())
    assert AWS not in everything and GITHUB not in everything and GITLAB not in everything


# -- comando -------------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "feature/x")
    (tmp_path / "a.txt").write_text("limpio\n")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-q", "-m", "a")
    return tmp_path


def _scan(repo: Path, *args: str):
    return CliRunner().invoke(main, ["secrets", "--project-dir", str(repo), "scan", *args])


def test_scan_defaults_to_changed_and_untracked_files(repo):
    assert _scan(repo).exit_code == 0
    (repo / "nuevo.txt").write_text(f"key={AWS}\n")
    out = _scan(repo)
    assert out.exit_code == 1 and "nuevo.txt:1: aws_access_key" in out.output
    assert AWS not in out.output


def test_scan_staged_and_explicit_paths_and_all(repo):
    (repo / "s.txt").write_text(f"t={GITLAB}\n")
    _git(repo, "add", "s.txt")
    assert _scan(repo, "--staged").exit_code == 1
    assert _scan(repo, "a.txt").exit_code == 0
    assert _scan(repo, "--all").exit_code == 1


def test_scan_ignores_runtime_state(repo):
    state = repo / ".devkit" / "runs" / "r1"
    state.mkdir(parents=True)
    (state / "events.jsonl").write_text(f"key={AWS}\n")
    assert _scan(repo).exit_code == 0


def test_scan_emits_gate_evidence(repo):
    ok = json.loads(_scan(repo, "a.txt", "--evidence").output)
    assert ok["gate_id"] == "secrets_scan" and ok["status"] == "passed" and ok["inputs_hash"].startswith("sha256:")
    (repo / "x.txt").write_text(f"key={AWS}\n")
    bad = CliRunner().invoke(main, ["secrets", "--project-dir", str(repo), "scan", "x.txt", "--evidence"])
    assert bad.exit_code == 1 and json.loads(bad.output)["status"] == "failed"


def test_evidence_is_accepted_by_the_gate_engine(repo, service, settings):
    from devtools.runtime.models import Evidence

    evidence = json.loads(_scan(repo, "a.txt", "--evidence").output)
    problems: list[str] = []
    assert Evidence.parse(evidence, "e", problems) is not None, problems


def test_scan_outside_git_requires_explicit_paths(tmp_path):
    out = _scan(tmp_path)
    assert out.exit_code == 1 and "git" in out.output
    (tmp_path / "f.txt").write_text("ok")
    assert _scan(tmp_path, "f.txt").exit_code == 0
