from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import ValidationError
from .git import GitPort
from .plan import plan_hash
from .redact import redact_json
from .workspace import diff_hash

ACTIONS = {"smoke": "manual_smoke_attestation", "qa": "manual_qa_attestation"}
TOOL = "devtools-manual-attestation"
_HEX = re.compile(r"^[0-9a-f]{64}$")
_BUILD_FIELDS = ("build_id", "app_id", "version", "configuration", "source_commit", "source_hash")
_ENV_FIELDS = ("environment_id", "device", "os", "target_version")
EVIDENCE_TYPES = frozenset(("screenshot", "video", "logcat", "layout", "trace"))


def read_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise TypeError("se esperaba un objeto")
        return value
    except (OSError, TypeError, ValueError) as exc:
        raise ValidationError([f"no se pudo leer {path.name}: {exc}"]) from exc


def digest(value: Any) -> str:
    return plan_hash(value)


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError([f"{where}: texto obligatorio"])
    return value


def _moment(value: Any, where: str) -> datetime:
    try:
        result = datetime.fromisoformat(value)
        if result.tzinfo is None or result > datetime.now(timezone.utc):
            raise ValueError("fecha sin zona horaria o futura")
        return result
    except (TypeError, ValueError) as exc:
        raise ValidationError([f"{where}: fecha ISO con zona horaria, no futura"]) from exc


def safe_path(root: Path, relative: Any) -> Path:
    if (not isinstance(relative, str) or not relative.strip() or Path(relative).is_absolute()
            or ".." in Path(relative).parts or relative in ("report.json", "plan.json", "receipt.json")):
        raise ValidationError(["artefacto: ruta relativa invalida o reservada"])
    base = root.resolve()
    candidate = base / relative
    if not candidate.resolve().is_relative_to(base):
        raise ValidationError(["artefacto fuera del directorio de evidencia"])
    if any(part.is_symlink() for part in (candidate, *candidate.parents) if part != base.parent):
        raise ValidationError(["no se admiten enlaces simbolicos en evidencia manual"])
    return candidate


def verify_artifact(root: Path, item: Any) -> Path:
    if not isinstance(item, dict):
        raise ValidationError(["artefacto: se requiere path, sha256 y size_bytes"])
    path = safe_path(root, item.get("path"))
    expected = item.get("sha256")
    size = item.get("size_bytes")
    if not isinstance(expected, str) or not _HEX.fullmatch(expected):
        raise ValidationError(["artefacto: SHA-256 invalido"])
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        raise ValidationError(["artefacto: size_bytes debe ser positivo"])
    try:
        if path.stat().st_size != size or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("tamano o hash discordante")
    except (OSError, ValueError) as exc:
        raise ValidationError([f"artefacto ausente o alterado: {item['path']}"]) from exc
    return path


def artifact_items(report: dict[str, Any]) -> list[dict[str, Any]]:
    build = report["build"]
    return [build[key] for key in ("binary", "provenance", "installation", "build_record", "installation_record")] + [
        item for case in report["cases"] for item in case["artifacts"]]


