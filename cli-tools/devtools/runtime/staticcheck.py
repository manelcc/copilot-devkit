"""Análisis estático determinista de Clean Code y Clean Architecture sobre el diff del run.

`findings check` solo evalúa lo que el JSON declara; este módulo detecta por su cuenta y fusiona sus
hallazgos con los declarados para que un informe vacío no pueda ocultar infracciones reales.
"""
from __future__ import annotations

import ast
import hashlib
import re
import subprocess
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from devtools.runtime.findings import finding_key
from devtools.runtime.scope import _diff_lines, changed_files

MAX_FUNCTION_LINES = 20
MAX_PARAMS = 3
MAX_NESTING = 3
ALLOWED_NUMBERS = {"0", "1", "2", "-1"}

LANGUAGES = {".py": "PY", ".kt": "KT", ".kts": "KT", ".java": "JV", ".swift": "SW",
             ".ts": "TS", ".tsx": "TS", ".mts": "TS", ".cts": "TS"}
_LAYERS = ("domain", "application", "infrastructure", "entrypoint")
_LAYER_ALIASES = {"data": "infrastructure", "adapters": "infrastructure", "adapter": "infrastructure",
                  "presentation": "entrypoint", "api": "entrypoint", "ui": "entrypoint", "web": "entrypoint",
                  "controllers": "entrypoint", "routes": "entrypoint", "usecases": "application",
                  "usecase": "application", "services": "application", "model": "domain", "entities": "domain"}
_TS_LAYER_ALIASES = {"app": "entrypoint", "core": "infrastructure", "shared": "infrastructure",
                     "generated": "infrastructure", "environments": "infrastructure", "e2e": "entrypoint"}
# Capas que cada capa no puede importar (regla de dependencia).
_FORBIDDEN = {"domain": {"application", "infrastructure", "entrypoint"},
              "application": {"infrastructure", "entrypoint"},
              "infrastructure": {"entrypoint"}}
_FRAMEWORKS_IN_CORE = {
    "PY": ("fastapi", "flask", "django", "sqlalchemy", "requests", "httpx", "psycopg", "starlette"),
    "KT": ("io.ktor", "org.jetbrains.exposed", "android.", "androidx.", "org.springframework", "javax.persistence",
           "jakarta.persistence"),
    "JV": ("org.springframework", "android.", "androidx.", "javax.persistence", "jakarta.persistence"),
    "SW": ("SwiftUI", "UIKit", "CoreData", "Alamofire"),
    "TS": ("@angular/", "rxjs", "openapi-fetch", "express", "fastify", "node:"),
}
_CONTROL_RE = re.compile(r"\b(if|else|for|while|when|switch|guard|try|catch|do)\b")
_FUNC_RE = {
    "KT": re.compile(r"\bfun\s+(?:<[^>]*>\s*)?(?:[\w.]+\.)?(\w+)\s*\("),
    "SW": re.compile(r"\bfunc\s+(\w+)\s*(?:<[^>]*>)?\s*\("),
    "JV": re.compile(r"(?:^|\n)[ \t]*(?:(?:public|private|protected|static|final|synchronized|abstract|default)\s+)*"
                     r"[\w<>\[\],.? ]+?\s+(\w+)\s*\("),
    "TS": re.compile(
        r"(?:\bfunction\s+|(?:^|[;{}\n])\s*(?:(?:export|default|declare|async|public|private|protected|"
        r"static|override|readonly|function)\s+)*)(\w+)(?:\s*<[^>\n]*>)?\s*\("
    ),
}
_JAVA_NOT_METHODS = {"if", "for", "while", "switch", "catch", "return", "new", "else", "synchronized"}
_TS_NOT_FUNCTIONS = {"if", "for", "while", "switch", "catch", "return", "new", "else", "case"}
_CONST_LINE_RE = re.compile(
    r"\b(?:const\s+val|static\s+final|final\s+static)\b|"
    r"\b(?:const|val|let|var)\s+[A-Z][A-Z0-9_]*\b\s*[:=]"
)
_NUMBER_RE = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?[LlFfUu]*(?![\w.])")
_CODE_COMMENT_RE = re.compile(
    r"^\s*(?:#|//)\s*(?:def |class |import |from \S+ import |return\b|if .*[:{]$|for .*[:{]$|while .*[:{]$|"
    r"(?:val|var|let|fun|func)\s+\w+|\w+(?:\.\w+)*\(.*\)\s*;?$|\w+\s*=\s*\S.*)")
