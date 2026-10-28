from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from devtools.runtime.models import RUN_ID_RE
from devtools.runtime.errors import PolicyViolation



def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def run_git(cwd: Path, *args: str) -> str:
    done = _git(cwd, *args)
    if done.returncode != 0:
        raise PolicyViolation(f"git {args[0]} falló: {done.stderr.strip()[:200]}")
    return done.stdout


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


def diff_hash(cwd: Path, base: str, files: list[str] | None = None) -> str:
    """Hash estable del diff (incluye ficheros nuevos sin seguir) frente a `base`."""
    spec = ["--", *files] if files else []
    digest = hashlib.sha256()
    digest.update(run_git(cwd, "diff", "--no-color", base, *spec).encode())
    untracked = run_git(cwd, "ls-files", "--others", "--exclude-standard", *spec).splitlines()
    for name in sorted(n for n in untracked if not n.startswith(".devkit/")):
        digest.update(f"\0{name}\0".encode())
        try:
            digest.update((Path(cwd) / name).read_bytes())
        except OSError:
            continue
    return "sha256:" + digest.hexdigest()
