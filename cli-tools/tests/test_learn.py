from __future__ import annotations

import pytest

from devtools.runtime import learn, machine
from devtools.runtime.errors import PolicyViolation, TransitionError
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService

from .helpers import approve, result, walk_to


@pytest.fixture
def svc(store) -> RunService:
    return RunService(store)


@pytest.fixture
def at_qa_ready(svc: RunService) -> str:
    run_id = svc.start("US-1", "feature/x", ProjectSettings()).run_id
    walk_to(svc, run_id, "QA.READY")
    return run_id


def _leave_qa(svc: RunService, run_id: str, next_state: str | None):
    params = machine.area_transition_hash(run_id, "QA.READY", next_state)
    approve(svc, run_id, "area_transition", params)
    extra = {"next_state": next_state} if next_state else {}
    return svc.checkpoint(run_id, result(run_id, "QA.READY", approval_params={"area_transition": params}, **extra))


def test_qa_ready_without_next_state_enters_learn(svc, at_qa_ready):
    assert _leave_qa(svc, at_qa_ready, None).current_state == "LEARN.HARVEST"


def test_learn_is_mandatory_and_returns_to_int(svc, at_qa_ready):
    assert _leave_qa(svc, at_qa_ready, "LEARN.HARVEST").current_state == "LEARN.HARVEST"
    walk_to(svc, at_qa_ready, "LEARN.READY")
    walk_to(svc, at_qa_ready, "INT.COMMIT")
    assert svc.get(at_qa_ready).current_state == "INT.COMMIT"


def test_learn_steps_require_their_evidence(svc, at_qa_ready):
    _leave_qa(svc, at_qa_ready, "LEARN.HARVEST")
    with pytest.raises(TransitionError, match="knowledge_candidates"):
        svc.checkpoint(at_qa_ready, result(at_qa_ready, "LEARN.HARVEST", gates=[]))


def test_qa_failures_return_to_dev_and_invalidate_its_gates(svc, at_qa_ready):
    assert machine.allowed_next("QA.READY", "failed") == ("DEV.IMPLEMENT",)
    assert machine.allowed_next("QA.EXECUTE", "failed") == ("DEV.IMPLEMENT",)
    state = svc.checkpoint(at_qa_ready, result(at_qa_ready, "QA.READY", status="failed", summary="bug en login"))
    assert state.current_state == "DEV.IMPLEMENT" and state.status == "active"
    assert "unit_tests" in state.stale_gates and "bug en login" in state.pending_items[0]
    walk_to(svc, at_qa_ready, "DEV.READY")
    assert svc.get(at_qa_ready).current_state == "DEV.READY"


def test_qa_cannot_jump_over_learn(svc, at_qa_ready):
    assert machine.allowed_next("QA.READY", "passed") == ("LEARN.HARVEST",)
    assert machine.area_transition_hash("r", "QA.READY") == machine.area_transition_hash("r", "QA.READY", "LEARN.HARVEST")


def test_deferred_qa_still_goes_through_learn():
    assert machine.is_qa_skip("DEV.READY", "LEARN.HARVEST") and not machine.is_qa_skip("DEV.READY", "INT.COMMIT")


def test_adopting_learn_skips_qa_and_is_a_known_area():
    assert "LEARN" in machine.AREA_ALIASES.values()
    assert not any(s.startswith(("QA.", "LEARN.")) for s in machine.states_before("LEARN.HARVEST"))


# -- núcleo ----------------------------------------------------------------------------------

def cand(**over):
    base = {"id": "K1", "kind": "algorithm", "title": "Reintento con backoff", "summary": "Backoff exponencial con jitter",
            "files": ["app/Retry.kt"]}
    return {**base, **over}


def test_no_candidates_is_valid_and_files_must_be_in_the_diff():
    assert learn.validate_candidates([], []) == []
    assert any("no está en el diff" in p for p in learn.validate_candidates([cand()], ["otro.kt"]))
    assert learn.validate_candidates([cand(files=[{"path": "app/Retry.kt"}])], ["app/Retry.kt"])
    assert learn.validate_candidates([cand()], ["app/Retry.kt"]) == []


def test_candidates_reject_secrets_and_duplicates():
    secret = cand(summary="usa password=SuperSecreto12345 en el cliente")
    assert any("secreto" in p for p in learn.validate_candidates([secret], ["app/Retry.kt"]))
    assert any("duplicado" in p for p in learn.validate_candidates([cand(), cand()], ["app/Retry.kt"]))


def skill_item(**over):
    base = {"candidate_id": "K1", "type": "platform-skill", "target": "devkit-retry-backoff",
            "reuse_evidence": ["también en sync de pagos"], "confidence": 0.9}
    return {**base, **over}


def test_every_candidate_must_be_classified_once():
    assert any("sin clasificar" in p for p in learn.validate_classification([], [cand()], set()))
    assert learn.validate_classification([skill_item()], [cand()], set()) == []