REQUIRED_REVIEW_CHECKS = {
    "clean_code": ("srp", "single_responsibility", "dry", "demeter", "catalog_rules"),
    "architecture": ("dependency_rule", "dependency_inversion", "layer_boundaries",
                      "framework_isolation", "cycles"),
}


def language_of(name: str) -> str | None:
    return LANGUAGES.get(Path(name).suffix.lower())


def _is_test(name: str) -> bool:
    lowered = name.lower()
    base = Path(lowered).name
    return (any(f"/{part}/" in f"/{lowered}" for part in
                ("test", "tests", "androidtest", "unittest", "e2e"))
            or base.startswith("test_")
            or base.endswith(("test.kt", "tests.swift", "test.java", "tests.kt", "_test.py",
                              ".spec.ts", ".spec.tsx", ".test.ts", ".test.tsx"))
            or base in {"setup-jest.ts", "playwright.config.ts"})


def _finding(source: str, name: str, line: int, rule: str, severity: str, message: str, tag: str,
             subject: str | None = None, metric: int | None = None) -> dict[str, Any]:
    identity = subject if subject is not None else message
    baseline_key = hashlib.sha256(f"{source}\0{name}\0{rule}\0{tag}\0{identity}".encode()).hexdigest()
    finding = {"id": finding_key(source, name, rule, message), "severity": severity, "status": "open", "file": name,
               "line": line, "rule": rule, "message": message, "origin": "analyzer", "tag": tag,
               "baseline_key": baseline_key}
    if metric is not None:
        finding["metric"] = metric
    return finding


def _touches(touched: set[int] | None, start: int, end: int) -> bool:
    return touched is None or any(start <= n <= end for n in touched)


def layer_of_path(name: str) -> str | None:
    lang = language_of(name)
    if lang == "TS" and Path(name).name == "main.ts":
        return "entrypoint"
    aliases = {**_LAYER_ALIASES, **(_TS_LAYER_ALIASES if lang == "TS" else {})}
    for part in reversed(Path(name).parts[:-1]):
        key = part.lower()
        key = aliases.get(key, key)
        if key in _LAYERS:
            return key
    return None


def _layer_of_import(module: str, lang: str) -> str | None:
    if lang == "TS" and (module.startswith(("@angular/", "rxjs"))):
        return None
    aliases = {**_LAYER_ALIASES, **(_TS_LAYER_ALIASES if lang == "TS" else {})}
    for part in re.split(r"[./]", module):
        key = aliases.get(part.lower(), part.lower())
        if key in _LAYERS:
            return key
    return None


# ------------------------------------------------------------------ Python

def _python_depth(node: ast.AST, depth: int = 0) -> int:
    best = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        nested = isinstance(child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith))
        best = max(best, _python_depth(child, depth + 1 if nested else depth))
    return best


def _python_magic(func: ast.AST) -> list[str]:
    found: list[str] = []
    defaults = {id(d) for a in (func.args.defaults, func.args.kw_defaults) for d in a if d is not None}  # type: ignore[attr-defined]
    for node in ast.walk(func):
        if isinstance(node, ast.Constant) and not isinstance(node.value, bool) and isinstance(node.value, (int, float)):
            if id(node) in defaults or str(node.value) in ALLOWED_NUMBERS:
                continue
            found.append(str(node.value))
    return found


