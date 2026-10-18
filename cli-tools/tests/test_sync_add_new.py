from __future__ import annotations

import json

from click.testing import CliRunner

from devtools.commands.sync import sync


def _source(tmp_path):
    src = tmp_path / "src"
    for name in ("devkit-run-qa", "devkit-run-learning", "_TEMPLATE"):
        (src / "skills" / "global" / name).mkdir(parents=True)
        (src / "skills" / "global" / name / "SKILL.md").write_text("x", encoding="utf-8")
    (src / "agents" / "global").mkdir(parents=True)
    for name in ("devkit-qa-specialist", "devkit-learning-specialist", "_TEMPLATE"):
        (src / "agents" / "global" / f"{name}.agent.md").write_text("x", encoding="utf-8")
    (src / "instructions").mkdir()
    for name in ("devkit-global.instructions.md", "devkit-communication-style.instructions.md"):
        (src / "instructions" / name).write_text("x", encoding="utf-8")
    (src / "skills" / "android" / "devkit-other").mkdir(parents=True)
    (src / "skills" / "android" / "devkit-other" / "SKILL.md").write_text("x", encoding="utf-8")
    return src


def _manifest(tmp_path, src):
    path = tmp_path / ".devkit" / "devtools.manifest.json"
    path.parent.mkdir()
    path.write_text(json.dumps({
        "source": {"type": "local", "path": str(src)},
        "sync": {"destination_base": ".github"},
        "artifacts": [
            {"type": "skills", "namespace": "global", "destination": "skills", "items": ["devkit-run-qa"]},
            {"type": "agents", "namespace": "global", "destination": "agents",
             "items": ["devkit-qa-specialist.agent.md"]},
            {"type": "instructions", "destination": "instructions",
             "items": ["devkit-global.instructions.md"]},
        ],
    }), encoding="utf-8")
    return path


def test_new_artifacts_are_reported_but_not_added_by_default(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = _manifest(tmp_path, _source(tmp_path))
    result = CliRunner().invoke(sync, ["--dry-run"])
    assert result.exit_code == 0, result.output
    assert "devkit-run-learning" in result.output and "devkit-communication-style.instructions.md" in result.output
    assert "--add-new" in result.output
    assert "devkit-run-learning" not in path.read_text(encoding="utf-8")


def test_add_new_updates_manifest_and_copies_only_declared_namespaces(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = _manifest(tmp_path, _source(tmp_path))
    result = CliRunner().invoke(sync, ["--add-new"])
    assert result.exit_code == 0, result.output
    items = {a["type"]: a["items"] for a in json.loads(path.read_text(encoding="utf-8"))["artifacts"]}
    assert "devkit-run-learning" in items["skills"] and "devkit-learning-specialist.agent.md" in items["agents"]
    assert "devkit-communication-style.instructions.md" in items["instructions"]
    assert not any(n.startswith("_") or n == "devkit-other" for n in items["skills"] + items["agents"])
    assert (tmp_path / ".github" / "skills" / "devkit-run-learning" / "SKILL.md").is_file()
    assert (tmp_path / ".github" / "agents" / "devkit-learning-specialist.agent.md").is_file()
    assert (tmp_path / ".github" / "instructions" / "devkit-communication-style.instructions.md").is_file()


def test_add_new_with_dry_run_does_not_write(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = _manifest(tmp_path, _source(tmp_path))
    before = path.read_text(encoding="utf-8")
    result = CliRunner().invoke(sync, ["--add-new", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert path.read_text(encoding="utf-8") == before
    assert not (tmp_path / ".github").exists()
