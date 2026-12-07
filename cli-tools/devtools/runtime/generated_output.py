"""Limpieza optativa y limitada de un fichero generado durante un gate."""
from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .errors import PolicyViolation, ValidationError
from .workspace import run_git_paths_z


def _parts(relative: str) -> tuple[str, ...]:
    parts = relative.split("/")
    if (not relative or relative.startswith("/") or "\\" in relative or "\x00" in relative
            or any(part in ("", ".", "..") or part.casefold() in (".git", ".devkit") for part in parts)):
        raise ValidationError(["--cleanup-generated-file requiere una ruta relativa segura fuera de .git y .devkit"])
    return tuple(parts)


@contextmanager
def _parent(root: Path, parts: tuple[str, ...]) -> Iterator[int | None]:
    if (not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY")
            or os.open not in os.supports_dir_fd or os.stat not in os.supports_dir_fd
            or os.stat not in os.supports_follow_symlinks
            or os.unlink not in os.supports_dir_fd):
        raise PolicyViolation("la plataforma no permite comprobar la ruta sin seguir enlaces")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptors: list[int] = []
    try:
        try:
            current = os.open(root, flags)
            descriptors.append(current)
            for part in parts[:-1]:
                current = os.open(part, flags, dir_fd=current)
                descriptors.append(current)
        except FileNotFoundError:
            yield None
            return
        except OSError as exc:
            raise PolicyViolation(f"la ruta de salida atraviesa un enlace o un directorio inaccesible: {exc}") from exc
        yield current
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _entry(parent: int, name: str) -> os.stat_result | None:
    try:
        return os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PolicyViolation(f"no se pudo inspeccionar la salida temporal: {exc}") from exc


def validate(checkout: Path, base: str, relative: str) -> None:
    parts = _parts(relative)
    with _parent(checkout, parts) as parent:
        if parent is not None and _entry(parent, parts[-1]) is not None:
            raise PolicyViolation(f"la salida temporal ya existía antes del gate: {relative}")
    literal = f":(literal){relative}"
    if (run_git_paths_z(checkout, "ls-files", "-z", "--", literal)
            or run_git_paths_z(checkout, "ls-tree", "-r", "-z", "--name-only", base, "--", literal)):
        raise PolicyViolation(f"la salida temporal está versionada o existía en la base: {relative}")


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def cleanup(checkout: Path, relative: str) -> dict[str, str | None]:
    parts = _parts(relative)
    with _parent(checkout, parts) as parent:
        entry = _entry(parent, parts[-1]) if parent is not None else None
        if entry is None:
            return {"path": relative, "action": "not_present", "sha256": None}
        if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
            raise PolicyViolation(f"la salida temporal no es un fichero regular sin enlaces: {relative}")
        try:
            descriptor = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            try:
                opened = os.fstat(descriptor)
                if _identity(entry) != _identity(opened):
                    raise PolicyViolation(f"la salida temporal cambió antes de leerse: {relative}")
                digest = hashlib.sha256()
                for chunk in iter(lambda: os.read(descriptor, 1024 * 1024), b""):
                    digest.update(chunk)
                after = os.fstat(descriptor)
                current = _entry(parent, parts[-1])
                if current is None or _identity(opened) != _identity(after) or _identity(after) != _identity(current):
                    raise PolicyViolation(f"la salida temporal cambió durante la lectura: {relative}")
                os.unlink(parts[-1], dir_fd=parent)
            finally:
                os.close(descriptor)
        except OSError as exc:
            raise PolicyViolation(f"no se pudo retirar la salida temporal {relative}: {exc}") from exc
    return {"path": relative, "action": "removed", "sha256": f"sha256:{digest.hexdigest()}"}
