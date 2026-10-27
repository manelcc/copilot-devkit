from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import click

MANIFEST_FILE = "devtools.manifest.json"
LOCK_FILE = "devtools.lock.json"
GIT_CACHE_DIR = Path.home() / ".cache" / "devtools" / "sources"
DEFAULT_SKILLS = ("devkit-clean-code-guardian", "devkit-clean-architecture-quality")


def _git(*args: str, cwd: Path | None = None) -> None:
    try:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:
        raise click.ClickException(f"git {' '.join(args)} falló: {exc.stderr.strip()}") from exc


def _locate_manifest(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    preferred = Path(".devkit") / MANIFEST_FILE
    legacy = Path(MANIFEST_FILE)
    if not preferred.exists() and legacy.exists():
        return legacy
    return preferred


def _default_source_path() -> Path:
    """DEVKIT_SOURCE env var, or the repo that contains this CLI (editable install)."""
    env = os.environ.get("DEVKIT_SOURCE")
    candidate = Path(env) if env else Path(__file__).resolve().parents[3]
    if not (candidate / "skills").is_dir():
        raise click.ClickException(
            f"No se pudo determinar el origen de DEVKIT ('{candidate}'). "
            "Define DEVKIT_SOURCE con la ruta del repo o crea el manifest a mano."
        )
    return candidate


def _create_default_manifest(manifest_file: Path) -> None:
    manifest = {
        "source": {"type": "local", "path": str(_default_source_path())},
        "sync": {"destination_base": ".github"},
        "artifacts": [
            {
                "type": "skills",
                "namespace": "global",
                "destination": "skills",
                "items": list(DEFAULT_SKILLS),
            }
        ],
    }
    manifest_file.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    click.echo(f"  [INIT] '{manifest_file}' no existía: creado con las skills por defecto")


def _resolve_git_source(source_cfg: dict) -> Path:
    """Clone/update the source repo into a local cache and return its path."""
    url = source_cfg.get("url", "")
    ref = source_cfg.get("ref", "main")
    if not url or url.startswith("-") or ref.startswith("-"):
        raise click.ClickException("source.url/source.ref inválidos para type='git'.")

    cache = GIT_CACHE_DIR / hashlib.sha256(url.encode()).hexdigest()[:12]
    if not (cache / ".git").is_dir():
        cache.parent.mkdir(parents=True, exist_ok=True)
        _git("clone", "--depth", "1", "--no-checkout", "--", url, str(cache))
    _git("fetch", "--depth", "1", "origin", ref, cwd=cache)
    _git("checkout", "--force", "FETCH_HEAD", cwd=cache)

    subpath = source_cfg.get("path", "")
    return cache / subpath if subpath else cache


# ---------------------------------------------------------------------------
# Incompatibility detection (US-086)
# ---------------------------------------------------------------------------

def _build_manifest_keys(manifest: dict) -> set[str]:
    """Return the set of artifact keys declared in the manifest."""
    keys: set[str] = set()
    for artifact in manifest.get("artifacts", []):
        artifact_type = artifact.get("type", "skills")
        namespace = artifact.get("namespace", "")
        for item in artifact.get("items", []):
            key = f"{artifact_type}/{namespace}/{item}".strip("/").replace("//", "/")
            keys.add(key)
    return keys


def _check_incompatibilities(
    manifest: dict, source_base: Path, lock_data: dict
) -> list[str]:
    """
    Return a list of incompatibility messages.
    Checks:
      1. Missing 'requires' dependencies — an artifact needs another not in the manifest.
      2. Orphaned lock entries — artifacts in the lock that were removed from the manifest.
      3. Invalid source paths — items declared in the manifest that don't exist in source.
    """
    issues: list[str] = []
    manifest_keys = _build_manifest_keys(manifest)

    for artifact in manifest.get("artifacts", []):
        artifact_type = artifact.get("type", "skills")
        namespace = artifact.get("namespace", "")
        base = (
            source_base / artifact_type / namespace
            if namespace
            else source_base / artifact_type
        )

        for item in artifact.get("items", []):
            # 1. Check requires dependencies
            for req in artifact.get("requires", []):
                if req not in manifest_keys:
                    issues.append(
                        f"'{item}' requiere '{req}' pero ese artefacto no está en el manifest"
                    )

            # 2. Validate source path exists
            source_path = base / item
            if not source_path.exists():
                issues.append(
                    f"'{item}' (type={artifact_type}, namespace={namespace or '—'}) "
                    f"no existe en source: '{source_path}'"
                )

    # 3. Orphaned lock entries
    lock_artifacts: list[dict] = lock_data.get("artifacts", [])
    for entry in lock_artifacts:
        key = entry.get("artifact", "")
        if key and key not in manifest_keys:
            issues.append(
                f"Artefacto '{key}' está en el lock pero ya no aparece en el manifest "
                f"(puede haber sido eliminado; usa --force para limpiar el lock)"
            )

    return issues


def _sha256(path: Path) -> str:
    """Return first 8 chars of SHA-256 for a file or a directory tree."""
    h = hashlib.sha256()
    if path.is_file():
        h.update(path.read_bytes())
    elif path.is_dir():
        for f in sorted(path.rglob("*")):
            if f.is_file():
                h.update(f.read_bytes())
    return h.hexdigest()[:8]


def _load_manifest(manifest_file: Path) -> dict:
    try:
        return json.loads(manifest_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise click.ClickException(
            f"JSON inválido en '{manifest_file}': {exc}"
        ) from exc


def _load_lock(lock_path: Path) -> dict:
    if not lock_path.exists():
        return {}
    try:
        return json.loads(lock_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _save_lock(lock_path: Path, lock_data: dict) -> None:
    lock_path.write_text(
        json.dumps(lock_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _resolve_items(source_base: Path, artifact: dict) -> list[tuple[str, Path]]:
    """Return (item_name, abs_source_path) for each item in an artifact entry."""
    artifact_type = artifact.get("type", "skills")
    namespace = artifact.get("namespace", "")
    base = source_base / artifact_type / namespace if namespace else source_base / artifact_type
    return [(item, base / item) for item in artifact.get("items", [])]


def _discover_new_items(manifest: dict, source_base: Path) -> list[tuple[dict, list[str]]]:
    """Artefactos del origen, en los namespaces ya declarados, que el manifest aún no lista."""
    found: list[tuple[dict, list[str]]] = []
    for artifact in manifest.get("artifacts", []):
        artifact_type = artifact.get("type", "skills")
        namespace = artifact.get("namespace", "")
        base = source_base / artifact_type / namespace if namespace else source_base / artifact_type
        if not base.is_dir():
            continue
        if artifact_type == "skills":
            available = [p.name for p in base.iterdir() if (p / "SKILL.md").is_file()]
        elif artifact_type == "agents":
            available = [p.name for p in base.iterdir() if p.is_file() and p.name.endswith(".agent.md")]
        elif artifact_type == "instructions":
            available = [p.name for p in base.iterdir() if p.is_file() and p.name.endswith(".instructions.md")]
        else:
            continue
        known = set(artifact.get("items", []))
        new = sorted(n for n in available if n not in known and not n.startswith("_"))
        if new:
            found.append((artifact, new))
    return found


@click.command()
@click.option(
    "--manifest",
    "manifest_path",
    default=None,
    help=(
        "Ruta al devtools.manifest.json. Por defecto: .devkit/devtools.manifest.json, "
        "o el de la raíz si ya existe."
    ),
)
@click.option("--dry-run", is_flag=True, help="Muestra qué se copiaría sin aplicar cambios.")
@click.option("--force", is_flag=True, help="Sobreescribe cambios locales sin preguntar.")
@click.option(
    "--add-new",
    is_flag=True,
    help="Añade al manifest los artefactos nuevos del origen (en los namespaces ya declarados).",
)
def sync(manifest_path: str | None, dry_run: bool, force: bool, add_new: bool) -> None:
    """Importa artefactos desde DevTools-AI según devtools.manifest.json."""
    manifest_file = _locate_manifest(manifest_path)
    if not manifest_file.exists():
        manifest_file.parent.mkdir(parents=True, exist_ok=True)
        _create_default_manifest(manifest_file)

    manifest = _load_manifest(manifest_file)

    source_cfg = manifest.get("source", {})
    source_type = source_cfg.get("type")
    if source_type == "git":
        source_base = _resolve_git_source(source_cfg)
    elif source_type == "local":
        source_base = Path(source_cfg.get("path", ""))
    else:
        raise click.ClickException(
            "source.type debe ser 'local' o 'git'."
        )
    if not source_base.is_dir():
        raise click.ClickException(f"source.path no existe o no es un directorio: '{source_base}'")

    new_items = _discover_new_items(manifest, source_base)
    if new_items:
        listing = [f"{a.get('type', 'skills')}/{a.get('namespace', '')}/{n}".replace("//", "/")
                   for a, names in new_items for n in names]
        if add_new:
            for artifact, names in new_items:
                artifact["items"] = [*artifact.get("items", []), *names]
            verb = "se añadirían" if dry_run else "añadidos"
            click.echo(f"  [NEW] {len(listing)} artefacto(s) {verb} al manifest: {', '.join(listing)}")
            if not dry_run:
                manifest_file.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            click.echo(
                f"  [NEW] {len(listing)} artefacto(s) del origen no están en el manifest: {', '.join(listing)}\n"
                "        Ejecuta `devtools sync --add-new` para añadirlos."
            )

    sync_cfg = manifest.get("sync", {})
    destination_base = Path(sync_cfg.get("destination_base", ".github"))

    lock_path = manifest_file.parent / LOCK_FILE
    lock_data = _load_lock(lock_path)
    lock_index: dict[str, dict] = {
        a["artifact"]: a for a in lock_data.get("artifacts", [])
    }

    # --- Incompatibility check (US-086) ---
    incompatibilities = _check_incompatibilities(manifest, source_base, lock_data)
    if incompatibilities:
        if not force:
            msg_lines = "\n  ".join(incompatibilities)
            raise click.ClickException(
                f"Se detectaron {len(incompatibilities)} incompatibilidad(es). "
                f"Usa --force para continuar de todas formas:\n  {msg_lines}"
            )
        else:
            for issue in incompatibilities:
                click.echo(f"  [WARN] incompatibilidad (ignorada por --force): {issue}")

    newly_synced: list[dict] = []
    warnings: int = 0

    for artifact in manifest.get("artifacts", []):
        destination_rel = artifact.get("destination", "")
        dest_base = destination_base / destination_rel if destination_rel else destination_base

        for item_name, source_path in _resolve_items(source_base, artifact):
            artifact_type = artifact.get("type", "skills")
            namespace = artifact.get("namespace", "")
            artifact_key = f"{artifact_type}/{namespace}/{item_name}".strip("/").replace("//", "/")
            dest_path = dest_base / item_name

            if not source_path.exists():
                click.echo(f"  [WARN] '{source_path}' no encontrado en source — saltando")
                warnings += 1
                continue

            source_sha = _sha256(source_path)
            prev = lock_index.get(artifact_key)

            # Skip if nothing changed since last sync
            if prev and prev.get("source_sha") == source_sha and dest_path.exists() and not force:
                continue

            # Conflict: dest was modified locally after last sync
            if dest_path.exists() and not dry_run and not force and prev is not None:
                dest_sha = _sha256(dest_path)
                if dest_sha != prev.get("source_sha"):
                    answer = click.prompt(
                        f"  '{dest_path}' tiene cambios locales. ¿Sobrescribir? [y/N]",
                        default="N",
                    )
                    if answer.strip().lower() != "y":
                        click.echo(f"  [SKIP] Conservando '{dest_path}'")
                        continue

            if dest_path.is_symlink() and dest_path.resolve() == source_path.resolve():
                click.echo(f"  [OK] '{dest_path}' ya enlaza a la fuente (symlink): siempre actualizado")
                continue

            if dry_run:
                click.echo(f"  [DRY-RUN] Copiaría: '{source_path}' → '{dest_path}'")
            else:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                if dest_path.is_symlink():
                    dest_path.unlink()
                if source_path.is_dir():
                    if dest_path.exists():
                        shutil.rmtree(dest_path)
                    shutil.copytree(source_path, dest_path)
                else:
                    shutil.copy2(source_path, dest_path)
                click.echo(f"  [OK] {artifact_key} → '{dest_path}'")

            newly_synced.append({
                "artifact": artifact_key,
                "source_sha": source_sha,
                "destination": str(dest_path),
                "synced_at": datetime.now(timezone.utc).isoformat(),
            })

    if not newly_synced and not dry_run:
        if warnings == 0:
            click.echo("✓ Todo sincronizado, nada que hacer")
        return

    if not dry_run and newly_synced:
        updated_keys = {e["artifact"] for e in newly_synced}
        preserved = [a for a in lock_data.get("artifacts", []) if a["artifact"] not in updated_keys]
        new_lock = {
            "synced_at": datetime.now(timezone.utc).isoformat(),
            "artifacts": preserved + newly_synced,
        }
        _save_lock(lock_path, new_lock)
        click.echo(
            f"\n✓ {len(newly_synced)} artefacto(s) sincronizado(s). Lock actualizado: '{lock_path}'"
        )
    elif dry_run:
        click.echo(f"\n[DRY-RUN] {len(newly_synced)} artefacto(s) se copiarían.")
