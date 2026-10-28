from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from devtools.runtime.errors import ValidationError
from devtools.runtime.scope import _diff_lines, _matches

SCHEMA_VERSION = 1
SEVERITIES = ("high", "medium", "low")
BLOCKING_SEVERITIES = ("high", "medium")
_LAYOUT_FILE = re.compile(r"(^|/)res/layout[^/]*/[^/]+\.xml$")
_TAG = re.compile(r"[A-Za-z_][\w.]*")


@dataclass(frozen=True)
class UiConventions:
    preferred_root: str | None = None
    discouraged: tuple[str, ...] = ()
    allow_in: tuple[str, ...] = ()
    widget_map: tuple[tuple[str, str], ...] = ()
    severity: str = "high"
    skill: str | None = None


def _string_list(value: Any, where: str, problems: list[str]) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        problems.append(f"{where}: lista de cadenas no vacías")
        return ()
    return tuple(v.strip() for v in value)


def parse_ui_conventions(data: Any) -> UiConventions | None:
    """`conventions.android.ui` de project.yaml; None si no se declara."""
    section = (((data or {}).get("conventions") or {}).get("android") or {}).get("ui") if isinstance(data, dict) else None
    if section is None:
        return None
    if not isinstance(section, dict):
        raise ValidationError(["conventions.android.ui: debe ser un mapa"])
    problems: list[str] = []
    layout = section.get("layout") or {}
    if not isinstance(layout, dict):
        problems.append("conventions.android.ui.layout: debe ser un mapa")
        layout = {}
    root = layout.get("preferred_root")
    if root is not None and not (isinstance(root, str) and _TAG.fullmatch(root)):
        problems.append("conventions.android.ui.layout.preferred_root: nombre de clase de vista")
        root = None
    discouraged = _string_list(layout.get("discouraged"), "conventions.android.ui.layout.discouraged", problems)
    allow_in = _string_list(layout.get("allow_in"), "conventions.android.ui.layout.allow_in", problems)
    widgets = section.get("widget_map") or {}
    pairs: list[tuple[str, str]] = []
    if not isinstance(widgets, dict):
        problems.append("conventions.android.ui.widget_map: debe ser un mapa Vista: Sustituto")
    else:
        for source, target in widgets.items():
            if isinstance(source, str) and isinstance(target, str) and _TAG.fullmatch(source) and _TAG.fullmatch(target):
                pairs.append((source, target))
            else:
                problems.append(f"conventions.android.ui.widget_map.{source}: nombres de clase de vista")
    severity = section.get("severity", "high")
    if severity not in SEVERITIES:
        problems.append(f"conventions.android.ui.severity: uno de {list(SEVERITIES)}")
    skill = section.get("skill")
    if skill is not None and not (isinstance(skill, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]*", skill)):
        problems.append("conventions.android.ui.skill: slug en kebab-case")
    if problems:
        raise ValidationError(problems)
    return UiConventions(root, discouraged, allow_in, tuple(pairs), severity, skill)


def load_ui_conventions(project_dir: Path) -> UiConventions | None:
    path = Path(project_dir) / ".devkit" / "project.yaml"
    if not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ValidationError([f"{path.name} no es YAML válido: {exc}"]) from exc
    return parse_ui_conventions(data)


def _open_tag(tag: str) -> re.Pattern[str]:
    return re.compile(rf"<{re.escape(tag)}(?=[\s/>]|$)")


def check_ui_conventions(cwd: Path, base: str, conventions: UiConventions) -> dict[str, Any]:
    """Revisa solo las líneas añadidas de res/layout*/**.xml; un fallo bloquea si la severidad es high o medium."""
    rules: list[tuple[re.Pattern[str], str, str]] = [
        (_open_tag(tag), f"layout/{tag}", f"{tag} desaconsejado" + (
            f"; usa {conventions.preferred_root}" if conventions.preferred_root else ""))
        for tag in conventions.discouraged
    ]
    rules += [(_open_tag(src), f"widget/{src}", f"usa {dst} en lugar de {src}") for src, dst in conventions.widget_map]
    findings: list[dict[str, Any]] = []
    for name, lines in sorted(_diff_lines(Path(cwd), base).items()):
        if not _LAYOUT_FILE.search(name) or _matches(name, conventions.allow_in):
            continue
        for number, text in lines["added"]:
            findings.extend({"file": name, "line": number, "rule": rule, "message": message,
                             "severity": conventions.severity.upper()}
                            for pattern, rule, message in rules if pattern.search(text))
    blocking = bool(findings) and conventions.severity in BLOCKING_SEVERITIES
    return {"schema_version": SCHEMA_VERSION, "findings": findings, "blocking": blocking, "passed": not blocking}
