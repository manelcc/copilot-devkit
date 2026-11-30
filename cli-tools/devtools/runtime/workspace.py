from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

from devtools.runtime.errors import PolicyViolation
from devtools.runtime.models import RUN_ID_RE


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def _run_git_bytes(cwd: Path, *args: str) -> bytes:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=False)
    if done.returncode != 0:
        error = done.stderr.decode(errors="replace").strip()[:200]
        raise PolicyViolation(f"git {args[0]} falló: {error}")
    return done.stdout


def run_git(cwd: Path, *args: str) -> str:
    done = _git(cwd, *args)
    if done.returncode != 0:
        raise PolicyViolation(f"git {args[0]} falló: {done.stderr.strip()[:200]}")
    return done.stdout


def run_git_paths_z(cwd: Path, *args: str) -> list[str]:
    """Lee una lista de rutas Git; el llamador debe incluir -z, no usar con registros estructurados."""
    output = _run_git_bytes(cwd, *args)
    if output and not output.endswith(b"\0"):
        raise PolicyViolation("la salida git no contiene rutas terminadas en NUL")
    return [os.fsdecode(name) for name in output.split(b"\0") if name]


def _git_root(cwd: Path) -> Path:
    output = _run_git_bytes(cwd, "rev-parse", "--show-toplevel")
    root = output[:-1] if output.endswith(b"\n") else output
    return Path(os.fsdecode(root)).resolve()


def _diff_pathspec(repo_root: Path, base: str, name: str) -> str:
    """Los nombres reales son literales; se conservan los glob del plan que no son rutas existentes."""
    literal = f":(literal){name}"
    if name.startswith(":") or not any(char in name for char in "*?[") or os.path.lexists(repo_root / name):
        return literal
    if run_git_paths_z(repo_root, "ls-files", "-z", "--", literal):
        return literal
    if run_git_paths_z(repo_root, "diff", "--name-only", "--no-renames", "-z", base, "--", literal):
        return literal
    return name


class Workspace:
    """Worktree git aislado por run (`WorkspacePort`): los cambios no tocan el árbol principal."""

    def __init__(self, project_dir: Path, run_id: str) -> None:
        if not RUN_ID_RE.match(run_id):
            raise PolicyViolation(f"run_id no válido: {run_id!r}")
        self.root = Path(project_dir).resolve()
        self.run_id = run_id
        self.path = self.root / ".devkit" / "runs" / run_id / "worktree"
        self.branch = f"devkit/{run_id}"

    def exists(self) -> bool:
        return self.path.is_dir() and (self.path / ".git").exists()

    def create(self, base_ref: str = "HEAD") -> dict[str, str]:
        if self.exists():
            raise PolicyViolation(f"ya existe el worktree del run en {self.path.relative_to(self.root)}")
        base = run_git(self.root, "rev-parse", "--verify", f"{base_ref}^{{commit}}").strip()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        run_git(self.root, "worktree", "add", "-q", "-b", self.branch, str(self.path), base)
        return {"path": str(self.path), "branch": self.branch, "base_sha": base}

    def remove(self) -> dict[str, bool]:
        """Limpieza idempotente: borra el worktree y su rama temporal; no toca ninguna otra rama."""
        removed_tree = removed_branch = False
        if self.path.exists():
            done = _git(self.root, "worktree", "remove", "--force", str(self.path))
            removed_tree = done.returncode == 0
        _git(self.root, "worktree", "prune")
        if _git(self.root, "rev-parse", "--verify", "-q", f"refs/heads/{self.branch}").returncode == 0:
            removed_branch = _git(self.root, "branch", "-D", self.branch).returncode == 0
        return {"worktree_removed": removed_tree, "branch_removed": removed_branch}

    def status(self) -> dict[str, object]:
        if not self.exists():
            return {"exists": False}
        head = run_git(self.path, "rev-parse", "HEAD").strip()
        dirty = bool(run_git(self.path, "status", "--porcelain").strip())
        return {"exists": True, "path": str(self.path), "branch": self.branch, "head_sha": head, "dirty": dirty}

    def checkpoint_commit(self, message: str) -> str:
        """Confirma el estado actual del worktree en su rama temporal (no en la rama de feature)."""
        run_git(self.path, "add", "-A")
        name = _git(self.path, "config", "user.name").stdout.strip()
        email = _git(self.path, "config", "user.email").stdout.strip()
        ident = () if name and email else ("-c", "user.name=devtools", "-c", "user.email=devtools@localhost")
        _git(self.path, *ident, "commit", "-q", "--allow-empty", "-m", message)
        return run_git(self.path, "rev-parse", "HEAD").strip()


def diff_hash(
    cwd: Path,
    base: str,
    files: list[str] | None = None,
    external_root: Path | None = None,
) -> str:
    """Hash estable del diff Git y del contenido de ficheros planificados fuera del repo."""
    cwd = Path(cwd).resolve()
    external_root = Path(external_root or cwd).resolve()
    repo_root = _git_root(cwd)
    repo_files: list[str] = []
    external_files: list[tuple[str, Path]] = []
    for name in files or []:
        path = (cwd / name).resolve()
        try:
            relative_path = path.relative_to(repo_root)
        except ValueError:
            external_path = (external_root / name).resolve() if not Path(name).is_absolute() else path
            external_files.append((name, external_path))
        else:
            repo_files.append(relative_path.as_posix())

    spec = ["--", *(_diff_pathspec(repo_root, base, name) for name in repo_files)] if files else []
    digest = hashlib.sha256()
    digest.update(_run_git_bytes(repo_root, "diff", "--no-color", base, *spec))
    untracked = run_git_paths_z(repo_root, "ls-files", "--others", "--exclude-standard", "-z", *spec)
    for name in sorted(n for n in untracked if not n.startswith(".devkit/")):
        digest.update(b"\0" + os.fsencode(name) + b"\0")
        try:
            digest.update((repo_root / name).read_bytes())
        except OSError as exc:
            raise PolicyViolation(f"no se pudo leer el fichero sin seguimiento {name!r}: {exc}") from exc

    for name, path in sorted(external_files):
        if not path.is_file():
            raise PolicyViolation(f"el fichero planificado fuera del repositorio no existe o no es un fichero: {name!r}")
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise PolicyViolation(f"no se pudo leer el fichero planificado {name!r}: {exc}") from exc
        digest.update(f"\0external\0{name}\0".encode())
        digest.update(content)

    return "sha256:" + digest.hexdigest()
