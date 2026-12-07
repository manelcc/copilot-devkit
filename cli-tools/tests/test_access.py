from __future__ import annotations

import os
from pathlib import Path

import pytest
from devtools.runtime.access import (
    OP_READ,
    OP_WRITE,
    AccessRules,
    compile_pattern,
    parse_rules,
)
from devtools.runtime.errors import ValidationError


def _rules(tmp_path: Path, project: str = "") -> AccessRules:
    return AccessRules(tmp_path, project)


def _action(rules: AccessRules, path: str, op: str = OP_WRITE) -> str:
    return rules.evaluate(path, op).action


# -- semántica de patrones (estilo .gitignore) ----------------------------------

@pytest.mark.parametrize(
    "pattern, path, expected",
    [
        ("*.yaml", "a.yaml", True),
        ("*.yaml", "deep/er/a.yaml", True),          # sin barra: cualquier nivel
        ("/config", "config/a.yaml", True),          # anclado: contenido del directorio
        ("/config", "src/config/a.yaml", False),
        ("src/*.kt", "src/A.kt", True),
        ("src/*.kt", "src/sub/A.kt", False),         # * no cruza directorios
        ("**/secrets/**", "a/b/secrets/k.txt", True),
        ("**/secrets/**", "secrets/k.txt", True),
        ("a/**/b", "a/b", True),
        ("a/**/b", "a/x/y/b", True),
        ("file?.txt", "file1.txt", True),
        ("file?.txt", "file12.txt", False),
        ("[ab].txt", "a.txt", True),
        ("[!ab].txt", "a.txt", False),
        ("build/", "build/out.bin", True),           # directorio y su contenido
        ("README.md", "readme.md", True),            # sin distinguir mayúsculas
    ],
)
def test_pattern_semantics(pattern, path, expected):
    assert bool(compile_pattern(pattern).match(path)) is expected


# -- reglas, capas y suelo ----------------------------------------------------------

def test_default_is_allow(tmp_path):
    assert _action(_rules(tmp_path), "src/main/App.kt") == "allow"


def test_infra_and_compose_cannot_be_relaxed_by_the_project(tmp_path):
    relaxed = _rules(tmp_path, "allow infra/**\nallow docker-compose.yml\nallow **")
    for path in ("infra/main.tf", "docker-compose.yml", "docker-compose.dev.yaml", "fastlane/Fastfile"):
        assert _action(relaxed, path) == "deny"


def test_last_matching_rule_wins(tmp_path):
    rules = _rules(tmp_path, "protect config/**\nallow config/templates/**\nprotect config/templates/prod.yaml")
    assert _action(rules, "config/app.yaml") == "deny"
    assert _action(rules, "config/templates/dev.yaml") == "allow"
    assert _action(rules, "config/templates/prod.yaml") == "deny"


def test_modes_apply_per_operation(tmp_path):
    rules = _rules(tmp_path, "approve libs.toml\nprotect locked.txt\nhidden people/**")
    assert _action(rules, "libs.toml", OP_WRITE) == "require_approval"
    assert _action(rules, "libs.toml", OP_READ) == "allow"
    assert _action(rules, "locked.txt", OP_WRITE) == "deny"
    assert _action(rules, "locked.txt", OP_READ) == "allow"
    assert _action(rules, "people/dni.csv", OP_READ) == "deny"
    assert _action(rules, "people/dni.csv", OP_WRITE) == "deny"


def test_placeholders_are_allowed_but_real_config_is_not(tmp_path):
    rules = _rules(tmp_path)
    assert _action(rules, ".env.example") == "allow"
    assert _action(rules, "config/app.yaml.example") == "allow"
    assert _action(rules, ".env", OP_READ) == "deny"
    assert _action(rules, "services/api/.env.production", OP_READ) == "deny"


@pytest.mark.parametrize(
    "path",
    [".gitlab-ci.yml", "sub/.gitlab-ci.yml", ".github/workflows/ci.yml", "CODEOWNERS",
     ".devkit/policies/access.rules", ".devkit/project.yaml", ".devkit/runs/x/state.json"],
)
def test_floor_cannot_be_relaxed_by_the_project(tmp_path, path):
    rules = _rules(tmp_path, f"allow {path}\nallow **")
    assert _action(rules, path) == "deny"


@pytest.mark.parametrize("path", ["release.keystore", "app/signing.jks", "cert.p12", "profile.mobileprovision", ".env"])
def test_secret_material_is_hidden_even_if_project_allows(tmp_path, path):
    rules = _rules(tmp_path, f"allow {path}\nallow **")
    assert _action(rules, path, OP_READ) == "deny"


def test_project_can_tighten_beyond_the_floor_defaults(tmp_path):
    assert _action(_rules(tmp_path, "protect docs/**"), "docs/a.md") == "deny"


# -- rutas hostiles ----------------------------------------------------------------

@pytest.mark.parametrize("path", ["../outside.txt", "a/../../outside.txt", "/etc/passwd"])
def test_paths_outside_the_root_are_denied(tmp_path, path):
    assert _action(_rules(tmp_path), path, OP_READ) == "deny"


def test_absolute_path_inside_root_is_evaluated(tmp_path):
    assert _action(_rules(tmp_path), str(tmp_path / ".gitlab-ci.yml")) == "deny"


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_symlink_to_protected_file_is_protected(tmp_path):
    (tmp_path / ".gitlab-ci.yml").write_text("x")
    (tmp_path / "innocent.yml").symlink_to(tmp_path / ".gitlab-ci.yml")
    assert _action(_rules(tmp_path), "innocent.yml") == "deny"


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_symlink_pointing_outside_is_denied(tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (tmp_path / "link").symlink_to(outside)
    assert _action(_rules(tmp_path), "link/file.txt") == "deny"


# -- fichero de reglas --------------------------------------------------------------

def test_comments_blank_lines_and_inline_comments_are_ignored():
    rules = parse_rules("# cabecera\n\nprotect a/** # motivo\n", "proyecto")
    assert [(r.mode, r.pattern, r.line) for r in rules] == [("protect", "a/**", 3)]


@pytest.mark.parametrize("text", ["denegar a/**", "protect", "protect  "])
def test_invalid_rule_lines_are_reported(text):
    with pytest.raises(ValidationError, match="línea 1"):
        parse_rules(text, "proyecto")


def test_decision_explains_which_rule_applied(tmp_path):
    decision = _rules(tmp_path, "protect src/**").evaluate("src/A.kt", OP_WRITE)
    assert "protect src/**" in decision.reason and "proyecto" in decision.reason
