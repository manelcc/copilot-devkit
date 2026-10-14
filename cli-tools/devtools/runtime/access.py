from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .errors import ValidationError

ALLOW, APPROVE, PROTECT, HIDDEN = "allow", "approve", "protect", "hidden"
MODES = (ALLOW, APPROVE, PROTECT, HIDDEN)
_STRICTNESS = {mode: index for index, mode in enumerate(MODES)}

OP_READ, OP_WRITE = "read", "write"

BASE_RULES = """
allow **/*.example
allow **/*.sample
allow **/*.template
"""

# Suelo no negociable: ni el proyecto ni un "allow all" lo relajan (03 §2.3b). Las rutas `protect` solo
# se escriben con una aprobación humana temporal y ligada al run (`run request-protected-write`);
# las `hidden` y `.devkit/**` no se pueden desbloquear nunca.
FLOOR_RULES = """
protect infra/**
protect terraform/**
protect fastlane/**
protect gradle/wrapper/**
protect docker-compose*.yml
protect docker-compose*.yaml
hidden .env
hidden .env.*
allow .env.example
allow .env.sample
allow .env.template
allow .env.*.example
hidden **/*.keystore
hidden **/*.jks
hidden **/*.p12
hidden **/*.mobileprovision
hidden **/id_rsa
hidden **/id_ed25519
protect .gitlab-ci.yml
protect .github/workflows/**
protect azure-pipelines*.yml
protect bitbucket-pipelines.yml
protect CODEOWNERS
protect .devkit/policies/**
protect .devkit/project.yaml
protect .devkit/environments/**
protect .devkit/runs/**
"""


@dataclass(frozen=True)
class Rule:
    mode: str
    pattern: str
    layer: str
    line: int
    regex: re.Pattern[str]

    def describe(self) -> str:
        return f"{self.mode} {self.pattern} ({self.layer}, línea {self.line})"


@dataclass(frozen=True)
class Decision:
    path: str
    op: str
    action: str  # allow | deny | require_approval
    mode: str
    rule: Rule | None
    reason: str

    @property
    def allowed(self) -> bool:
        return self.action == "allow"


def compile_pattern(pattern: str) -> re.Pattern[str]:
    """Traduce un patrón estilo .gitignore a regex (sin distinguir mayúsculas, como macOS/Windows)."""
    body_src = pattern.rstrip("/")
    anchored = body_src.startswith("/") or "/" in body_src
    body_src = body_src.lstrip("/")
    out: list[str] = []
    i = 0
    while i < len(body_src):
        char = body_src[i]
        if body_src.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif body_src.startswith("**", i):
            out.append(".*")
            i += 2
        elif char == "*":
            out.append("[^/]*")
            i += 1
        elif char == "?":
            out.append("[^/]")
            i += 1
        elif char == "[" and body_src.find("]", i + 2) != -1:
            end = body_src.find("]", i + 2)
            cls = body_src[i + 1:end]
            out.append("[" + ("^" + cls[1:] if cls.startswith("!") else cls) + "]")
            i = end + 1
        else:
            out.append(re.escape(char))
            i += 1
    prefix = "" if anchored else "(?:.*/)?"
    return re.compile(f"^{prefix}{''.join(out)}(?:/.*)?$", re.IGNORECASE)


def parse_rules(text: str, layer: str) -> list[Rule]:
    rules: list[Rule] = []
    problems: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = re.split(r"\s+#", raw.strip(), maxsplit=1)[0].strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2 or parts[0] not in MODES:
            problems.append(f"{layer} línea {number}: se espera '<modo> <patrón>' con modo en {list(MODES)}")
            continue
        rules.append(Rule(parts[0], parts[1], layer, number, compile_pattern(parts[1])))
    if problems:
        raise ValidationError(problems)
    return rules


def _last_match(rules: list[Rule], rel: str) -> Rule | None:
    matched: Rule | None = None
    for rule in rules:
        if rule.regex.match(rel):
            matched = rule
    return matched


