from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_SCAN_BYTES = 1_000_000

_KEYWORDS = r"(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)"

# (tipo, regex, grupo a ocultar; None = coincidencia completa)
_PATTERNS: list[tuple[str, re.Pattern[str], int | None]] = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL), None),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), None),
    ("gitlab_token", re.compile(r"\bglpat-[0-9A-Za-z_\-]{20,}"), None),
    ("github_token", re.compile(r"\bgh[pousr]_[0-9A-Za-z]{36,}"), None),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}"), None),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), None),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), None),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=-]{20,})"), 1),
    ("url_credentials", re.compile(r"://[^/\s:@]+:([^/\s@]{3,})@"), 1),
    (
        "credential_assignment",
        re.compile(
            r"(?i)(?<![A-Za-z0-9_./@-])[A-Za-z0-9_.-]*"
            + _KEYWORDS
            + r"[A-Za-z0-9_.-]*[\"']?\s*[:=]\s*[\"']?([^\s\"',;]{6,})"
        ),
        1,
    ),
]

_PLACEHOLDER_RE = re.compile(r"^(?:[A-Z][A-Z0-9]*_[A-Z0-9_]+|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|<[^>]*>|\{\{.*\}\}|\[REDACTED.*)$")
_PACKAGE_LOCK_VERSION_LINE_RE = re.compile(
    r'^\s*"[^"]+"\s*:\s*"[~^]?v?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?"\s*,?\s*$'
)


@dataclass(frozen=True)
class SecretFinding:
    kind: str
    line: int


def _is_placeholder(value: str) -> bool:
    return bool(_PLACEHOLDER_RE.match(value))


def _looks_like_secret(kind: str, value: str) -> bool:
    if kind != "credential_assignment":
        return True
    if _is_placeholder(value):
        return False
    # Un identificador alfabético corto ("String", "password") suele ser un tipo o un nombre, no un secreto.
    return len(value) >= 16 or bool(re.search(r"[^A-Za-z]", value))


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def find_secrets(text: str) -> list[SecretFinding]:
    found: dict[tuple[str, int], SecretFinding] = {}
    for kind, pattern, group in _PATTERNS:
        for match in pattern.finditer(text):
            if kind == "credential_assignment" and re.match(
                r"(?i)[A-Za-z0-9_.-]*token_env_file\s*[:=]", match.group(0)
            ):
                continue
            value = match.group(group) if group else match.group(0)
            if not _looks_like_secret(kind, value):
                continue
            line = _line_of(text, match.start(group) if group else match.start())
            found[(kind, line)] = SecretFinding(kind, line)
    return sorted(found.values(), key=lambda f: (f.line, f.kind))


def redact(text: str) -> tuple[str, int]:
    """Sustituye los secretos por `[REDACTED:<tipo>]`. Devuelve el texto y cuántos ocultó."""
    count = 0
    for kind, pattern, group in _PATTERNS:
        def replace(match: re.Match[str], kind: str = kind, group: int | None = group) -> str:
            nonlocal count
            if kind == "credential_assignment" and re.match(
                r"(?i)[A-Za-z0-9_.-]*token_env_file\s*[:=]", match.group(0)
            ):
                return match.group(0)
            value = match.group(group) if group else match.group(0)
            if not _looks_like_secret(kind, value):
                return match.group(0)
            count += 1
            label = f"[REDACTED:{kind}]"
            if group is None:
                return label
            start, end = match.span(group)
            offset = match.start()
            whole = match.group(0)
            return whole[: start - offset] + label + whole[end - offset:]

        text = pattern.sub(replace, text)
    return text, count


def redact_json(value: Any) -> tuple[Any, int]:
    """Aplica `redact` a todas las cadenas de una estructura JSON (valores, no claves)."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        total = 0
        items = []
        for item in value:
            clean, n = redact_json(item)
            items.append(clean)
            total += n
        return items, total
    if isinstance(value, dict):
        total = 0
        result: dict[Any, Any] = {}
        for key, item in value.items():
            clean, n = redact_json(item)
            result[key] = clean
            total += n
        return result, total
    return value, 0


@dataclass(frozen=True)
class ScanReport:
    scanned: int
    skipped: list[str]
    findings: list[tuple[str, SecretFinding]]


def scan_file(path: Path) -> list[SecretFinding] | None:
    """None si no se pudo analizar (binario, demasiado grande o ilegible)."""
    try:
        if path.stat().st_size > MAX_SCAN_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data:
        return None
    text = data.decode("utf-8", errors="replace")
    findings = find_secrets(text)
    if path.name == "package-lock.json":
        dependency_lines = {
            number
            for number, line in enumerate(text.splitlines(), start=1)
            if _PACKAGE_LOCK_VERSION_LINE_RE.fullmatch(line)
        }
        findings = [finding for finding in findings if finding.line not in dependency_lines]
    return findings


def scan_paths(root: Path, rel_paths: list[str]) -> ScanReport:
    scanned = 0
    skipped: list[str] = []
    findings: list[tuple[str, SecretFinding]] = []
    for rel in sorted(set(rel_paths)):
        path = Path(root) / rel
        if not path.is_file() or os.path.islink(path):
            continue
        result = scan_file(path)
        if result is None:
            skipped.append(rel)
            continue
        scanned += 1
        findings.extend((rel, finding) for finding in result)
    return ScanReport(scanned, skipped, findings)