def validate(report: dict[str, Any], root: Path, state: Any, cwd: Path, plan: dict[str, Any],
             kind: str, case_id: str | None = None) -> None:
    if kind not in ACTIONS or report.get("schema_version") != 1 or report.get("kind") != kind:
        raise ValidationError(["declaracion manual: version o tipo invalido"])
    clean, redactions = redact_json(report)
    if redactions or clean != report:
        raise ValidationError(["la declaracion contiene datos sensibles; anonimizar antes de registrar"])
    if report.get("run_id") != state.run_id or report.get("state") != state.current_state:
        raise ValidationError(["declaracion manual de otro run o estado"])
    wanted_state = "DEV.GATES" if kind == "smoke" else "QA.EXECUTE"
    if state.current_state != wanted_state or state.status not in ("active", "blocked"):
        raise ValidationError([f"la atestacion {kind} solo se registra en {wanted_state} activo o bloqueado"])
    if report.get("plan_hash") != digest(plan):
        raise ValidationError(["plan_hash: no coincide con el plan actual"])
    _text(report.get("actor"), "actor")
    _moment(report.get("executed_at"), "executed_at")
    if report.get("anonymized") is not True:
        raise ValidationError(["anonymized=true requiere revision humana previa de los artefactos"])
    environment = report.get("environment")
    build = report.get("build")
    if not isinstance(environment, dict) or not isinstance(build, dict):
        raise ValidationError(["environment y build: objetos obligatorios"])
    for key in _ENV_FIELDS:
        _text(environment.get(key), f"environment.{key}")
    for key in _BUILD_FIELDS:
        _text(build.get(key), f"build.{key}")
    if (not re.fullmatch(r"[0-9a-f]{40,64}", build["source_commit"])
            or GitPort(cwd).head() != build["source_commit"]
            or diff_hash(cwd, build["source_commit"]) != build["source_hash"]):
        raise ValidationError(["build: el codigo actual no corresponde al codigo construido"])
    if kind == "smoke":
        wanted = plan.get("smoke")
        if (state.qa_policy or {}).get("plan_hash", digest(plan)) != digest(plan):
            raise ValidationError(["el plan del smoke no coincide con la politica vigente del run"])
        if not any(item.get("action") == "plan_approval" and item.get("params_hash") == digest(plan)
                   and item.get("status") in ("granted", "consumed") for item in state.approvals):
            raise ValidationError(["el plan del smoke no tiene aprobacion humana registrada"])
    else:
        wanted = [case_id]
        planned = next((item for item in plan.get("cases", []) if item.get("id") == case_id), None)
        if not planned or planned.get("automation") != "manual":
            raise ValidationError(["solo se admite un caso QA planificado como manual"])
    cases = report.get("cases")
    if (not isinstance(wanted, list) or not wanted or not isinstance(cases, list) or not cases
            or any(not isinstance(case, dict) for case in cases)):
        raise ValidationError(["cases: lista de resultados de los casos planificados obligatoria"])
    ids = [case.get("id") for case in cases]
    invalid_ids = any(not isinstance(ident, str) for ident in [*ids, *wanted])
    if invalid_ids or len(ids) != len(set(ids)) or sorted(ids) != sorted(wanted):
        raise ValidationError(["cases: deben coincidir exactamente con los casos planificados, sin duplicados"])
    for case in cases:
        for key in ("expected", "actual"):
            _text(case.get(key), f"{case['id']}.{key}")
        if case.get("result") not in ("passed", "failed"):
            raise ValidationError([f"{case['id']}: la prueba debe estar realmente ejecutada"])
        if not isinstance(case.get("artifacts"), list) or not case["artifacts"]:
            raise ValidationError([f"{case['id']}: faltan evidencias de ejecucion"])
        captured: set[str] = set()
        for item in case["artifacts"]:
            path = verify_artifact(root, item)
            suffix = path.suffix.lower()
            category = item.get("kind", "screenshot" if suffix in (".png", ".jpg", ".jpeg") else
                                "video" if suffix == ".mp4" else None)
            if not isinstance(category, str) or category not in EVIDENCE_TYPES:
                raise ValidationError(["artefacto: kind debe identificar screenshot, video, logcat, layout o trace"])
            if ((category == "screenshot" and suffix not in (".png", ".jpg", ".jpeg"))
                    or (category == "video" and suffix != ".mp4")):
                raise ValidationError(["la prueba manual exige captura PNG/JPG o video MP4"])
            captured.add(category)
        if not captured.intersection(("screenshot", "video")):
            raise ValidationError(["la prueba manual exige al menos una captura o video"])
        definitions = plan.get("tests", []) if kind == "smoke" else plan.get("cases", [])
        definition = next((item for item in definitions if item.get("id") == case["id"]), {})
        required = definition.get("evidence", [])
        if (not isinstance(required, list) or any(not isinstance(item, str) or item not in EVIDENCE_TYPES for item in required)
                or not set(required).issubset(captured)):
            raise ValidationError([f"{case['id']}: faltan evidencias exigidas por el plan o su tipo no esta soportado"])
    for key in ("binary", "provenance", "installation", "build_record", "installation_record"):
        verify_artifact(root, build.get(key))
    provenance = read_object(verify_artifact(root, build["provenance"]))
    installation = read_object(verify_artifact(root, build["installation"]))
    for key in _BUILD_FIELDS:
        if provenance.get(key) != build[key]:
            raise ValidationError([f"provenance.{key}: no coincide con el build"])
    if provenance.get("binary_sha256") != build["binary"]["sha256"]:
        raise ValidationError(["provenance: binario discordante"])
    if provenance.get("record_sha256") != build["build_record"]["sha256"]:
        raise ValidationError(["provenance: falta vinculo con el registro del build"])
    for key in ("build_id", "app_id", "version"):
        if installation.get(key) != build[key]:
            raise ValidationError([f"installation.{key}: no coincide con el build probado"])
    for key in _ENV_FIELDS:
        if installation.get(key) != environment[key]:
            raise ValidationError([f"installation.{key}: no coincide con el target probado"])
    if (installation.get("binary_sha256") != build["binary"]["sha256"]
            or installation.get("record_sha256") != build["installation_record"]["sha256"]):
        raise ValidationError(["installation: binario o registro de instalacion discordante"])
    if _moment(installation.get("installed_at"), "installed_at") > _moment(report["executed_at"], "executed_at"):
        raise ValidationError(["la instalacion es posterior a la ejecucion declarada"])


