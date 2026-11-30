from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .git import GitPort
from .models import RunState

BLOCKING, WARNING, INFO = "blocking", "warning", "info"


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    message: str


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)

    @property
    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == BLOCKING]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == WARNING]

    def has(self, code: str) -> bool:
        return any(f.code == code for f in self.findings)

    def to_list(self) -> list[dict[str, str]]:
        return [{"code": f.code, "severity": f.severity, "message": f.message} for f in self.findings]


def reconcile(
    state: RunState,
    actions: list[dict[str, Any]],
    git: GitPort,
    expected_branch: str | None = None,
) -> Report:
    """Compara el estado persistido con git y con las acciones externas registradas (02 §3.5)."""
    report = Report()
    add = report.findings.append
    if not git.available():
        add(Finding("git_unavailable", INFO, "no es un repositorio git: no se puede reconciliar"))
        return report

    branch = git.branch()
    if branch != (expected_branch or state.branch):
        add(Finding("branch_changed", BLOCKING,
                    f"el run es de la rama '{state.branch}' y ahora estás en '{branch or 'HEAD desacoplado'}'"))

    recorded = {a["ref"] for a in actions if a.get("type") == "commit" and a.get("ref")}
    for ref in sorted(recorded):
        if not git.commit_exists(ref):
            add(Finding("recorded_commit_missing", BLOCKING,
                        f"el commit registrado {ref[:12]} ya no existe (¿reescritura de historia?)"))

    head = git.head()
    if state.head_sha and head and head != state.head_sha:
        if not git.commit_exists(state.head_sha):
            add(Finding("baseline_missing", BLOCKING,
                        f"el commit base del run {state.head_sha[:12]} ya no existe"))
        elif not git.is_ancestor(state.head_sha, head):
            add(Finding("history_diverged", BLOCKING,
                        f"HEAD {head[:12]} no desciende del último commit conocido {state.head_sha[:12]}"))
        elif head in recorded:
            add(Finding("head_advanced_by_recorded_actions", INFO,
                        f"HEAD avanzó hasta un commit registrado ({head[:12]})"))
        else:
            count = git.count_between(state.head_sha, head)
            add(Finding("unrecorded_commits", WARNING,
                        f"hay {count} commit(s) nuevos sin registrar; los gates previos de desarrollo quedan obsoletos"))

    if git.is_dirty():
        add(Finding("dirty_tree", WARNING, "hay cambios sin confirmar en el árbol de trabajo"))

    unverifiable = sorted({a["type"] for a in actions if a.get("type") in ("push", "mr", "comment", "transition")})
    if unverifiable:
        add(Finding("external_unverifiable", INFO,
                    f"acciones externas registradas que aún no se pueden verificar: {', '.join(unverifiable)}"))
    return report
