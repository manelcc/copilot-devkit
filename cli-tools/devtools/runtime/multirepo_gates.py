"""Gates ejecutados y agregados por repositorio para un único run."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import generated_output, learn, machine, multirepo, unitpolicy
from .access import OP_WRITE, RULES_RELATIVE_PATH, AccessRules
from .backlog import load_stack_resolutions
from .baseline import load_baseline_commands, run_baseline
from .capabilities import SearchRoots, _find_skill, resolve_capabilities
from .context import build_context
from .conventions import check_ui_conventions, load_ui_conventions
from .devsmoke import load_smoke_steps, run_device_smoke, touches_ui
from .errors import PolicyViolation, ValidationError
from .findings import DecisionStore, load_findings
from .gaterun import GATES, load_gate_spec, run_gate
from .inventory import build_inventory
from .models import RUN_ACTIVE, RunState, StepResult
from .projectconfig import load_settings
from .qualityhistory import QualityHistory
from .redact import redact, redact_json, scan_paths
from .scope import changed_files, check_no_relaxation, check_scope
from .stackdetect import detect_stacks
from .stacks import PROFILES
from .staticcheck import (
    analyze_base_report,
    analyze_diff_report,
    mark_baseline_findings,
    validate_review,
)
from .store import FileStateStore
from .units import UnitStore

LOCAL_GATES = frozenset({
    "project_inventory", "stack_detection", "capability_manifest", "project_context",
    "knowledge_candidates", "knowledge_classification", "docs_synced", "skill_validated",
    "baseline_report", "scope", "no_quality_relaxation", "build", "static_analysis",
    "unit_tests", "coverage", "secrets_scan", "clean_code", "architecture", "ui_conventions", "device_smoke",
})
INIT_GATES = frozenset({
    "project_inventory", "stack_detection", "capability_manifest", "project_context", "baseline_report",
})
COMMAND_GATES = frozenset({"baseline_report", *GATES})
LEARN_STEPS = {
    "knowledge_candidates": "LEARN.HARVEST", "knowledge_classification": "LEARN.CLASSIFY",
    "docs_synced": "LEARN.DOC_SYNC", "skill_validated": "LEARN.SKILL_DRAFT",
}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _project_dir(store: FileStateStore) -> Path:
    return store.root.parent.parent.resolve()


def _integrity(store: FileStateStore, state: RunState) -> None:
    from .repositories import RepositoryCoordinator

    report = RepositoryCoordinator(_project_dir(store)).reconcile(state)
    if report.blocking:
        raise PolicyViolation("; ".join(f"[{finding.code}] {finding.message}" for finding in report.blocking))


def _config_hash(repo: dict[str, Any]) -> str | None:
    return load_settings(Path(repo["root"])).config_hash


def _file_hash(path: Path) -> str:
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        content = b""
    except OSError as exc:
        raise PolicyViolation(f"no se pudo leer {path}: {exc}") from exc
    return "sha256:" + hashlib.sha256(content).hexdigest()


def _knowledge_hash(directory: Path) -> str:
    digest = hashlib.sha256()
    if directory.is_symlink():
        raise PolicyViolation(f"no se admiten enlaces en la evidencia de conocimiento: {directory}")
    if directory.exists():
        if not directory.is_dir():
            raise PolicyViolation(f"la evidencia de conocimiento debe ser un directorio: {directory}")
        for path in sorted(directory.rglob("*")):
            if path.is_symlink():
                raise PolicyViolation(f"no se admiten enlaces en la evidencia de conocimiento: {path}")
            if path.is_file():
                name = path.relative_to(directory).as_posix().encode("utf-8")
                digest.update(len(name).to_bytes(8, "big"))
                digest.update(name)
                digest.update((path.stat().st_mode & 0o777).to_bytes(2, "big"))
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return "sha256:" + digest.hexdigest()


def _policy_hash(store: FileStateStore, repo: dict[str, Any]) -> str:
    paths = (_project_dir(store) / RULES_RELATIVE_PATH, Path(repo["root"]) / RULES_RELATIVE_PATH)
    material = "\0".join(_file_hash(path) for path in paths)
    return "sha256:" + hashlib.sha256(material.encode("ascii")).hexdigest()


def _decisions_hash(store: FileStateStore, state: RunState, repo_id: str) -> str:
    return _file_hash(store._dir(state.run_id) / "repositories" / repo_id / "decisions.json")


def _context(store: FileStateStore, state: RunState, repo_id: str) -> tuple[dict[str, Any], Path, str]:
    repo = multirepo.repository(state, repo_id)
    if _config_hash(repo) != repo.get("config_hash"):
        raise PolicyViolation(f"{repo_id}: la configuración cambió desde el inicio; requiere revalidación")
    checkout = Path(repo["checkout"]).resolve()
    return repo, checkout, multirepo.tree_hash(checkout, repo_id, repo["base_sha"])


def _access_rules(store: FileStateStore, repo: dict[str, Any], checkout: Path) -> tuple[AccessRules, ...]:
    rules = []
    for directory in (Path(repo["root"]), _project_dir(store)):
        path = directory / RULES_RELATIVE_PATH
        try:
            rules.append(AccessRules(checkout, path.read_text(encoding="utf-8") if path.is_file() else ""))
        except OSError as exc:
            raise PolicyViolation(f"no se puede leer la política de acceso {path}: {exc}") from exc
    return tuple(rules)


def _check_cleanup_access(store: FileStateStore, repo: dict[str, Any], checkout: Path, relative: str) -> None:
    for rules in _access_rules(store, repo, checkout):
        decision = rules.evaluate(relative, OP_WRITE)
        if not decision.allowed:
            raise PolicyViolation(f"no se puede limpiar {relative}: {decision.reason}")


def _profile(checkout: Path, selected: str | None, rules: tuple[AccessRules, ...]) -> str | None:
    if selected:
        if selected not in PROFILES:
            raise ValidationError([f"perfil desconocido: {selected}"])
        return selected
    profiles = detect_stacks(checkout, access_rules=rules)["profiles"]
    return profiles[0] if len(profiles) == 1 else None


def _quality(
    store: FileStateStore, state: RunState, repo_id: str, checkout: Path, base: str, source: str, report_path: Path,
) -> dict[str, Any]:
    declared = load_findings(report_path, source)
    detected, analysis = analyze_diff_report(checkout, base, source)
    baseline = analyze_base_report(checkout, base, analysis["analyzed_files"], source)
    mark_baseline_findings(detected, baseline)
    repo_dir = store._dir(state.run_id) / "repositories" / repo_id
    history = QualityHistory(repo_dir, source)
    declared["findings"] = history.classify_manual_baselines(
        declared["findings"], set(changed_files(checkout, base)), base,
    )
    review_problems = validate_review(declared, source, analysis["analyzed_files"], checkout)
    decisions = DecisionStore(repo_dir)
    data, snapshot = history.record(
        declared["findings"], detected, decisions.load(), base, analysis["analyzed_files"], review_problems,
        {},
    )
    evaluation = snapshot["evaluation"]
    return {
        "status": "passed" if evaluation["passed"] else "failed",
        "tool": f"devtools findings check ({source})",
        "findings": data["findings"], "analysis": analysis, "review": declared.get("review"),
        "evaluation": evaluation,
    }


def _previous_report(
    store: FileStateStore, state: RunState, repo_id: str, repo: dict[str, Any], gate: str,
) -> dict[str, Any]:
    problems = _record_problems(store, state, repo_id, repo, gate)
    if problems:
        raise ValidationError(problems)
    record = repo["gates"][gate]
    path = _project_dir(store) / record["artifact"]
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise TypeError("el informe debe ser un objeto")
        return report
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise ValidationError([f"{repo_id}: no se puede recuperar {gate}: {exc}"]) from exc


def _init_gate(
    store: FileStateStore, state: RunState, repo_id: str, repo: dict[str, Any], checkout: Path,
    gate: str, resolutions: dict[str, str],
) -> dict[str, Any]:
    root = Path(repo["root"])
    try:
        selected = {**load_stack_resolutions(root), **resolutions}
        rules = _access_rules(store, repo, checkout)
        if gate == "project_inventory":
            inventory = build_inventory(checkout, selected, access_rules=rules)
            return {"status": "passed", "tool": "devtools project inventory", "inventory": inventory}
        if gate == "stack_detection":
            detection = detect_stacks(checkout, selected, access_rules=rules)
            passed = bool(detection["modules"]) and not detection["unresolved"]
            return {"status": "passed" if passed else "failed", "tool": "devtools stack detect",
                    "resolutions": selected, "detection": detection}
        previous = _previous_report(store, state, repo_id, repo, "stack_detection")
        detection = previous.get("detection")
        if not isinstance(detection, dict) or not isinstance(previous.get("resolutions"), dict):
            raise ValidationError([f"{repo_id}: detección o resoluciones de stack inválidas"])
        if gate == "capability_manifest":
            local = SearchRoots.default(root)
            coordinator = SearchRoots.default(_project_dir(store))
            roots = SearchRoots(local.agents + coordinator.agents, local.skills + coordinator.skills)
            manifest = resolve_capabilities(checkout, detection["profiles"], roots=roots)
            return {"status": "passed" if manifest["status"] == "ready" else "failed",
                    "tool": "devtools capabilities resolve", "manifest": manifest}
        inventory = build_inventory(checkout, previous["resolutions"], access_rules=rules)
        context = build_context(checkout, inventory, detection, additional_rules=rules)
        return {"status": "passed" if context["sources"] or context["modules"] else "failed",
                "tool": "devtools context build", "context": context}
    except ValueError as exc:
        raise ValidationError([f"{repo_id}: {exc}"]) from exc
    except OSError as exc:
        raise PolicyViolation(f"{repo_id}: no se pudo construir el contexto de INIT: {exc}") from exc


def _learn_gate(
    store: FileStateStore, state: RunState, repo_id: str, repo: dict[str, Any], checkout: Path,
    gate: str, input_file: Path | None,
) -> dict[str, Any]:
    changed = changed_files(checkout, repo["base_sha"])
    directory = store._dir(state.run_id) / "repositories" / repo_id / "knowledge"
    if gate == "knowledge_candidates":
        if input_file is None:
            raise ValidationError(["knowledge_candidates requiere --input con la lista de candidatos"])
        items = learn.read_json(input_file, "candidatos de conocimiento")
        problems = learn.validate_candidates(items, changed)
    elif gate == "knowledge_classification":
        if input_file is None:
            raise ValidationError(["knowledge_classification requiere --input con la clasificación"])
        candidates = _previous_report(store, state, repo_id, repo, "knowledge_candidates")["items"]
        items = learn.read_json(input_file, "clasificación de conocimiento")
        threshold = learn.min_confidence(_project_dir(store))
        problems = learn.validate_classification(items, candidates, set(), threshold)
        if not problems:
            names = {str(item.get("target", "")) for item in items if item.get("type") in learn.SKILL_TYPES}
            roots = SearchRoots.default(Path(repo["root"])).skills + SearchRoots.default(_project_dir(store)).skills
            existing = {name for name in names if _find_skill(name, roots)}
            problems = learn.validate_classification(items, candidates, existing, threshold)
    else:
        items = _previous_report(store, state, repo_id, repo, "knowledge_classification")["items"]
        evidence_dir = "docs-patch" if gate == "docs_synced" else "skill-proposals"
        knowledge_before = _knowledge_hash(directory / evidence_dir)
        if gate == "docs_synced":
            problems = learn.check_docs(checkout, items, changed, directory / "docs-patch")
        else:
            problems = learn.check_skill_drafts(directory / "skill-proposals", items, checkout, changed)
            for item in items:
                if item.get("type") == "project-skill":
                    name = item["target"]
                    proposal = directory / "skill-proposals" / name
                    installed = checkout / learn.project_skill_path(name)
                    if installed.is_dir() and _knowledge_hash(proposal) != _knowledge_hash(installed):
                        problems.append(f"{name}: la skill instalada no coincide con el borrador validado")
    report = {"status": "failed" if problems else "passed", "tool": f"devtools multirepo {gate}",
              "items": items, "problems": problems}
    if gate in ("docs_synced", "skill_validated"):
        report["knowledge_hash"] = _knowledge_hash(directory / evidence_dir)
        if report["knowledge_hash"] != knowledge_before:
            raise PolicyViolation(f"{repo_id}: la evidencia de conocimiento cambió durante {gate}")
    return report


def _evaluate(
    store: FileStateStore, state: RunState, repo_id: str, repo: dict[str, Any], checkout: Path,
    gate: str, profile: str | None, findings_report: Path | None, resolutions: dict[str, str],
    input_file: Path | None, gradle_java_wrapper: bool, gradle_offline: bool, cleanup_generated_file: str | None,
) -> dict[str, Any]:
    root, base = Path(repo["root"]), repo["base_sha"]
    if gate in INIT_GATES - {"baseline_report"}:
        return _init_gate(store, state, repo_id, repo, checkout, gate, resolutions)
    if gate in LEARN_STEPS:
        return _learn_gate(store, state, repo_id, repo, checkout, gate, input_file)
    if gate == "baseline_report":
        commands = load_baseline_commands(root)
        if not commands:
            raise ValidationError([f"{repo_id}: declara baseline.commands en .devkit/project.yaml"])
        report = run_baseline(checkout, commands, gradle_java_wrapper=gradle_java_wrapper,
                              gradle_offline=gradle_offline)
        return {**report, "status": "failed" if report["status"] == "unusable" else "passed",
                "baseline_status": report["status"], "tool": "devtools baseline"}
    if gate == "scope":
        access_rules = _access_rules(store, repo, checkout)
        selected = _profile(checkout, profile, access_rules)
        units = UnitStore(store._dir(state.run_id)).load()
        allowed = {name for unit in units if unit.get("repo_id") == repo_id for name in unit.get("files", [])}
        rules_file = root / RULES_RELATIVE_PATH
        rules = AccessRules(checkout, rules_file.read_text(encoding="utf-8") if rules_file.is_file() else "")
        profiles = {*detect_stacks(checkout, access_rules=access_rules)["profiles"], *([selected] if selected else [])}
        protected = tuple(sorted({path for key in profiles for path in PROFILES[key].protected_paths}))
        report = check_scope(checkout, base, list(allowed), rules, protected, state.run_id)
        coordinator = _project_dir(store)
        coordinator_rules_file = coordinator / RULES_RELATIVE_PATH
        coordinator_rules = AccessRules(
            checkout, coordinator_rules_file.read_text(encoding="utf-8") if coordinator_rules_file.is_file() else "",
        )
        coordinator_report = check_scope(checkout, base, list(allowed), coordinator_rules, protected, state.run_id)
        blocked_by_name = {item["file"]: item for item in (*report["protected"], *coordinator_report["protected"])}
        report["protected"] = list(blocked_by_name.values())
        blocked = {item["file"] for item in report["protected"]}
        report["out_of_scope"] = [name for name in report["changed"] if name not in allowed and name not in blocked]
        report["passed"] = not report["out_of_scope"] and not report["protected"]
        return {**report, "status": "passed" if report["passed"] else "failed", "tool": "devtools gate scope"}
    if gate == "no_quality_relaxation":
        report = check_no_relaxation(checkout, base)
        return {**report, "status": "passed" if report["passed"] else "failed",
                "tool": "devtools gate relaxation"}
    if gate in GATES:
        snapshot = repo.get("unit_tests_policy") or {}
        if gate == "unit_tests" and snapshot.get("policy") == unitpolicy.NOT_APPLICABLE:
            return {"status": "not_applicable", "tool": "devtools-policy", "policy": snapshot,
                    "reason": snapshot["reason"], "inputs_hash": snapshot["policy_hash"]}
        selected = _profile(checkout, profile, _access_rules(store, repo, checkout))
        spec = load_gate_spec(root, gate, selected)
        if spec is None:
            raise ValidationError([f"{repo_id}: declara gates.{gate} en .devkit/project.yaml"])
        return run_gate(checkout, base, spec, gradle_java_wrapper=gradle_java_wrapper, gradle_offline=gradle_offline,
                        capture_inputs_before=cleanup_generated_file is not None)
    if gate == "secrets_scan":
        files = changed_files(checkout, base)
        scan = scan_paths(checkout, files)
        return {
            "status": "failed" if scan.findings or scan.skipped else "passed", "tool": "devtools secrets scan",
            "scanned": scan.scanned, "skipped": scan.skipped,
            "findings": [{"file": name, "line": finding.line, "kind": finding.kind}
                         for name, finding in scan.findings],
        }
    if gate in ("clean_code", "architecture"):
        if findings_report is None:
            raise ValidationError([f"{gate}: indica --findings con la revisión semántica"])
        return _quality(store, state, repo_id, checkout, base, gate, findings_report)
    if gate == "ui_conventions":
        conventions = load_ui_conventions(root)
        report = check_ui_conventions(checkout, base, conventions) if conventions else {
            "findings": [], "blocking": False, "passed": True,
        }
        return {**report, "status": "passed" if report["passed"] else "failed",
                "tool": "devtools gate conventions"}
    if gate == "device_smoke":
        files = changed_files(checkout, base)
        steps, artifacts = load_smoke_steps(root)
        report = run_device_smoke(checkout, steps, artifacts, touches_ui(checkout, files))
        return {**report, "tool": "devtools gate smoke"}
    raise ValidationError([f"gate multirrepositorio no soportado: {gate}"])


def _copy_native_reports(report: dict[str, Any], checkout: Path, destination: Path, root: Path) -> None:
    copied = []
    for index, item in enumerate(report.get("report_artifacts", []), start=1):
        source = (checkout / item["source"]).resolve()
        if not source.is_relative_to(checkout) or not source.is_file():
            raise PolicyViolation(f"el informe nativo {item['source']!r} no está dentro del worktree")
        try:
            content = source.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise PolicyViolation(f"no se pudo leer el informe nativo {source}: {exc}") from exc
        safe = redact(content)[0]
        destination.mkdir(parents=True, exist_ok=True)
        content_hash = hashlib.sha256(safe.encode("utf-8")).hexdigest()
        target = destination / f"{index:02d}-{content_hash}-{source.name}"
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() != content_hash:
            raise PolicyViolation(f"el informe archivado {target.name} ha sido modificado")
        if not target.exists():
            fd, temporary = tempfile.mkstemp(prefix=".report-", dir=destination)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(safe)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, target)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        copied.append({"path": target.relative_to(root).as_posix(),
                       "sha256": content_hash})
    report["report_artifacts"] = copied


def execute(
    store: FileStateStore, run_id: str, repo_id: str, gate: str,
    profile: str | None = None, findings_report: Path | None = None, *,
    resolutions: dict[str, str] | None = None, input_file: Path | None = None,
    gradle_java_wrapper: bool = False, gradle_offline: bool = False, cleanup_generated_file: str | None = None,
) -> dict[str, Any]:
    if gate not in LOCAL_GATES:
        raise ValidationError([f"gate multirrepositorio no soportado: {gate}"])
    if resolutions and gate != "stack_detection":
        raise ValidationError(["--resolve solo se admite para el gate stack_detection"])
    if profile and (gate in INIT_GATES or gate in LEARN_STEPS):
        raise ValidationError(["--profile no se admite para gates de INIT o LEARN"])
    if findings_report and gate in LEARN_STEPS:
        raise ValidationError(["--findings no se admite para gates de LEARN"])
    if input_file is not None and gate not in ("knowledge_candidates", "knowledge_classification"):
        raise ValidationError(["--input solo se admite para candidatos o clasificación de LEARN"])
    if gradle_java_wrapper and gate not in COMMAND_GATES:
        raise ValidationError(["--gradle-java-wrapper solo se admite para baseline_report y gates de comandos"])
    if gradle_offline and not gradle_java_wrapper:
        raise ValidationError(["--gradle-offline requiere --gradle-java-wrapper"])
    if cleanup_generated_file is not None and gate not in COMMAND_GATES:
        raise ValidationError(["--cleanup-generated-file solo se admite para baseline_report y gates de comandos"])
    with store.lock(run_id):
        state = store.load(run_id)
        if state.status != RUN_ACTIVE:
            raise PolicyViolation("solo se ejecutan gates en un run activo")
        if gate in LEARN_STEPS and state.current_state != LEARN_STEPS[gate]:
            raise PolicyViolation(f"{gate} solo se ejecuta durante {LEARN_STEPS[gate]}")
        _integrity(store, state)
        repo, checkout, before = _context(store, state, repo_id)
        start_state = state.current_state
        plan_digest = state.multirepo_plan_hash
        knowledge_config = _file_hash(_project_dir(store) / ".devkit" / "project.yaml") if gate in LEARN_STEPS else None
        if gate not in INIT_GATES:
            multirepo.load_plan(store, state)
        cleanup_policy = None
        if cleanup_generated_file is not None:
            generated_output.validate(checkout, repo["base_sha"], cleanup_generated_file)
            _check_cleanup_access(store, repo, checkout, cleanup_generated_file)
            cleanup_policy = _policy_hash(store, repo)
        started = _now()
        report = _evaluate(
            store, state, repo_id, repo, checkout, gate, profile, findings_report, resolutions or {}, input_file,
            gradle_java_wrapper, gradle_offline, cleanup_generated_file,
        )
        finished = _now()
        current = store.load(run_id)
        if current.status != RUN_ACTIVE or current.current_state != start_state:
            raise PolicyViolation("el run cambió durante el gate; el resultado no se registra como vigente")
        _integrity(store, current)
        actual_repo, actual_checkout, after = _context(store, current, repo_id)
        if (checkout != actual_checkout or plan_digest != current.multirepo_plan_hash
                or repo["base_sha"] != actual_repo["base_sha"]
                or (gate in LEARN_STEPS
                    and knowledge_config != _file_hash(_project_dir(store) / ".devkit" / "project.yaml"))):
            raise PolicyViolation(f"{repo_id}: los inputs cambiaron durante el gate; debe repetirse")
        if cleanup_generated_file is not None:
            if cleanup_policy != _policy_hash(store, actual_repo):
                raise PolicyViolation(f"{repo_id}: la política cambió durante el gate; no se limpia la salida")
            _check_cleanup_access(store, actual_repo, actual_checkout, cleanup_generated_file)
            if any(item.get("source") == cleanup_generated_file for item in report.get("report_artifacts", [])):
                raise PolicyViolation(f"{repo_id}: la salida es un informe nativo del gate; no se elimina")
            names = multirepo._tree_files(actual_checkout, repo_id, actual_repo["base_sha"])
            other_files = [name for name in names if name != cleanup_generated_file]
            if multirepo.files_hash(actual_checkout, repo_id, actual_repo["base_sha"], other_files) != before:
                raise PolicyViolation(f"{repo_id}: los inputs cambiaron durante el gate; no se limpia la salida")
            report["generated_output_cleanup"] = generated_output.cleanup(actual_checkout, cleanup_generated_file)
            after = multirepo.tree_hash(actual_checkout, repo_id, actual_repo["base_sha"])
        if before != after:
            raise PolicyViolation(f"{repo_id}: los inputs cambiaron durante el gate; debe repetirse")
        if gradle_java_wrapper:
            report["gradle_java_wrapper_requested"] = True
        if gradle_offline:
            report["gradle_offline_requested"] = True
        root = _project_dir(store)
        artifact_dir = store._dir(run_id) / "repositories" / repo_id / "gates"
        _copy_native_reports(report, checkout, artifact_dir / f"{gate}-reports", root)
        report.update({"repo_id": repo_id, "gate": gate, "tree_hash": before, "plan_hash": plan_digest,
                       "config_hash": actual_repo.get("config_hash"), "started_at": started, "finished_at": finished})
        report, _ = redact_json(report)
        serialized = (json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        artifact_digest = hashlib.sha256(serialized).hexdigest()
        artifact = artifact_dir / f"{gate}-{artifact_digest}.json"
        if artifact.exists() and hashlib.sha256(artifact.read_bytes()).hexdigest() != artifact_digest:
            raise PolicyViolation(f"{repo_id}: el artefacto existente del gate ha sido modificado")
        if not artifact.exists():
            multirepo._write_json(artifact, report)
        record = {
            "status": report["status"], "tree_hash": before, "plan_hash": plan_digest,
            "config_hash": actual_repo.get("config_hash"), "artifact": artifact.relative_to(root).as_posix(),
            "artifact_sha256": artifact_digest, "started_at": started, "finished_at": finished,
            "policy_hash": _policy_hash(store, actual_repo),
        }
        if gate in LEARN_STEPS:
            record["knowledge_config_hash"] = knowledge_config
        if gate in ("clean_code", "architecture"):
            record["decisions_hash"] = _decisions_hash(store, current, repo_id)
        expected = current.version
        actual_repo.setdefault("gates", {})[gate] = record
        current.updated_at = finished
        store.save(current, expected)
        store.append_event(run_id, {
            "ts": finished, "run_id": run_id, "type": "repository_gate_recorded", "state": current.current_state,
            "payload": {"repo_id": repo_id, "gate": gate, **record},
        })
    result = {"repo_id": repo_id, "gate": gate, **record}
    if gradle_java_wrapper and report["status"] == "failed":
        failures = [
            {"id": item["id"], "outcome": item["outcome"], "detail": item["output_tail"]}
            for item in report.get("results", []) if item["outcome"] != "passed"
        ]
        if failures:
            result["command_errors"] = failures
    return result


def _record_problems(
    store: FileStateStore, state: RunState, repo_id: str, repo: dict[str, Any], gate: str,
    context: tuple[str, str] | None = None,
) -> list[str]:
    record = (repo.get("gates") or {}).get(gate)
    if not isinstance(record, dict):
        return [f"{repo_id}: falta el gate {gate}"]
    acceptable = ("passed", "not_applicable") if gate in ("unit_tests", "device_smoke") else ("passed",)
    if record.get("status") not in acceptable:
        return [f"{repo_id}: el gate {gate} no está superado ({record.get('status')})"]
    if (gate == "unit_tests" and record.get("status") == "not_applicable"
            and (repo.get("unit_tests_policy") or {}).get("policy") != "not_applicable"):
        return [f"{repo_id}: unit_tests no tiene política not_applicable"]
    problems = []
    try:
        if context is None:
            _, _, current_hash = _context(store, state, repo_id)
            policy_hash = _policy_hash(store, repo)
        else:
            current_hash, policy_hash = context
        if record.get("tree_hash") != current_hash:
            problems.append(f"{repo_id}: gate {gate} obsoleto; cambió el árbol de código")
        if gate not in INIT_GATES and record.get("plan_hash") != state.multirepo_plan_hash:
            problems.append(f"{repo_id}: gate {gate} obsoleto; cambió el plan")
        if record.get("config_hash") != repo.get("config_hash"):
            problems.append(f"{repo_id}: gate {gate} obsoleto; cambió la configuración")
        if record.get("policy_hash") != policy_hash:
            problems.append(f"{repo_id}: gate {gate} obsoleto; cambió la política de acceso")
        if gate in LEARN_STEPS and record.get("knowledge_config_hash") != _file_hash(
            _project_dir(store) / ".devkit" / "project.yaml",
        ):
            problems.append(f"{repo_id}: gate {gate} obsoleto; cambió la configuración del coordinador")
        if gate in ("clean_code", "architecture") and record.get("decisions_hash") != _decisions_hash(
            store, state, repo_id,
        ):
            problems.append(f"{repo_id}: gate {gate} obsoleto; cambiaron las decisiones de calidad")
        path = (_project_dir(store) / record["artifact"]).resolve()
        if not path.is_relative_to(store._dir(state.run_id).resolve()):
            raise ValidationError(["artefacto fuera del run"])
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != record["artifact_sha256"]:
            problems.append(f"{repo_id}: artefacto del gate {gate} modificado")
        else:
            report = json.loads(content)
            if gate in ("docs_synced", "skill_validated"):
                evidence_dir = "docs-patch" if gate == "docs_synced" else "skill-proposals"
                directory = store._dir(state.run_id) / "repositories" / repo_id / "knowledge" / evidence_dir
                if report.get("knowledge_hash") != _knowledge_hash(directory):
                    problems.append(f"{repo_id}: evidencia de conocimiento del gate {gate} modificada")
            for native in report.get("report_artifacts", []):
                native_path = (_project_dir(store) / native["path"]).resolve()
                if (not native_path.is_relative_to(store._dir(state.run_id).resolve())
                        or hashlib.sha256(native_path.read_bytes()).hexdigest() != native["sha256"]):
                    problems.append(f"{repo_id}: informe nativo del gate {gate} modificado")
    except (OSError, KeyError, json.JSONDecodeError, ValidationError, PolicyViolation) as exc:
        problems.append(f"{repo_id}: no se puede verificar el gate {gate}: {exc}")
    return problems


def _contexts(store: FileStateStore, state: RunState) -> dict[str, tuple[str, str]]:
    if state.repositories is None:
        raise ValidationError(["este run no es multirrepositorio"])
    return {
        repo_id: (_context(store, state, repo_id)[2], _policy_hash(store, repo))
        for repo_id, repo in state.repositories.items()
    }


def aggregate(
    store: FileStateStore, state: RunState, gate: str, *, _integrity_checked: bool = False,
    _cached_contexts: dict[str, tuple[str, str]] | None = None,
) -> dict[str, Any]:
    if state.repositories is None or gate not in LOCAL_GATES:
        raise ValidationError([f"gate multirrepositorio no soportado: {gate}"])
    if not _integrity_checked:
        _integrity(store, state)
    problems = [
        problem for repo_id, repo in sorted(state.repositories.items())
        for problem in _record_problems(store, state, repo_id, repo, gate,
                                        _cached_contexts.get(repo_id) if _cached_contexts is not None else None)
    ]
    if problems:
        raise ValidationError(problems)
    records = {repo_id: repo["gates"][gate] for repo_id, repo in sorted(state.repositories.items())}
    encoded = json.dumps(records, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return {
        "gate_id": gate, "status": "passed", "tool": "devtools multirepo aggregate",
        "inputs_hash": "sha256:" + hashlib.sha256(encoded).hexdigest(),
        "started_at": min(record["started_at"] for record in records.values()),
        "finished_at": max(record["finished_at"] for record in records.values()),
        "summary": "; ".join(f"{repo_id}: {record['status']}" for repo_id, record in records.items()),
    }


def checkpoint_problems(store: FileStateStore, state: RunState, result: StepResult) -> list[str]:
    if state.repositories is None or result.status != "passed":
        return []
    step = state.current_state
    init_gate = {
        "INIT.DISCOVER": "project_inventory", "INIT.STACK_DETECT": "stack_detection",
        "INIT.CAPABILITIES": "capability_manifest", "INIT.BASELINE": "baseline_report",
        "INIT.CONTEXT": "project_context",
    }.get(step)
    if init_gate:
        gates_to_check = (init_gate,)
    elif step == "DEV.IMPLEMENT":
        gates_to_check = tuple(machine.required_gates(step, state.requirements))
    elif step == "DEV.GATES":
        gates_to_check = (*machine.required_gates("DEV.IMPLEMENT", state.requirements),
                          *machine.required_gates(step, state.requirements))
    elif step.startswith(("DEV.READY", "QA.", "LEARN.", "INT.")):
        gates_to_check = (*machine.required_gates("DEV.IMPLEMENT", state.requirements),
                          *machine.required_gates("DEV.GATES", state.requirements))
        if step.startswith(("LEARN.", "INT.")):
            learn_index = (machine.AREA_STEPS["LEARN"].index(machine.step_of(step))
                           if step.startswith("LEARN.") else len(machine.AREA_STEPS["LEARN"]))
            gates_to_check += tuple(
                gate for gate, learn_step in LEARN_STEPS.items()
                if machine.AREA_STEPS["LEARN"].index(machine.step_of(learn_step)) <= learn_index
            )
            if step.startswith("LEARN."):
                gates_to_check += tuple(machine.required_gates(step, state.requirements))
    else:
        return []
    problems: list[str] = []
    supplied = {e.gate_id: e for e in result.evidence}
    try:
        _integrity(store, state)
        contexts = _contexts(store, state)
    except (ValidationError, PolicyViolation) as exc:
        return [str(exc)]
    for gate in dict.fromkeys(gates_to_check):
        if gate not in LOCAL_GATES:
            problems.append(f"{gate}: gate por repositorio todavía no soportado")
            continue
        try:
            expected = aggregate(store, state, gate, _integrity_checked=True, _cached_contexts=contexts)
        except (ValidationError, PolicyViolation) as exc:
            problems.append(str(exc))
            continue
        if gate in machine.required_gates(step, state.requirements):
            evidence = supplied.get(gate)
            if evidence is None or evidence.inputs_hash != expected["inputs_hash"]:
                problems.append(f"{gate}: la evidencia agregada no corresponde a todos los repositorios")
        elif gate in LEARN_STEPS and (state.gates.get(gate) or {}).get("inputs_hash") != expected["inputs_hash"]:
            problems.append(f"{gate}: la evidencia agregada registrada ha cambiado")
    return problems