def test_skill_needs_reuse_confidence_prefix_and_no_duplicate():
    low = learn.validate_classification([skill_item(confidence=0.3)], [cand()], set())
    assert any("umbral" in p for p in low)
    assert any("reuse_evidence" in p for p in learn.validate_classification(
        [skill_item(reuse_evidence=[])], [cand()], set()))
    assert any("reuse_evidence" in p for p in learn.validate_classification(
        [skill_item(reuse_evidence=42)], [cand()], set()))
    assert any("prefijo" in p for p in learn.validate_classification(
        [skill_item(target="retry-backoff")], [cand()], set()))
    assert any("ya existe" in p for p in learn.validate_classification(
        [skill_item()], [cand()], {"devkit-retry-backoff"}))
    assert learn.validate_classification([skill_item(action="extend")], [cand()], {"devkit-retry-backoff"}) == []


def test_none_requires_a_reason_and_doc_targets_must_be_safe():
    assert learn.validate_classification([{"candidate_id": "K1", "type": "none", "reason": "trivial"}], [cand()], set()) == []
    assert learn.validate_classification([{"candidate_id": "K1", "type": "none"}], [cand()], set())
    bad = {"candidate_id": "K1", "type": "doc-update", "target": "../fuera.md"}
    assert learn.validate_classification([bad], [cand()], set())
    ok = {"candidate_id": "K1", "type": "doc-update", "target": "wiki:Home"}
    assert learn.validate_classification([ok], [cand()], set()) == []


def test_docs_check_requires_diff_or_wiki_patch(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("[roto](missing.md)\n", encoding="utf-8")
    items = [{"type": "doc-update", "target": "docs/a.md"}]
    assert any("enlace roto" in p for p in learn.check_docs(tmp_path, items, ["docs/a.md"], tmp_path / "patch"))
    assert any("no está en el diff" in p for p in learn.check_docs(tmp_path, items, [], tmp_path / "patch"))
    wiki = [{"type": "new-doc", "target": "wiki:Reintentos"}]
    assert learn.check_docs(tmp_path, wiki, [], tmp_path / "patch")
    (tmp_path / "patch").mkdir()
    (tmp_path / "patch" / "Reintentos.md").write_text("x", encoding="utf-8")
    assert learn.check_docs(tmp_path, wiki, [], tmp_path / "patch") == []


GOOD_SKILL = """---
name: devkit-retry-backoff
description: Reintento con backoff exponencial y jitter para clientes de red.
triggers:
  - "añade reintentos"
non_triggers:
  - "sin red"
---

# Retry

""" + "".join(f"{s}\nx\n" for s in learn.REQUIRED_SKILL_HEADINGS)


def write_skill(folder, text=GOOD_SKILL):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    (folder / "references").mkdir(exist_ok=True)
    (folder / "references" / "overview.md").write_text("```mermaid\nflowchart LR\nA-->B\n```\n", encoding="utf-8")


def test_skill_draft_validation_and_promotion(tmp_path):
    proposals = tmp_path / "proposals"
    write_skill(proposals / "devkit-retry-backoff")
    assert learn.validate_skill_draft(proposals / "devkit-retry-backoff", "platform-skill") == []
    with pytest.raises(PolicyViolation):
        learn.promote_skill(proposals, tmp_path / "out", "devkit-retry-backoff", {}, False)
    target = learn.promote_skill(proposals, tmp_path / "out", "devkit-retry-backoff", {"run_id": "r"}, True)
    assert (target / "provenance.json").is_file()


def test_skill_draft_rejects_missing_sections_and_user_paths(tmp_path):
    folder = tmp_path / "devkit-x-y"
    write_skill(folder, GOOD_SKILL.replace("retry-backoff", "x-y").replace(
        "## Validation\nx\n", "ver /Users/alguien/f\n"))
    problems = learn.validate_skill_draft(folder, "platform-skill")
    assert any("Validation" in p for p in problems) and any("rutas absolutas" in p for p in problems)


def test_project_skill_must_be_installed_in_the_run_diff(tmp_path):
    proposals, work = tmp_path / "proposals", tmp_path / "work"
    write_skill(proposals / "devkit-retry-backoff")
    items = [{"type": "project-skill", "target": "devkit-retry-backoff"}]
    assert any("no está instalada" in p for p in learn.check_skill_drafts(proposals, items, work, []))
    installed = learn.install_project_skill(proposals, work, "devkit-retry-backoff")
    assert (installed / "SKILL.md").is_file()
    assert any("no figura en el diff" in p for p in learn.check_skill_drafts(proposals, items, work, []))
    changed = [".github/skills/devkit-retry-backoff/SKILL.md"]
    assert learn.check_skill_drafts(proposals, items, work, changed) == []


def test_signals_group_changed_files():
    signals = {s["signal"] for s in learn.signals_from_files(["app/build.gradle.kts", "db/migration/V1.sql", "docs/a.md"])}
    assert {"dependency", "migration", "docs_touched"} <= signals
