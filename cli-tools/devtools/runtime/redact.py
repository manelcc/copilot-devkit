from __future__ import annotations

import math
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
            + r"[A-Za-z0-9_.-]*[\"']?\s*[:=](?![=>~])\s*([\"']?)([^\s\"',;]{6,})"
        ),
        2,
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


_CODE_EXTENSIONS = frozenset({
    ".py", ".kt", ".kts", ".java", ".swift", ".ts", ".tsx", ".js", ".jsx", ".go", ".rb", ".cs", ".php",
    ".scala", ".dart", ".rs", ".c", ".cc", ".cpp", ".h", ".m", ".mm",
})
_TEST_PATH_RE = re.compile(
    r"(?i)(?:^|/)(?:tests?|__tests__|fixtures?|mocks?|testdata|androidTest|iosTests)/"
    r"|(?:\.(?:spec|test)\.[a-z]+$)|(?:Tests?\.(?:kt|java|swift|py)$)|(?:^|/)test_[^/]*\.py$"
)
_KEY_SUFFIX_RE = re.compile(
    r"(?i:[_.-](?:ref|env|file|path|url|uri|name|id|type|label|hint|regex|pattern|length|min|max|alias|field|"
    r"header|param|endpoint|expiry|ttl|timeout|expires?|count|policy|prefix|suffix|key_?name))$"
    r"|[a-z0-9](?:Ref|Env|File|Path|Url|Uri|Name|Id|Type|Label|Hint|Regex|Pattern|Length|Min|Max|Alias|Field|"
    r"Header|Param|Endpoint|Expiry|Ttl|Timeout|Count|Policy|Prefix|Suffix)$"
)
_FAKE_VALUE_RE = re.compile(
    r"(?i)changeme|change[_-]?me|example|dummy|sample|placeholder|redacted|your[_-]?|xxxx|\*{4,}|"
    r"^(?:null|none|nil|true|false|undefined|test|fake|mock|secret|password)\d*$"
)
_EXPRESSION_CHARS_RE = re.compile(r"[(){}\[\]<>$\\]|::|->")
_REFERENCE_RE = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_-]+$")
_RESOURCE_KEY_RE = re.compile(r"^[a-z]+(?:[_-][a-z]+)+$")
_MIN_SECRET_LENGTH = 8
_MIN_ENTROPY = 2.5


def _is_placeholder(value: str) -> bool:
    return bool(_PLACEHOLDER_RE.match(value))


def _entropy(value: str) -> float:
    counts = {c: value.count(c) for c in set(value)}
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def _char_classes(value: str) -> int:
    return sum(bool(re.search(p, value)) for p in (r"[A-Za-z]", r"\d", r"[^A-Za-z0-9]"))


def _is_credential_literal(key: str, value: str, quoted: bool, code_file: bool) -> bool:
    """Un literal asignado a una clave sensible solo es secreto si parece un valor, no código ni metadato."""
    if code_file and not quoted:
        return False  # en código, sin comillas es una expresión o referencia
    if _KEY_SUFFIX_RE.search(key) or _is_placeholder(value) or _FAKE_VALUE_RE.search(value):
        return False
    if len(value) < _MIN_SECRET_LENGTH or _EXPRESSION_CHARS_RE.search(value):
        return False
    if _IDENTIFIER_RE.match(value) or _REFERENCE_RE.match(value) or _RESOURCE_KEY_RE.match(value):
        return False
    if value.startswith(("/", "./", "../", "@", "http://", "https://")):
        return False
    return _char_classes(value) >= 2 and _entropy(value) >= _MIN_ENTROPY


def _looks_like_secret(kind: str, match: re.Match[str], group: int | None, code_file: bool = False) -> bool:
    if kind != "credential_assignment":
        return True
    key = re.match(r"[A-Za-z0-9_.-]*", match.group(0)).group(0)
    return _is_credential_literal(key, match.group(2), bool(match.group(1)), code_file)


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def find_secrets(text: str, filename: str | None = None) -> list[SecretFinding]:
    """`filename` afina la heurística genérica: en código solo cuentan literales con comillas y en tests se omite."""
    found: dict[tuple[str, int], SecretFinding] = {}
    code_file = bool(filename) and Path(filename).suffix.lower() in _CODE_EXTENSIONS
    is_test = bool(filename) and bool(_TEST_PATH_RE.search(filename.replace(os.sep, "/")))
    for kind, pattern, group in _PATTERNS:
        if kind == "credential_assignment" and is_test:
            continue
        for match in pattern.finditer(text):
            if not _looks_like_secret(kind, match, group, code_file):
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
            if not _looks_like_secret(kind, match, group):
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


def scan_file(path: Path, rel: str | None = None) -> list[SecretFinding] | None:
    """None si no se pudo analizar (binario, demasiado grande o ilegible). `rel` es la ruta relativa al repo."""
    try:
        if path.stat().st_size > MAX_SCAN_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data:
        return None
    text = data.decode("utf-8", errors="replace")
    findings = find_secrets(text, rel or path.name)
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
        result = scan_file(path, rel)
        if result is None:
            skipped.append(rel)
            continue
        scanned += 1
        findings.extend((rel, finding) for finding in result)
    return ScanReport(scanned, skipped, findings)
