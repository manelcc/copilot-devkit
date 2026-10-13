"""Puertos de integración (WP-06.1). Sin supuestos de GitLab: GitHub y Azure DevOps los implementarán después."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

PIPELINE_STATUSES = ("pending", "running", "success", "failed", "canceled", "skipped", "unknown")
FINISHED_STATUSES = ("success", "failed", "canceled", "skipped")


@dataclass(frozen=True)
class ChangeRequest:
    id: str
    url: str
    source_branch: str
    target_branch: str
    draft: bool
    state: str
    head_sha: str


@dataclass(frozen=True)
class Pipeline:
    id: str
    sha: str
    status: str
    url: str = ""

    @property
    def finished(self) -> bool:
        return self.status in FINISHED_STATUSES


@dataclass(frozen=True)
class CiJob:
    id: str
    name: str
    stage: str
    status: str
    log: str = field(default="", repr=False)


class ScmPort(Protocol):
    def find_change_request(self, source_branch: str) -> ChangeRequest | None:
        """MR/PR abierta de esa rama, o None. Debe poder llamarse tras un reinicio sin duplicar."""

    def create_change_request(self, source_branch: str, target_branch: str, title: str, description: str,
                              draft: bool = True) -> ChangeRequest: ...

    def update_description(self, change_request_id: str, description: str) -> ChangeRequest: ...

    def get_change_request(self, change_request_id: str) -> ChangeRequest: ...

    def merge_change_request(self, change_request_id: str, expected_head_sha: str) -> ChangeRequest: ...

    def remote_head(self, branch: str) -> str | None: ...


class CiPort(Protocol):
    def pipeline_for_sha(self, branch: str, sha: str) -> Pipeline | None: ...

    def failed_jobs(self, pipeline_id: str) -> list[CiJob]:
        """Jobs fallidos con su traza ya redactada."""

    def retry_pipeline(self, pipeline_id: str) -> Pipeline: ...


def contract_problems(scm: Any = None, ci: Any = None) -> list[str]:
    """Comprobación estructural mínima de un adaptador (los tests de contrato la usan además del comportamiento)."""
    problems = []
    for name, obj, methods in (
        ("scm", scm, ("find_change_request", "create_change_request", "update_description", "get_change_request",
                      "merge_change_request", "remote_head")),
        ("ci", ci, ("pipeline_for_sha", "failed_jobs", "retry_pipeline")),
    ):
        if obj is not None:
            problems += [f"{name}: falta {m}" for m in methods if not callable(getattr(obj, m, None))]
    return problems