def archive(run_dir: Path, report: dict[str, Any], source: Path, plan: dict[str, Any]) -> Path:
    parent = run_dir / "artifacts" / "manual"
    if parent.is_symlink() or not parent.resolve().is_relative_to(run_dir.resolve()):
        raise ValidationError(["directorio de archivo manual fuera del run"])
    parent.mkdir(parents=True, exist_ok=True)
    target = parent / digest(report).split(":")[1]
    if target.is_symlink():
        raise ValidationError(["no se admiten enlaces en el archivo manual"])
    if target.exists():
        if read_object(target / "report.json") != report or read_object(target / "plan.json") != plan:
            raise ValidationError(["archivo manual existente discordante"])
        for item in artifact_items(report):
            verify_artifact(target, item)
        return target
    temporary = Path(tempfile.mkdtemp(prefix=".pending-", dir=parent))
    try:
        for item in artifact_items(report):
            original = verify_artifact(source, item)
            destination = safe_path(temporary, item["path"])
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, destination)
            verify_artifact(temporary, item)
        (temporary / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        (temporary / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
        temporary.rename(target)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return target


def validate_qa_context(report: dict[str, Any], qdir: Path, matrix: dict[str, Any]) -> None:
    raw = read_object(qdir / "raw-report.json")
    environment = read_object(qdir / "environment.json")
    if matrix.get("build_sha") != report["build"]["source_hash"]:
        raise ValidationError(["build_sha del plan QA no corresponde al codigo construido"])
    for key in ("build_sha", "environment_id", "target_version"):
        wanted = matrix["build_sha"] if key == "build_sha" else report["environment"][key]
        if raw.get(key) != wanted or environment.get(key) != wanted:
            raise ValidationError([f"QA {key}: build o entorno discordante"])
    for key in ("os", "device"):
        if raw.get(key) != report["environment"][key]:
            raise ValidationError([f"QA {key}: no coincide con el target probado"])


def checkpoint_problems(service: Any, state: Any, result: Any,
                        execution_report: dict[str, Any] | None = None, require_passed: bool = True) -> list[str]:
    records = [item for item in state.artifacts if item.get("kind") == "manual_attestation"]
    if result.status != "passed":
        return []
    if not records:
        return ["evidencia manual sin atestacion registrada"] if any(
            item.tool == TOOL for item in result.evidence) else []
    project = service.store.root.resolve().parents[1]
    run_dir = service.store._dir(state.run_id)
    problems: list[str] = []
    for evidence in result.evidence:
        relevant = [item for item in records if
                    (item["manual_kind"] == "smoke" and evidence.gate_id == "device_smoke") or
                    (item["manual_kind"] == "qa" and evidence.gate_id == "qa_execution")]
        if not relevant:
            continue
        try:
            if evidence.gate_id == "device_smoke":
                record = relevant[-1]
                if evidence.inputs_hash != record["inputs_hash"] or evidence.artifact_uri != record["uri"]:
                    raise ValidationError(["device_smoke no corresponde a la atestacion registrada"])
                selected = [record]
            else:
                execution = execution_report if execution_report is not None else read_object(run_dir / "qa" / "execution-report.json")
                from .qa import digest as qa_digest
                if evidence.inputs_hash != qa_digest(execution):
                    raise ValidationError(["qa_execution no corresponde al informe registrado"])
                selected = list({item["case_id"]: item for item in relevant}.values())
            for record in selected:
                package = (project / record["uri"]).parent
                if not package.resolve().is_relative_to((run_dir / "artifacts" / "manual").resolve()):
                    raise ValidationError(["atestacion fuera del run"])
                report = read_object(package / "report.json")
                if digest(report) != record["inputs_hash"]:
                    raise ValidationError(["declaracion manual alterada"])
                plan = read_object(package / "plan.json")
                cwd = (project / record["cwd"]).resolve()
                if not cwd.is_relative_to(project):
                    raise ValidationError(["codigo probado fuera del proyecto"])
                validate(report, package, state, cwd, plan, record["manual_kind"], record.get("case_id"))
                from .humanapproval import require_approval
                approval = require_approval(state, record["approval_id"], ACTIONS[record["manual_kind"]],
                                            record["inputs_hash"], service._clock(), allow_consumed=True)
                if approval.get("status") != "consumed":
                    raise ValidationError(["la atestacion no tiene una aprobacion aplicada"])
                if require_passed and any(case["result"] != "passed" for case in report["cases"]):
                    raise ValidationError(["la prueba manual fallo"])
                if record["manual_kind"] == "qa":
                    matrix = read_object(run_dir / "qa" / "traceability-matrix.json")
                    if digest(matrix) != report["plan_hash"]:
                        raise ValidationError(["la matriz QA cambio despues de atestiguar"])
                    validate_qa_context(report, run_dir / "qa", matrix)
                    from .qa import validate_report
                    report_problems = validate_report(execution, matrix, run_dir / "qa")
                    if report_problems:
                        raise ValidationError(report_problems)
                    case = next((item for item in execution.get("cases", [])
                                 if item.get("case_id") == record["case_id"]), {})
                    attestation = case.get("attestation", {})
                    declared = report["cases"][0]
                    if (case.get("status") != report["cases"][0]["result"]
                            or attestation.get("manual_record") != record["inputs_hash"]
                            or attestation.get("actor") != report["actor"]
                            or attestation.get("timestamp") != report["executed_at"]
                            or attestation.get("decided_by") != approval["decided_by"]
                            or any(attestation.get(key) != declared[key] for key in ("expected", "actual"))
                            or sorted(case.get("artifact_hashes", {}).values()) != sorted(
                                item["sha256"] for item in declared["artifacts"])):
                        raise ValidationError(["el resultado QA no corresponde a su atestacion"])
        except (ValidationError, OSError, KeyError, TypeError, ValueError) as exc:
            problems.append(f"evidencia manual invalida: {exc}")
    return problems


def apply_qa_case(qdir: Path, report: dict[str, Any], record: dict[str, Any],
                  package: Path, approval: dict[str, Any]) -> None:
    raw_path = qdir / "raw-report.json"
    raw = read_object(raw_path)
    declared = report["cases"][0]
    case = next((item for item in raw.get("cases", []) if item.get("case_id") == declared["id"]), None)
    if not case or (case.get("status") != "pending_human"
                    and case.get("attestation", {}).get("manual_record") != record["inputs_hash"]):
        raise ValidationError(["el caso QA no esta pending_human ni corresponde al reintento exacto"])
    artifacts: list[str] = []
    hashes: dict[str, str] = {}
    for index, item in enumerate(declared["artifacts"], 1):
        original = verify_artifact(package, item)
        relative = f"evidence/manual/{record['inputs_hash'].split(':')[1]}/{index:02d}{original.suffix.lower()}"
        destination = safe_path(qdir, relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            verify_artifact(qdir, {**item, "path": relative})
        else:
            shutil.copyfile(original, destination)
            verify_artifact(qdir, {**item, "path": relative})
        artifacts.append(relative)
        hashes[relative] = item["sha256"]
    case.update(status=declared["result"], execution_mode="manual", started_at=report["executed_at"],
                finished_at=report["executed_at"], artifacts=artifacts, artifact_hashes=hashes,
                steps=[{"index": 0, "status": declared["result"], "expected": declared["expected"], "actual": declared["actual"]}],
                attestation={"actor": report["actor"], "timestamp": report["executed_at"],
                             "expected": declared["expected"], "actual": declared["actual"],
                             "manual_record": record["inputs_hash"], "approval_id": record["approval_id"],
                             "recorded_at": record["recorded_at"], "decided_by": approval["decided_by"]})
    if declared["result"] == "failed":
        case.update(classification="product_defect", error=declared["actual"])
    temporary = qdir / "raw-report.json.tmp"
    temporary.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    temporary.replace(raw_path)