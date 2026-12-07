from __future__ import annotations

import re
import subprocess
from pathlib import Path

_SHA_RE = re.compile(r"^[0-9a-f]{7,64}$")


class GitPort:
    """Acceso de solo lectura a git para reconciliar el estado con el repositorio."""

    def __init__(self, cwd: Path) -> None:
        self.cwd = Path(cwd)

    def _run(self, *args: str) -> subprocess.CompletedProcess[str] | None:
        try:
            return subprocess.run(["git", *args], cwd=self.cwd, capture_output=True, text=True, check=False)
        except OSError:
            return None

    def _out(self, *args: str) -> str | None:
        done = self._run(*args)
        return done.stdout.strip() if done is not None and done.returncode == 0 else None

    def _ok(self, *args: str) -> bool:
        done = self._run(*args)
        return done is not None and done.returncode == 0

    def available(self) -> bool:
        return self._out("rev-parse", "--is-inside-work-tree") == "true"

    def head(self) -> str | None:
        return self._out("rev-parse", "--verify", "-q", "HEAD")

    def branch(self) -> str | None:
        return self._out("symbolic-ref", "--short", "-q", "HEAD")

    def branch_exists(self, name: str) -> bool:
        return bool(name) and self._ok("show-ref", "--verify", "--quiet", f"refs/heads/{name}")

    def is_dirty(self) -> bool:
        # El estado del propio runtime (.devkit/) no cuenta como cambio de trabajo.
        return bool(self._out("status", "--porcelain", "--", ".", ":(exclude).devkit"))

    def commit_exists(self, sha: str) -> bool:
        return bool(_SHA_RE.match(sha)) and self._ok("cat-file", "-e", f"{sha}^{{commit}}")

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        if not (_SHA_RE.match(ancestor) and _SHA_RE.match(descendant)):
            return False
        return self._ok("merge-base", "--is-ancestor", ancestor, descendant)

    def count_between(self, base: str, tip: str) -> int:
        if not (_SHA_RE.match(base) and _SHA_RE.match(tip)):
            return 0
        out = self._out("rev-list", "--count", f"{base}..{tip}")
        return int(out) if out and out.isdigit() else 0
