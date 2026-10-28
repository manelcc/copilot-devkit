from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from devtools.cli import main
from devtools.runtime.conventions import check_ui_conventions, parse_ui_conventions
from devtools.runtime.errors import ValidationError

CONFIG = {"conventions": {"android": {"ui": {
    "layout": {"preferred_root": "androidx.constraintlayout.widget.ConstraintLayout",
               "discouraged": ["LinearLayout"], "allow_in": ["**/item_*.xml"]},
    "widget_map": {"TextView": "com.bankinter.architecture.dsl.utils.BKTextView"},
    "severity": "high", "skill": "bankinter-android-conventions"}}}}


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=repo, check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "feature/work")
    (tmp_path / "README.md").write_text("x\n")
    (tmp_path / ".gitignore").write_text(".devkit/runs/\n")
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit" / "project.yaml").write_text(yaml.safe_dump(CONFIG))
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "init")
    (tmp_path / ".devkit" / "runs" / "run-one").mkdir(parents=True)
    return tmp_path


def write_layout(repo: Path, name: str, body: str) -> None:
    path = repo / "app" / "src" / "main" / "res" / "layout" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)


def conventions():
    return parse_ui_conventions(CONFIG)


def test_flags_discouraged_layout_and_unmapped_widget(repo: Path) -> None:
    write_layout(repo, "frag_card.xml", "<LinearLayout\n a=\"1\">\n<TextView />\n<com.x.BKTextView />\n</LinearLayout>\n")
    report = check_ui_conventions(repo, "HEAD", conventions())
    assert {f["rule"] for f in report["findings"]} == {"layout/LinearLayout", "widget/TextView"}
    assert not report["passed"]


def test_allowed_paths_and_custom_widgets_pass(repo: Path) -> None:
    write_layout(repo, "item_row.xml", "<LinearLayout><TextView/></LinearLayout>\n")
    write_layout(repo, "frag_ok.xml", "<androidx.constraintlayout.widget.ConstraintLayout>\n<com.x.BKTextView/>\n"
                                      "</androidx.constraintlayout.widget.ConstraintLayout>\n")
    assert check_ui_conventions(repo, "HEAD", conventions())["passed"]


def test_low_severity_reports_without_blocking(repo: Path) -> None:
    low = {"conventions": {"android": {"ui": {"layout": {"discouraged": ["LinearLayout"]}, "severity": "low"}}}}
    write_layout(repo, "frag.xml", "<LinearLayout/>\n")
    report = check_ui_conventions(repo, "HEAD", parse_ui_conventions(low))
    assert report["findings"] and report["passed"]


def test_invalid_config_is_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_ui_conventions({"conventions": {"android": {"ui": {"severity": "x", "widget_map": []}}}})


def test_gate_cli_fails_and_context_exposes_conventions(repo: Path) -> None:
    write_layout(repo, "frag.xml", "<TextView/>\n")
    result = CliRunner().invoke(main, ["gate", "conventions", "run-one", "--project-dir", str(repo)])
    assert result.exit_code == 1
    assert "ui_conventions: 1 incumplimientos" in result.output
    artifact = repo / ".devkit" / "runs" / "run-one" / "artifacts" / "gates" / "ui_conventions.json"
    assert json.loads(artifact.read_text())["findings"][0]["file"].endswith("frag.xml")


def test_gate_becomes_required_in_dev_gates_when_project_declares_conventions(repo: Path) -> None:
    from devtools.runtime.projectconfig import ProjectSettings, load_settings
    from devtools.runtime.service import RunService
    from devtools.runtime.store import FileStateStore

    settings = load_settings(repo)
    assert settings.ui_conventions_gate
    service = RunService(FileStateStore(repo / ".devkit" / "runs"))
    assert "ui_conventions" in service.start("US-1", "feature/us-1", settings).requirements["DEV.GATES"]
    assert "ui_conventions" not in service.start("US-2", "feature/us-2", ProjectSettings()).requirements["DEV.GATES"]