def _python_clean_code(tree: ast.Module, name: str, touched: set[int] | None, test: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        end = node.end_lineno or node.lineno
        if not _touches(touched, node.lineno, end):
            continue
        length = end - node.lineno + 1
        if length > MAX_FUNCTION_LINES:
            out.append(_finding("clean_code", name, node.lineno, "CC-PY-002", "HIGH",
                                f"función {node.name} excede {MAX_FUNCTION_LINES} líneas ({length})", "function_length", node.name, length))
        if test:
            continue
        params = [a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
                  if a.arg not in ("self", "cls")]
        if len(params) > MAX_PARAMS:
            out.append(_finding("clean_code", name, node.lineno, "CC-PY-007", "MEDIUM",
                                f"función {node.name} tiene {len(params)} parámetros (máximo {MAX_PARAMS})", "params", node.name, len(params)))
        depth = _python_depth(node)
        if depth > MAX_NESTING:
            out.append(_finding("clean_code", name, node.lineno, "CC-PY-095", "MEDIUM",
                                f"función {node.name} anida {depth} niveles (máximo {MAX_NESTING})", "nesting", node.name, depth))
        magic = _python_magic(node)
        if magic:
            out.append(_finding("clean_code", name, node.lineno, "CC-PY-010", "MEDIUM",
                                f"función {node.name} usa números mágicos: {', '.join(sorted(set(magic))[:5])}",
                                "magic_numbers", node.name, len(set(magic))))
    return out


def _python_imports(tree: ast.Module) -> Iterable[tuple[int, str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.lineno, node.module


# ------------------------------------------------------------------ lenguajes con llaves

def _sanitize(text: str) -> str:
    """Sustituye comentarios y literales de cadena por espacios conservando saltos de línea."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        two = text[i:i + 2]
        if text.startswith('"""', i):
            end = text.find('"""', i + 3)
            end = n if end < 0 else end + 3
            out.append("".join(c if c == "\n" else " " for c in text[i:end]))
            i = end
        elif two == "//":
            end = text.find("\n", i)
            end = n if end < 0 else end
            out.append(" " * (end - i))
            i = end
        elif two == "/*":
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            out.append("".join(c if c == "\n" else " " for c in text[i:end]))
            i = end
        elif text[i] == '"':
            j = i + 1
            while j < n and text[j] not in '"\n':
                j += 2 if text[j] == "\\" else 1
            out.append('"' + " " * max(0, j - i - 1) + '"')
            i = min(j + 1, n)
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _match_close(text: str, open_index: int, open_char: str, close_char: str) -> int:
    depth = 0
    for i in range(open_index, len(text)):
        if text[i] == open_char:
            depth += 1
        elif text[i] == close_char:
            depth -= 1
            if depth == 0:
                return i
    return -1


def _count_params(signature: str) -> int:
    inner = signature.strip()
    if not inner:
        return 0
    depth, count = 0, 1
    for char in inner:
        if char in "<([{":
            depth += 1
        elif char in ">)]}":
            depth -= 1
        elif char == "," and depth == 0:
            count += 1
    return count


def _brace_nesting(body: str) -> int:
    stack: list[bool] = []
    best = 0
    statement_start = 0
    for i, char in enumerate(body):
        if char == "{":
            head = body[statement_start:i]
            stack.append(bool(_CONTROL_RE.search(head.split(";")[-1].split("\n")[-1] or head)))
            best = max(best, sum(stack))
            statement_start = i + 1
        elif char == "}":
            if stack:
                stack.pop()
            statement_start = i + 1
        elif char in ";\n":
            statement_start = i + 1
    return best


def _brace_functions(text: str, lang: str) -> list[dict[str, Any]]:
    functions: list[dict[str, Any]] = []
    for match in _FUNC_RE[lang].finditer(text):
        name = match.group(1)
        if ((lang == "JV" and name in _JAVA_NOT_METHODS)
                or (lang == "TS" and name in _TS_NOT_FUNCTIONS)):
            continue
        paren = match.end() - 1
        close = _match_close(text, paren, "(", ")")
        if close < 0:
            continue
        if lang == "TS":
            brace = re.match(r"\s*(?::\s*[^={;\n]+)?\s*\{", text[close + 1:])
        else:
            brace = re.match(r"\s*(?:->|:)?\s*[\w<>?,.\[\] ]*?\s*(?:throws\s+[\w., ]+)?\s*\{",
                             text[close + 1:])
        if not brace:
            continue
        open_index = close + brace.end()
        end = _match_close(text, open_index, "{", "}")
        if end < 0:
            continue
        start_line = text.count("\n", 0, match.start(1)) + 1
        functions.append({"name": name, "start": start_line, "end": text.count("\n", 0, end) + 1,
                          "params": _count_params(text[paren + 1:close]), "body": text[open_index:end + 1],
                          "body_line": text.count("\n", 0, open_index) + 1})
    return functions


def _brace_clean_code(raw: str, name: str, lang: str, touched: set[int] | None, test: bool) -> list[dict[str, Any]]:
    text = _sanitize(raw)
    out: list[dict[str, Any]] = []
    function_length_rule = {"KT": ("CC-KT-008", "LOW"), "JV": ("CC-JV-009", "LOW"),
                            "SW": ("CC-SW-008", "LOW"), "TS": ("CC-TS-002", "MEDIUM")}[lang]
    parameter_rule = {"KT": "CC-KT-011", "JV": "CC-JV-012", "SW": "CC-SW-011", "TS": "CC-TS-009"}[lang]
    nesting_rule = {"KT": "CC-KT-091", "JV": "CC-JV-053", "TS": "CC-TS-003"}.get(lang)
    magic_rule = {"KT": "CC-KT-010", "JV": "CC-JV-011", "SW": "CC-SW-010", "TS": "CC-TS-008"}[lang]
    for fn in _brace_functions(text, lang):
        if not _touches(touched, fn["start"], fn["end"]):
            continue
        length = fn["end"] - fn["start"] + 1
        if length > MAX_FUNCTION_LINES:
            out.append(_finding("clean_code", name, fn["start"], function_length_rule[0], function_length_rule[1],
                                f"función {fn['name']} excede {MAX_FUNCTION_LINES} líneas ({length})",
                                "function_length", fn["name"], length))
        if test:
            continue
        if fn["params"] > MAX_PARAMS:
            out.append(_finding("clean_code", name, fn["start"], parameter_rule, "MEDIUM",
                                f"función {fn['name']} tiene {fn['params']} parámetros (máximo {MAX_PARAMS})",
                                "params", fn["name"], fn["params"]))
        depth = _brace_nesting(fn["body"])
        if depth > MAX_NESTING and nesting_rule:
            out.append(_finding("clean_code", name, fn["start"], nesting_rule, "MEDIUM",
                                f"función {fn['name']} anida {depth} niveles (máximo {MAX_NESTING})",
                                "nesting", fn["name"], depth))
        numbers: set[str] = set()
        for offset, line in enumerate(fn["body"].splitlines()):
            if _CONST_LINE_RE.search(line):
                continue
            numbers.update(m.group(0) for m in _NUMBER_RE.finditer(line)
                           if m.group(0).rstrip("LlFfUu") not in ALLOWED_NUMBERS)
        if numbers:
            severity = "LOW" if lang == "TS" else "MEDIUM"
            out.append(_finding("clean_code", name, fn["start"], magic_rule, severity,
                                f"función {fn['name']} usa números mágicos: {', '.join(sorted(numbers)[:5])}",
                                "magic_numbers", fn["name"], len(numbers)))
    return out


def _brace_imports(raw: str, lang: str) -> Iterable[tuple[int, str]]:
    for number, line in enumerate(raw.splitlines(), start=1):
        if lang == "TS":
            found = re.match(r"""\s*import\s+(?:type\s+)?(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]""", line)
            if found:
                yield number, found.group(1)
            continue
        found = re.match(r"\s*import\s+(?:static\s+)?([\w.]+)", line)
        if found:
            yield number, found.group(1)


# ------------------------------------------------------------------ API

def _commented_code(raw: str, name: str, touched: set[int] | None) -> list[dict[str, Any]]:
    lines = [n for n, line in enumerate(raw.splitlines(), start=1)
             if _CODE_COMMENT_RE.match(line) and (touched is None or n in touched)]
    if not lines:
        return []
    language = LANGUAGES.get(Path(name).suffix, "")
    rule = {"PY": "CC-PY-013", "KT": "CC-KT-005", "JV": "CC-JV-005",
            "SW": "CC-SW-005", "TS": "CC-TS-010"}.get(language, "")
    severity = "LOW" if language == "PY" else "MEDIUM"
    return [_finding("clean_code", name, lines[0], rule, severity,
                     f"código comentado ({len(lines)} líneas)", "commented_code")]


def _architecture(imports: Iterable[tuple[int, str]], name: str, lang: str,
                  touched: set[int] | None) -> list[dict[str, Any]]:
    layer = layer_of_path(name)
    if layer is None or _is_test(name):
        return []
    out: list[dict[str, Any]] = []
    for line, module in imports:
        if touched is not None and line not in touched:
            continue
        target = _layer_of_import(module, lang)
        if target and target in _FORBIDDEN.get(layer, set()):
            out.append(_finding("architecture", name, line, "CA-DEP-001", "HIGH",
                                f"la capa {layer} importa de la capa {target}: {module}", "dependency_rule", module))
        elif (layer in ("domain", "application")
              and not (lang in ("KT", "JV") and layer == "application"
                       and module in ("android.content.Context", "android.app.Application"))
              and any(module == f or module.startswith(f) for f in _FRAMEWORKS_IN_CORE[lang])):
            out.append(_finding("architecture", name, line, "CA-FWK-001", "HIGH",
                                f"la capa {layer} depende del framework {module}", "framework_in_core", module))
    return out


def analyze_file(path: Path, name: str, source: str, touched: set[int] | None) -> list[dict[str, Any]]:
    lang = language_of(name)
    if lang is None or source not in ("clean_code", "architecture"):
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    test = _is_test(name)
    if lang == "PY":
        try:
            tree = ast.parse(raw)
        except SyntaxError as exc:
            return [_finding(source, name, exc.lineno or 1, "CC-PY-SYNTAX", "HIGH",
                             f"no se puede analizar: {exc.msg}", "syntax")]
        if source == "clean_code":
            return [*_python_clean_code(tree, name, touched, test), *_commented_code(raw, name, touched)]
        return _architecture(_python_imports(tree), name, lang, touched)
    if source == "clean_code":
        return [*_brace_clean_code(raw, name, lang, touched, test), *_commented_code(raw, name, touched)]
    return _architecture(_brace_imports(raw, lang), name, lang, touched)


def analyze_diff_report(cwd: Path, base: str, source: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Analiza el diff y devuelve hallazgos junto con la cobertura efectiva del análisis."""
    diff = _diff_lines(cwd, base)
    findings: list[dict[str, Any]] = []
    changed = changed_files(cwd, base)
    analyzed_files: list[str] = []
    unclassified_files: list[str] = []
    for name in changed:
        path = Path(cwd) / name
        if language_of(name) and path.is_file():
            analyzed_files.append(name)
            if source == "architecture" and layer_of_path(name) is None and not _is_test(name):
                unclassified_files.append(name)
            touched = {n for n, _ in diff.get(name, {"added": []})["added"]}
            findings.extend(analyze_file(path, name, source, touched))
    return findings, {"analyzed_files": analyzed_files, "unclassified_files": unclassified_files}


def analyze_base_report(cwd: Path, base: str, files: list[str], source: str) -> list[dict[str, Any]]:
    """Analiza la versión base de los ficheros tocados, para identificar deuda preexistente."""
    findings: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="devtools-quality-baseline-") as temporary:
        for index, name in enumerate(files):
            if not language_of(name):
                continue
            result = subprocess.run(["git", "show", f"{base}:{name}"], cwd=cwd, capture_output=True, check=False)
            if result.returncode:
                continue
            snapshot = Path(temporary) / f"{index}{Path(name).suffix}"
            snapshot.write_bytes(result.stdout)
            findings.extend(analyze_file(snapshot, name, source, None))
    return findings


def mark_baseline_findings(findings: list[dict[str, Any]], baseline: list[dict[str, Any]]) -> None:
    """Grandfather exact preexisting findings only when their measured value did not worsen."""
    by_key = {finding["baseline_key"]: finding for finding in baseline if finding.get("baseline_key")}
    for finding in findings:
        previous = by_key.get(finding.get("baseline_key"))
        if previous is None:
            continue
        old_metric, new_metric = previous.get("metric"), finding.get("metric")
        if old_metric is None or new_metric is None or new_metric <= old_metric:
            finding["legacy_baseline"] = True
        else:
            finding["baseline_metric"] = old_metric
            finding["baseline_regression"] = True


def analyze_diff(cwd: Path, base: str, source: str) -> list[dict[str, Any]]:
    """Analiza los ficheros tocados frente a `base`; solo cuenta lo que el diff ha tocado."""
    return analyze_diff_report(cwd, base, source)[0]


def _has_code_reference(evidence: str, files: list[str], cwd: Path) -> bool:
    symbols = re.findall(r"`([A-Za-z_]\w*)`", evidence)
    if not symbols:
        return False
    for name in files:
        for match in re.finditer(re.escape(f"{name}:") + r"(\d+)", evidence):
            line_number = int(match.group(1))
            try:
                lines = (cwd / name).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            if 1 <= line_number <= len(lines) and any(re.search(rf"\b{re.escape(symbol)}\b", "\n".join(lines))
                                                       for symbol in symbols):
                return True
    return not files and len(evidence.strip()) >= 20


def validate_review(data: dict[str, Any], source: str, analyzed_files: list[str], cwd: Path) -> list[str]:
    """Exige evidencia del análisis semántico que no puede inferirse de reglas sintácticas."""
    required = REQUIRED_REVIEW_CHECKS.get(source, ())
    if not required:
        return []
    review = data.get("review")
    if not isinstance(review, dict):
        return ["falta review: el agente debe documentar las comprobaciones semánticas"]
    files = review.get("reviewed_files")
    problems: list[str] = []
    if (not isinstance(files, list) or not all(isinstance(name, str) for name in files)
            or not set(analyzed_files).issubset(set(files))):
        problems.append("review.reviewed_files debe incluir todos los ficheros analizados")
    checks = review.get("checks")
    if not isinstance(checks, dict):
        return [*problems, "review.checks debe documentar cada comprobación"]
    for rule in required:
        item = checks.get(rule)
        if (not isinstance(item, dict) or item.get("status") != "checked"
            or not isinstance(item.get("evidence"), str) or len(item["evidence"].strip()) < 12
                or not _has_code_reference(item["evidence"], analyzed_files, cwd)):
            problems.append(f"review.checks.{rule} requiere una referencia ruta:línea y símbolo verificables")
    for finding in data["findings"]:
        if (finding["status"] == "resolved" and finding.get("origin") != "analyzer"
                and (len(str(finding.get("resolution_evidence", "")).strip()) < 12
                     or not _has_code_reference(str(finding.get("resolution_evidence", "")),
                                                analyzed_files, cwd))):
            problems.append(f"{finding['id']}: resolution_evidence debe citar ruta:línea y símbolo verificables")
    return problems


def merge_findings(data: dict[str, Any], detected: list[dict[str, Any]]) -> dict[str, Any]:
    """Los hallazgos del analizador prevalecen y reabren cualquier declaración 'resolved' con su mismo id."""
    by_id = {f["id"]: f for f in detected}
    kept = [f for f in data["findings"] if f["id"] not in by_id]
    return {**data, "findings": [*kept, *by_id.values()]}