class AccessRules:
    """Reglas de acceso del agente: catálogo base + proyecto, bajo un suelo no negociable."""

    def __init__(self, root: Path, project_text: str = "", extra_base_text: str = "") -> None:
        self.root = Path(root)
        self._layered = parse_rules(BASE_RULES, "base") + parse_rules(extra_base_text, "perfil")
        self._layered += parse_rules(project_text, "proyecto")
        self._floor = parse_rules(FLOOR_RULES, "suelo")

    def _normalize(self, path: str) -> str | None:
        if os.path.isabs(path):
            try:
                path = os.path.relpath(path, self.root)
            except ValueError:
                return None
        posix = PurePosixPath(path.replace(os.sep, "/"))
        parts = [p for p in posix.parts if p not in ("", ".")]
        if ".." in parts:
            return None
        return "/".join(parts)

    def _mode_for(self, rel: str) -> tuple[str, Rule | None]:
        layered = _last_match(self._layered, rel)
        floor = _last_match(self._floor, rel)
        layered_mode = layered.mode if layered else ALLOW
        floor_mode = floor.mode if floor else ALLOW
        if _STRICTNESS[floor_mode] > _STRICTNESS[layered_mode]:
            return floor_mode, floor
        return layered_mode, layered

    def evaluate(self, path: str, op: str) -> Decision:
        if op not in (OP_READ, OP_WRITE):
            raise ValidationError([f"operación inválida: {op!r}"])
        rel = self._normalize(path)
        if rel is None:
            return Decision(path, op, "deny", PROTECT, None, "la ruta sale de la raíz del proyecto")
        candidates = [rel]
        resolved = self._resolve_symlinks(rel)
        if resolved is None:
            return Decision(path, op, "deny", PROTECT, None, "un enlace simbólico apunta fuera del proyecto")
        if resolved != rel:
            candidates.append(resolved)
        mode, rule = max((self._mode_for(c) for c in candidates), key=lambda item: _STRICTNESS[item[0]])
        return self._decision(path, op, mode, rule)

    def _resolve_symlinks(self, rel: str) -> str | None:
        root_real = os.path.realpath(self.root)
        real = os.path.realpath(os.path.join(root_real, rel))
        try:
            relative = os.path.relpath(real, root_real)
        except ValueError:
            return None
        if relative == ".." or relative.startswith(".." + os.sep):
            return None
        return relative.replace(os.sep, "/")

    @staticmethod
    def _decision(path: str, op: str, mode: str, rule: Rule | None) -> Decision:
        origin = rule.describe() if rule else "ninguna regla (permitido por defecto)"
        if mode == HIDDEN:
            return Decision(path, op, "deny", mode, rule, f"oculto: {origin}")
        if op == OP_READ or mode == ALLOW:
            return Decision(path, op, "allow", mode, rule, origin)
        if mode == APPROVE:
            return Decision(path, op, "require_approval", mode, rule, f"requiere aprobación: {origin}")
        return Decision(path, op, "deny", mode, rule, f"protegido: {origin}")


NEVER_UNLOCK_PREFIX = ".devkit/"
PROTECTED_WRITE_ACTION = "protected_write"


def is_unlockable(path: str, decision: Decision) -> bool:
    """Una ruta protegida puede desbloquearse con aprobación humana; secretos y política del agente, nunca."""
    return decision.mode != HIDDEN and not normalize_rel(path).lower().startswith(NEVER_UNLOCK_PREFIX)


def normalize_rel(path: str) -> str:
    """Ruta relativa en formato posix sin prefijos `./` (conserva el punto de ficheros como `.env`)."""
    text = path.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def protected_write_hash(run_id: str, paths: list[str]) -> str:
    """Liga la aprobación al run y al conjunto exacto de rutas protegidas."""
    payload = json.dumps({"run_id": run_id, "paths": sorted(set(paths))}, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode()).hexdigest()


RULES_RELATIVE_PATH = Path(".devkit") / "policies" / "access.rules"
