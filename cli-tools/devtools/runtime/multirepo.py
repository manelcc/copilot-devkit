"""Coordinación de planes, unidades y evidencias de un run multirrepositorio."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import PolicyViolation, ValidationError
from .models import RUN_ACTIVE, RunState, StepResult
from .plan import plan_hash
from .store import FileStateStore
from .units import UnitStore, units_from_plan, validate_units

PLAN_ARTIFACT_DIR = "multirepo-plans"


def repository(state: RunState, repo_id: str, *, ready: bool = True) -> dict[str, Any]:
    if state.repositories is None:
        raise ValidationError(["este run no es multirrepositorio"])
    repo = state.repositories.get(repo_id)
    if repo is None:
        raise ValidationError([f"repositorio desconocido en el run: {repo_id!r}"])
    if ready and repo.get("status") != "ready":
        raise PolicyViolation(f"{repo_id}: la rama y el worktree aún no están preparados")
    return repo


def _update_field(digest: Any, value: bytes) -> None:
    digest.update(len(value).to_bytes(8, "big"))
    digest.update(value)


def _file_fingerprint(root: Path, name: str, digest: Any) -> None:
    path = root / name
    if not path.parent.resolve().is_relative_to(root):
        raise PolicyViolation(f"la ruta {name!r} atraviesa un enlace fuera del worktree")
    _update_field(digest, os.fsencode(name))
    try:
        info = path.lstat()
    except FileNotFoundError:
        _update_field(digest, b"missing")
        return
    except OSError as exc:
        raise PolicyViolation(f"no se pudo leer {name!r}: {exc}") from exc
    if stat.S_ISLNK(info.st_mode):
        _update_field(digest, b"symlink")
        _update_field(digest, os.fsencode(os.readlink(path)))
    elif stat.S_ISREG(info.st_mode):
        _update_field(digest, b"file+x" if info.st_mode & 0o111 else b"file")
        content = hashlib.sha256()
        try:
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    content.update(chunk)
        except OSError as exc:
            raise PolicyViolation(f"no se pudo leer {name!r}: {exc}") from exc
        _update_field(digest, content.digest())
    else:
        raise PolicyViolation(f"{name!r} no es un fichero regular ni un enlace; revisa submódulos u otros tipos")


def files_hash(worktree: Path, repo_id: str, base_sha: str, files: list[str]) -> str:
    """Identifica rutas y contenido, también antes y después de confirmar los mismos cambios."""
    root = Path(worktree).resolve()
    digest = hashlib.sha256()
    for value in (repo_id, base_sha):
        _update_field(digest, value.encode("utf-8"))
    for name in sorted(set(files), key=os.fsencode):
        _file_fingerprint(root, name, digest)
    return "sha256:" + digest.hexdigest()


def _qa_files(directory: Path) -> list[str]:
    if directory.is_symlink() or not directory.is_dir():
        raise PolicyViolation(f"el directorio QA no es seguro: {directory}")
    names = []
    for path in directory.rglob("*"):
        if path.is_symlink():
            raise PolicyViolation(f"la evidencia QA contiene un enlace: {path}")
        if path.is_file():
            names.append(path.relative_to(directory).as_posix())
        elif not path.is_dir():
            raise PolicyViolation(f"la evidencia QA contiene un archivo no regular: {path}")
    return sorted(names, key=os.fsencode)


def snapshot_qa(store: FileStateStore, state: RunState) -> str | None:
    """Conserva el resultado QA antes de volver a DEV, sin sobrescribir archivos existentes."""
    run_dir = store._dir(state.run_id).resolve()
    source = run_dir / "qa"
    if not source.exists() and not source.is_symlink():
        return None
    try:
        names = _qa_files(source)
        if not names:
            return None
        fingerprint = files_hash(source, "qa", state.run_id, names)
        history = run_dir / "qa-history"
        if history.is_symlink() or not history.resolve().is_relative_to(run_dir):
            raise PolicyViolation("el archivo histórico QA apunta fuera del run")
        history.mkdir(parents=True, exist_ok=True)
        destination = history / fingerprint.removeprefix("sha256:")
        if destination.is_symlink() or not destination.resolve().is_relative_to(run_dir):
            raise PolicyViolation("el archivo histórico QA apunta fuera del run")
        destination.mkdir(parents=True, exist_ok=True)
        for name in names:
            original, target = source / name, destination / name
            if not target.parent.resolve().is_relative_to(destination):
                raise PolicyViolation(f"el destino histórico QA atraviesa un enlace: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.parent.resolve().is_relative_to(destination):
                raise PolicyViolation(f"el destino histórico QA atraviesa un enlace: {name}")
            if target.is_symlink():
                raise PolicyViolation(f"la evidencia histórica QA contiene un enlace: {name}")
            if target.exists():
                if files_hash(source, "qa", state.run_id, [name]) != files_hash(
                    destination, "qa", state.run_id, [name],
                ):
                    raise PolicyViolation(f"la evidencia histórica QA ya existe con otro contenido: {name}")
                continue
            descriptor, temporary = tempfile.mkstemp(prefix=".qa-copy-", dir=history)
            try:
                with os.fdopen(descriptor, "wb") as dst, original.open("rb") as src:
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fchmod(dst.fileno(), original.stat().st_mode & 0o777)
                    os.fsync(dst.fileno())
                try:
                    os.link(temporary, target)
                except FileExistsError as exc:
                    raise PolicyViolation(f"la evidencia histórica QA apareció durante la copia: {name}") from exc
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        if (_qa_files(destination) != names or files_hash(source, "qa", state.run_id, names) != fingerprint
                or files_hash(destination, "qa", state.run_id, names) != fingerprint):
            raise PolicyViolation("la evidencia QA cambió durante el archivado; vuelve a intentarlo")
        return destination.relative_to(run_dir).as_posix()
    except OSError as exc:
        raise PolicyViolation(f"no se pudo conservar la evidencia QA: {exc}") from exc


def _qa_history_problems(store: FileStateStore, state: RunState) -> list[str]:
    run_dir = store._dir(state.run_id).resolve()
    problems = []
    uris = [item.get("uri") for item in state.artifacts if item.get("kind") == "qa_snapshot"]
    for uri in uris:
        if not isinstance(uri, str):
            problems.append("la evidencia QA histórica tiene una ruta inválida")
            continue
        parts = Path(uri).parts
        if len(parts) != 2 or parts[0] != "qa-history" or not re.fullmatch(r"[0-9a-f]{64}", parts[1]):
            problems.append("la evidencia QA histórica tiene una ruta inválida")
            continue
        directory = run_dir / uri
        try:
            if (directory.parent.is_symlink() or directory.is_symlink()
                    or not directory.resolve().is_relative_to(run_dir)):
                raise PolicyViolation("la evidencia histórica apunta fuera del run")
            names = _qa_files(directory)
            if files_hash(directory, "qa", state.run_id, names) != f"sha256:{parts[1]}":
                problems.append(f"evidencia QA histórica modificada: {uri}")
        except (OSError, PolicyViolation) as exc:
            problems.append(f"no se puede verificar la evidencia QA histórica {uri}: {exc}")
    return problems


def _tree_files(worktree: Path, repo_id: str, base_sha: str) -> list[str]:
    root = Path(worktree).resolve()
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root, capture_output=True, check=True,
        )
        base = subprocess.run(
            ["git", "ls-tree", "-r", "-z", "--name-only", base_sha],
            cwd=root, capture_output=True, check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise PolicyViolation(f"{repo_id}: no se pudieron enumerar los ficheros Git: {exc}") from exc
    names = [os.fsdecode(name) for name in (*result.stdout.split(b"\0"), *base.stdout.split(b"\0")) if name]
    return [name for name in names if name != ".devkit" and not name.startswith(".devkit/")]


def tree_hash(worktree: Path, repo_id: str, base_sha: str) -> str:
    """Identifica el árbol comprobado, incluyendo ficheros sin seguimiento y borrados."""
    root = Path(worktree).resolve()
    return files_hash(root, repo_id, base_sha, _tree_files(root, repo_id, base_sha))


def combined_tree_hash(store: FileStateStore, state: RunState) -> str:
    if state.repositories is None:
        raise ValidationError(["este run no es multirrepositorio"])
    from .multirepo_gates import _integrity

    _integrity(store, state)
    trees = {
        repo_id: tree_hash(Path(repo["checkout"]), repo_id, repo["base_sha"])
        for repo_id in sorted(state.repositories)
        for repo in (repository(state, repo_id),)
    }
    return plan_hash(trees)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def save_plan(store: FileStateStore, run_id: str, plan: dict[str, Any]) -> str:
    with store.lock(run_id):
        state = store.load(run_id)
        if state.repositories is None or state.status != RUN_ACTIVE or state.current_state != "INIT.PLAN":
            raise PolicyViolation("el plan multirrepositorio solo se fija durante INIT.PLAN de un run activo")
        units_from_plan(plan, repositories=set(state.repositories))
        digest = plan_hash(plan)
        expected = state.version
        path = store._dir(run_id) / "artifacts" / PLAN_ARTIFACT_DIR / f"{digest.removeprefix('sha256:')}.json"
        if path.exists():
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValidationError([f"la revisión del plan es ilegible: {exc}"]) from exc
            if plan_hash(existing) != digest:
                raise ValidationError(["la revisión existente del plan ha sido modificada"])
        else:
            _write_json(path, plan)
        state.multirepo_plan_hash = digest
        state.updated_at = datetime.now(UTC).isoformat(timespec="seconds")
        store.save(state, expected)
        store.append_event(run_id, {
            "ts": state.updated_at, "run_id": run_id, "type": "multirepo_plan_saved",
            "state": state.current_state, "payload": {"plan_hash": digest},
        })
    return digest


def load_plan(store: FileStateStore, state: RunState) -> dict[str, Any]:
    if not state.multirepo_plan_hash:
        raise ValidationError(["el plan multirrepositorio todavía no está fijado"])
    path = (store._dir(state.run_id) / "artifacts" / PLAN_ARTIFACT_DIR
            / f"{state.multirepo_plan_hash.removeprefix('sha256:')}.json")
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError([f"plan multirrepositorio no disponible o ilegible: {exc}"]) from exc
    if not isinstance(plan, dict) or not state.multirepo_plan_hash or plan_hash(plan) != state.multirepo_plan_hash:
        raise ValidationError(["el plan multirrepositorio no coincide con su hash; requiere revalidación"])
    return plan


def unit_problems(store: FileStateStore, state: RunState, *, require_done: bool) -> list[str]:
    if state.repositories is None:
        return []
    try:
        plan = load_plan(store, state)
        expected = units_from_plan(plan, repositories=set(state.repositories))
        units = UnitStore(store._dir(state.run_id)).load()
    except (ValidationError, PolicyViolation) as exc:
        return [str(exc)]
    problems = validate_units(units, repositories=set(state.repositories))
    if problems:
        return problems
    fields = ("id", "change_id", "title", "repo_id", "files", "tests", "ac_refs")
    if [{k: unit.get(k) for k in fields} for unit in units] != [
        {k: unit.get(k) for k in fields} for unit in expected
    ]:
        problems.append("las unidades no coinciden con todos los archivos del plan aprobado")
        return problems
    if require_done:
        for unit in units:
            if unit.get("status") != "done" or unit.get("owner") == "skipped":
                problems.append(f"{unit['id']}: unidad sin completar")
                continue
            try:
                repo = repository(state, unit["repo_id"])
                actual = files_hash(Path(repo["checkout"]), unit["repo_id"], repo["base_sha"], unit["files"])
                if actual != unit.get("diff_hash"):
                    problems.append(f"{unit['id']}: archivos modificados después de completar la unidad")
            except (ValidationError, PolicyViolation) as exc:
                problems.append(str(exc))
    return problems


def plan_problems(store: FileStateStore, state: RunState, result: StepResult) -> list[str]:
    if state.repositories is None or result.status != "passed" or state.current_state != "INIT.PLAN":
        return []
    problems = []
    try:
        plan = load_plan(store, state)
        units_from_plan(plan, repositories=set(state.repositories))
    except (ValidationError, PolicyViolation) as exc:
        problems.append(str(exc))
    if any(repo.get("status") != "ready" for repo in state.repositories.values()):
        problems.append("todos los repositorios necesitan una rama autorizada y un worktree antes de cerrar INIT")
    evidence = next((item for item in result.evidence if item.gate_id == "plan_traceability"), None)
    if (result.approval_params or {}).get("plan_approval") != state.multirepo_plan_hash:
        problems.append("la aprobación no corresponde al plan multirrepositorio fijado")
    if evidence is None or evidence.inputs_hash != state.multirepo_plan_hash:
        problems.append("la evidencia de trazabilidad no corresponde al plan multirrepositorio fijado")
    return problems


def qa_problems(store: FileStateStore, state: RunState, result: StepResult | None = None) -> list[str]:
    if state.repositories is None:
        return []
    from . import qa

    history_problems = _qa_history_problems(store, state)
    step = state.current_state
    if step.startswith(("INIT.", "DEV.")):
        return history_problems
    executed = any(item.get("id") == "QA.EXECUTE" for item in state.completed_steps)
    if step not in ("QA.PLAN", "QA.GENERATE", "QA.EXECUTE") and not executed:
        return history_problems
    try:
        directory = store._dir(state.run_id) / "qa"
        matrix = qa.read_json(directory / "traceability-matrix.json", "matriz QA")
        plan = load_plan(store, state)
        criteria = sorted({str(ac) for change in plan["changes"] for ac in change["acceptance_criteria"]})
        problems = (history_problems + qa.validate_matrix(matrix, criteria, {})
                    + qa.run_plan_binding_problems(store, state, matrix))
        matrix_hash = qa.digest(matrix)
        evidence = {item.gate_id: item for item in result.evidence} if result is not None else {}
        if step == "QA.PLAN":
            if "qa_plan" not in evidence or evidence["qa_plan"].inputs_hash != matrix_hash:
                problems.append("qa_plan no corresponde a la matriz QA registrada")
            return problems
        if (state.gates.get("qa_plan") or {}).get("inputs_hash") != matrix_hash:
            problems.append("la matriz QA cambió después de aprobarse el plan")
        if step == "QA.GENERATE":
            if "qa_cases" not in evidence or evidence["qa_cases"].inputs_hash != matrix_hash:
                problems.append("qa_cases no corresponde a la matriz QA registrada")
            return problems
        if (state.gates.get("qa_cases") or {}).get("inputs_hash") != matrix_hash:
            problems.append("la matriz QA cambió después de validar los casos")
        report = qa.read_json(directory / "execution-report.json", "informe QA")
        if not isinstance(report, dict):
            raise ValidationError(["el informe QA debe ser un objeto"])
        expected = (evidence["qa_execution"].inputs_hash if step == "QA.EXECUTE" and "qa_execution" in evidence
                    else (state.gates.get("qa_execution") or {}).get("inputs_hash"))
        if qa.digest(report) != expected:
            problems.append("qa_execution no corresponde al informe QA registrado")
        if report.get("build_sha") != combined_tree_hash(store, state):
            problems.append("los repositorios cambiaron después de ejecutar QA")
        problems.extend(qa.validate_report(report, matrix, directory))
        problems.extend(f"QA: {failure}" for failure in qa.blocking_failures(report))
        return problems
    except (OSError, KeyError, TypeError, ValidationError, PolicyViolation) as exc:
        return history_problems + [f"no se puede verificar QA multirrepositorio: {exc}"]
