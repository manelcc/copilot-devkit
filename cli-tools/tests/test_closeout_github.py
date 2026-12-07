"""Cierre: adaptador GitHub (PR + Actions) con transporte simulado y contrato común."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from devtools.runtime.errors import ValidationError
from devtools.runtime.github_api import (
    GitHubCi,
    GitHubConfig,
    GitHubScm,
    env_provider,
    load_github_config,
)
from devtools.runtime.gitlab_api import RateLimited
from devtools.runtime.ports import contract_problems
from devtools.runtime.workitem import WorkItemUnavailable

TOKEN = "gh-token-value-for-tests"
CFG = GitHubConfig("acme/app", "GH_TOKEN")
SHA = "a" * 40


class FakeGitHub:
    def __init__(self) -> None:
        self.prs: list[dict[str, Any]] = []
        self.status = None

    def __call__(self, method: str, url: str, headers: dict[str, str], body: dict[str, Any] | None):
        assert headers["Authorization"] == f"Bearer {TOKEN}"
        if self.status:
            return self.status, {"message": "API rate limit exceeded"} if self.status == 403 else None
        if method == "GET" and "/pulls?" in url:
            return 200, list(self.prs)
        if method == "GET" and "/pulls/" in url:
            return (200, self.prs[0]) if self.prs else (404, None)
        if method == "POST" and url.endswith("/pulls"):
            pr = {"number": 3, "html_url": "https://gh/pr/3", "head": {"ref": body["head"], "sha": SHA},
                  "base": {"ref": body["base"]}, "draft": body["draft"], "state": "open", "body": body["body"]}
            self.prs.append(pr)
            return 201, pr
        if method == "PATCH":
            self.prs[0]["body"] = body["body"]
            return 200, self.prs[0]
        if method == "POST" and url.endswith("/ready_for_review"):
            self.prs[0]["draft"] = False
            return 200, self.prs[0]
        if method == "PUT" and url.endswith("/merge"):
            self.prs[0]["state"] = "closed"
            self.prs[0]["merged_at"] = "2026-10-13T10:00:00Z"
            return 200, {"merged": True, "sha": SHA}
        if "/branches/" in url and url.endswith("/protection"):
            return (200, {}) if "develop" in url else (404, None)
        if "/branches/" in url:
            return (200, {"commit": {"sha": "b" * 40}}) if "feature" in url else (404, None)
        if "/actions/runs?" in url:
            return 200, {"workflow_runs": [{"id": 5, "head_sha": SHA, "status": "completed", "conclusion": "failure"},
                                           {"id": 4, "head_sha": "c" * 40, "status": "completed",
                                            "conclusion": "success"}]}
        if url.endswith("/jobs?filter=latest&per_page=100"):
            return 200, {"jobs": [{"id": 9, "name": "unit", "conclusion": "failure"},
                                  {"id": 10, "name": "lint", "conclusion": "success"}]}
        if url.endswith("/logs"):
            return 200, "FAILED test\npassword = 'S3cretValue99!x'\n"
        if url.endswith("/rerun-failed-jobs"):
            return 201, None
        if "/actions/runs/5" in url:
            return 200, {"id": 5, "head_sha": SHA, "status": "queued"}
        return 404, None


@pytest.fixture
def adapters():
    fake = FakeGitHub()
    env = {"GH_TOKEN": TOKEN}
    return fake, GitHubScm(CFG, env, fake), GitHubCi(CFG, env, fake)


def test_contract_structure(adapters) -> None:
    _, scm, ci = adapters
    assert contract_problems(scm=scm, ci=ci) == []


def test_create_is_idempotent_and_draft(adapters) -> None:
    fake, scm, _ = adapters
    first = scm.create_change_request("feature/x", "develop", "t", "d", draft=True)
    again = scm.create_change_request("feature/x", "develop", "t", "d", draft=True)
    assert first.id == again.id == "3" and first.draft and len(fake.prs) == 1


def test_merge_marks_draft_ready_and_verifies_remote_state(adapters) -> None:
    fake, scm, _ = adapters
    pr = scm.create_change_request("feature/x", "develop", "t", "d", draft=True)

    merged = scm.merge_change_request(pr.id, SHA)

    assert merged.state == "merged"
    assert fake.prs[0]["draft"] is False
    assert scm.merge_change_request(pr.id, SHA).state == "merged"


def test_merge_rejects_head_sha_changed_after_approval(adapters) -> None:
    fake, scm, _ = adapters
    pr = scm.create_change_request("feature/x", "develop", "t", "d")
    fake.prs[0]["head"]["sha"] = "b" * 40

    with pytest.raises(WorkItemUnavailable, match="cambió desde la aprobación"):
        scm.merge_change_request(pr.id, SHA)


def test_description_is_redacted_before_sending(adapters) -> None:
    fake, scm, _ = adapters
    scm.create_change_request("feature/x", "develop", "t", "ok\npassword = 'S3cretValue99!x'")
    assert "S3cretValue99" not in fake.prs[0]["body"]


def test_remote_head_and_protection(adapters) -> None:
    _, scm, _ = adapters
    assert scm.remote_head("feature/x") == "b" * 40 and scm.remote_head("nope") is None
    assert scm.protection("develop")["protected"] and not scm.protection("x")["protected"]


def test_pipeline_for_sha_maps_conclusion(adapters) -> None:
    _, _, ci = adapters
    assert ci.pipeline_for_sha("feature/x", SHA).status == "failed"
    assert ci.pipeline_for_sha("feature/x", "d" * 40) is None


def test_failed_jobs_only_failures_and_logs_redacted(adapters) -> None:
    _, _, ci = adapters
    jobs = ci.failed_jobs("5")
    assert [j.name for j in jobs] == ["unit"] and "S3cretValue99" not in jobs[0].log


def test_retry_returns_pending(adapters) -> None:
    _, _, ci = adapters
    assert ci.retry_pipeline("5").status == "pending"


def test_missing_token_and_auth_errors(adapters) -> None:
    fake, _, _ = adapters
    with pytest.raises(WorkItemUnavailable):
        GitHubScm(CFG, {}, fake).find_change_request("b")
    fake.status = 401
    with pytest.raises(WorkItemUnavailable):
        GitHubScm(CFG, {"GH_TOKEN": TOKEN}, fake).find_change_request("b")


def test_rate_limit_is_distinguished_from_auth(adapters) -> None:
    fake, scm, _ = adapters
    fake.status = 403
    with pytest.raises(RateLimited):
        scm.find_change_request("b")


def _write_env(root: Path, text: str) -> None:
    (root / ".devkit" / "environments").mkdir(parents=True)
    (root / ".devkit" / "environments" / "dev.yaml").write_text(text)


def test_config_loader_and_provider(tmp_path: Path) -> None:
    _write_env(tmp_path, "provider: github\ngithub:\n  repo: acme/app\n  token_ref: GH_TOKEN\n")
    assert env_provider(tmp_path, "dev") == "github"
    assert load_github_config(tmp_path, "dev") == GitHubConfig("acme/app", "GH_TOKEN")


@pytest.mark.parametrize("body", [
    "provider: github\ngithub:\n  repo: nope\n  token_ref: GH_TOKEN\n",
    "provider: github\ngithub:\n  repo: a/b\n  token_ref: lower\n",
    "provider: github\ngithub:\n  repo: a/b\n  token_ref: GH_TOKEN\n  api_url: http://x\n",
])
def test_config_rejects_invalid(tmp_path: Path, body: str) -> None:
    _write_env(tmp_path, body)
    with pytest.raises(ValidationError):
        load_github_config(tmp_path, "dev")


def test_config_rejects_embedded_secret(tmp_path: Path) -> None:
    _write_env(tmp_path, "provider: github\ngithub:\n  repo: a/b\n  token_ref: GH_TOKEN\n  token: ghp_" + "a" * 36 + "\n")
    with pytest.raises(ValidationError):
        load_github_config(tmp_path, "dev")
