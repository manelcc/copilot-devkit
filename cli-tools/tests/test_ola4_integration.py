from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from click.testing import CliRunner
from devtools.cli import main
from devtools.commands import int_cmd
from devtools.runtime import scm_git
from devtools.runtime.cifailure import RepairJournal, classify
from devtools.runtime.errors import PolicyViolation
from devtools.runtime.git import GitPort
from devtools.runtime.gitlab_api import GitLabCi, GitLabScm, RateLimited
from devtools.runtime.mrtemplate import render_mr
from devtools.runtime.ports import contract_problems
from devtools.runtime.projectconfig import ProjectSettings
from devtools.runtime.service import RunService
from devtools.runtime.store import FileStateStore
from devtools.runtime.units import UnitStore
from devtools.runtime.workitem import GitLabConfig, WorkItemUnavailable
from devtools.runtime.workspace import diff_hash

TOKEN = "glpat-" + "x" * 24


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


@pytest.fixture
def env(tmp_path: Path) -> dict[str, Any]:
    remote = tmp_path / "remote.git"
    repo = tmp_path / "repo"
    repo.mkdir()
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(repo, "init", "-q", "-b", "develop")
    (repo / ".gitignore").write_text(".devkit/\n")
    (repo / "a.py").write_text("a = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "checkout", "-q", "-b", "feature/us-1")
    service = RunService(FileStateStore(repo / ".devkit" / "runs"), git=GitPort(repo))
    run_id = service.start("US-1", "feature/us-1", ProjectSettings()).run_id
    UnitStore(repo / ".devkit" / "runs" / run_id).save([
        {"id": "u1", "title": "uno", "ac_refs": ["AC-1"], "files": ["b.py"], "tests": [], "status": "done",
         "owner": "agent", "diff_hash": "sha256:" + "1" * 64},
        {"id": "u2", "title": "dos", "ac_refs": ["AC-2"], "files": ["c.py"], "tests": [], "status": "done",
         "owner": "agent", "diff_hash": "sha256:" + "1" * 64}])
    return {"repo": repo, "remote": remote, "run": run_id, "service": service}


def invoke(*args: str):
    return CliRunner().invoke(main, list(args))


# -- git local ----------------------------------------------------------------

def test_commit_groups_are_idempotent_and_traceable(env: dict[str, Any]) -> None:
    repo, run = env["repo"], env["run"]
    (repo / "b.py").write_text("b = 1\n")
    (repo / "c.py").write_text("c = 1\n")
    first = invoke("integration", "commit", "run", run, "--project-dir", str(repo), "--evidence")
    assert first.exit_code == 0, first.output
    assert git(repo, "log", "--format=%s%n%b", "-2").count("AC:") == 2
    again = invoke("integration", "commit", "run", run, "--project-dir", str(repo))
    assert again.exit_code == 0
    assert git(repo, "rev-list", "--count", "develop..HEAD").strip() == "2"


def test_commit_blocks_unexpected_changes_and_secrets(env: dict[str, Any]) -> None:
    repo, run = env["repo"], env["run"]
    (repo / "b.py").write_text("b = 1\n")
    (repo / "extra.py").write_text("x = 1\n")
    assert invoke("integration", "commit", "run", run, "--project-dir", str(repo)).exit_code == 1
    (repo / "extra.py").unlink()
    (repo / "b.py").write_text('password = "S3cretValue99!x"\n')
    out = invoke("integration", "commit", "run", run, "--project-dir", str(repo))
    assert out.exit_code == 1 and "S3cretValue99" not in out.output
    assert git(repo, "rev-list", "--count", "develop..HEAD").strip() == "0"


def test_precheck_flags_binary_and_existing_ci_config(env: dict[str, Any]) -> None:
    repo = env["repo"]
    (repo / ".gitlab-ci.yml").write_text("x: 1\n")
    git(repo, "add", ".gitlab-ci.yml")
    git(repo, "commit", "-q", "-m", "ci")
    (repo / "lib.jar").write_bytes(b"PK\x00")
    (repo / ".gitlab-ci.yml").write_text("x: 2\n")
    rules = {p["rule"] for p in scm_git.precheck_files(repo, ["lib.jar", ".gitlab-ci.yml"])}
    assert {"binary", "quality_or_ci_config"} <= rules


def test_precheck_allows_additive_change_to_existing_ci_config(env: dict[str, Any]) -> None:
    repo = env["repo"]
    (repo / ".gitlab-ci.yml").write_text("x: 1\n")
    git(repo, "add", ".gitlab-ci.yml")
    git(repo, "commit", "-q", "-m", "ci")
    (repo / ".gitlab-ci.yml").write_text("x: 1\ny: 2\n")
    assert scm_git.precheck_files(repo, [".gitlab-ci.yml"]) == []


def test_precheck_allows_creating_new_ci_config(env: dict[str, Any]) -> None:
    repo = env["repo"]
    (repo / ".gitlab-ci.yml").write_text("x: 1\n")
    assert scm_git.precheck_files(repo, [".gitlab-ci.yml"]) == []


def test_plan_commits_expands_directories_and_globs(env: dict[str, Any]) -> None:
    repo = env["repo"]
    (repo / "src/main/kotlin").mkdir(parents=True)
    (repo / "src/main/kotlin/A.kt").write_text("a\n")
    (repo / "src/main/kotlin/EnvB.kt").write_text("b\n")
    units = [{"id": "CH-01", "files": ["src/main/"], "ac_refs": ["AC-1"]},
             {"id": "CH-02", "files": ["src/**/Env*.kt"], "ac_refs": ["AC-2"]}]
    plan = scm_git.plan_commits(repo, units)
    assert plan["unexpected"] == []
    assert plan["groups"][0]["files"] == ["src/main/kotlin/A.kt", "src/main/kotlin/EnvB.kt"]


@pytest.mark.parametrize(
    "name",
    [
        "  nombre con espacios  ",
        "acción ñ.txt",
        "nombre\tcon tabulador.txt",
        "nombre\ncon salto\n.txt",
        "retorno\rcarro.txt",
        "carpeta con espacio/archivo\nñ.txt",
        '  comillas " y -> flecha.txt  ',
        "literal[1].txt",
        ":(literal) prefijo.txt",
    ],
)
def test_plan_and_commit_keep_untracked_git_names(env: dict[str, Any], name: str) -> None:
    repo = env["repo"]
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("contenido\n", encoding="utf-8")
    plan = scm_git.plan_commits(repo, [{"id": "u1", "files": [name]}])

    assert plan["unexpected"] == []
    assert plan["groups"][0]["files"] == [name]
    result = scm_git.commit_group(repo, plan["groups"][0], "git names")

    assert result["diff_hash"].startswith("sha256:")
    assert git(repo, "show", f"HEAD:{name}") == "contenido\n"
    assert git(repo, "status", "--porcelain=v1", "-z", "-uall") == ""


def test_plan_and_commit_staged_rename_with_git_names(env: dict[str, Any]) -> None:
    repo = env["repo"]
    old = "origen\tñ -> nombre.txt"
    new = 'destino\n"acción -> final".txt'
    (repo / old).write_text("contenido renombrado\n")
    git(repo, "add", "--", old)
    git(repo, "commit", "-q", "-m", "archivo original")
    git(repo, "config", "status.renames", "false")
    git(repo, "config", "core.quotepath", "false")
    git(repo, "mv", "--", old, new)
    plan = scm_git.plan_commits(repo, [{"id": "u1", "files": [new]}])

    assert plan["unexpected"] == []
    assert plan["groups"][0]["files"] == sorted([old, new])
    result = scm_git.commit_group(repo, plan["groups"][0], "renombrar")

    assert git(repo, "show", f"HEAD:{new}") == "contenido renombrado\n"
    assert result["diff_hash"] == diff_hash(repo, "HEAD~1", [old, new])
    assert result["diff_hash"] != diff_hash(repo, "HEAD~1", [new])
    tree = subprocess.run(
        ["git", "ls-tree", "-r", "-z", "--name-only", "HEAD"], cwd=repo, check=True, capture_output=True
    ).stdout.split(b"\0")
    assert old.encode() not in tree
    assert git(repo, "status", "--porcelain=v1", "-z", "-uall") == ""


def test_staged_rename_split_between_units_is_blocked(env: dict[str, Any]) -> None:
    repo = env["repo"]
    old, new = "origen\nñ.txt", "destino\tñ.txt"
    (repo / old).write_text("contenido\n")
    git(repo, "add", "--", old)
    git(repo, "commit", "-q", "-m", "original")
    git(repo, "mv", "--", old, new)
    plan = scm_git.plan_commits(repo, [
        {"id": "u1", "files": [old]}, {"id": "u2", "files": [new]},
    ])
    assert plan["unexpected"] == []
    assert [group["files"] for group in plan["groups"]] == [[old], [new]]
    before = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--no-renames", "-z"],
        cwd=repo, check=True, capture_output=True,
    ).stdout
    head = git(repo, "rev-parse", "HEAD")

    for group in plan["groups"]:
        with pytest.raises(PolicyViolation):
            scm_git.commit_group(repo, group, "no mezclar unidades")

    after = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--no-renames", "-z"],
        cwd=repo, check=True, capture_output=True,
    ).stdout
    assert after == before
    assert git(repo, "rev-parse", "HEAD") == head
    assert (repo / new).read_text() == "contenido\n"


def test_staged_rename_with_recreated_source_requires_explicit_scope(env: dict[str, Any]) -> None:
    repo = env["repo"]
    old, new = "origen\nñ.txt", "destino\tñ.txt"
    (repo / old).write_text("contenido\n")
    git(repo, "add", "--", old)
    git(repo, "commit", "-q", "-m", "original")
    git(repo, "mv", "--", old, new)
    (repo / old).write_text("recreado\n")

    plan = scm_git.plan_commits(repo, [{"id": "u1", "files": [new]}])

    assert plan["groups"][0]["files"] == [new]
    assert plan["unexpected"] == [old]
    with pytest.raises(PolicyViolation):
        scm_git.commit_group(repo, plan["groups"][0], "no mezclar")
    assert (repo / old).read_text() == "recreado\n"
    assert git(repo, "show", f":{new}") == "contenido\n"


@pytest.mark.parametrize("staged", [False, True])
def test_plan_and_commit_modified_tracked_git_name(env: dict[str, Any], staged: bool) -> None:
    repo = env["repo"]
    name = "archivo\tcon ñ y\nsalto.txt"
    (repo / name).write_text("original\n")
    git(repo, "add", "--", name)
    git(repo, "commit", "-q", "-m", "original")
    (repo / name).write_text("modificado\n")
    if staged:
        git(repo, "add", "--", name)

    plan = scm_git.plan_commits(repo, [{"id": "u1", "files": [name]}])
    assert plan["unexpected"] == []
    assert plan["groups"][0]["files"] == [name]
    scm_git.commit_group(repo, plan["groups"][0], "modificar")

    assert git(repo, "show", f"HEAD:{name}") == "modificado\n"
    assert git(repo, "status", "--porcelain=v1", "-z", "-uall") == ""


def test_plan_and_commit_unstaged_rename_and_staged_deletion(env: dict[str, Any]) -> None:
    repo = env["repo"]
    old, new = "viejo\tñ.txt", "nuevo\nnombre.txt"
    deleted = "eliminado\narchivo.txt"
    for name in (old, deleted):
        (repo / name).write_text(name, encoding="utf-8")
    git(repo, "add", "--", old, deleted)
    git(repo, "commit", "-q", "-m", "archivos originales")
    (repo / old).rename(repo / new)
    (repo / deleted).unlink()
    git(repo, "add", "--", deleted)
    plan = scm_git.plan_commits(repo, [{"id": "u1", "files": [old, new, deleted]}])

    assert plan["unexpected"] == []
    assert set(plan["groups"][0]["files"]) == {old, new, deleted}
    scm_git.commit_group(repo, plan["groups"][0], "renombrar y eliminar")

    assert git(repo, "show", f"HEAD:{new}") == old
    tree = subprocess.run(
        ["git", "ls-tree", "-r", "-z", "--name-only", "HEAD"], cwd=repo, check=True, capture_output=True
    ).stdout.split(b"\0")
    assert old.encode() not in tree and deleted.encode() not in tree
    assert git(repo, "status", "--porcelain=v1", "-z", "-uall") == ""


def test_commit_group_preserves_other_staged_changes(env: dict[str, Any]) -> None:
    repo = env["repo"]
    first, second = "primer archivo\nñ.txt", "segundo archivo\tñ.txt"
    (repo / first).write_text("primero\n")
    (repo / second).write_text("segundo\n")
    git(repo, "add", "--", second)
    plan = scm_git.plan_commits(repo, [
        {"id": "u1", "files": [first]}, {"id": "u2", "files": [second]},
    ])
    assert plan["unexpected"] == []
    assert [group["files"] for group in plan["groups"]] == [[first], [second]]
    head = git(repo, "rev-parse", "HEAD")

    with pytest.raises(PolicyViolation, match="staged|índice|index"):
        scm_git.commit_group(repo, plan["groups"][0], "primero")
    staged = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "-z"], cwd=repo, check=True, capture_output=True
    ).stdout.split(b"\0")
    assert staged == [second.encode(), b""]
    assert git(repo, "rev-parse", "HEAD") == head
    assert (repo / first).read_text() == "primero\n"
    assert (repo / second).read_text() == "segundo\n"

    scm_git.commit_group(repo, plan["groups"][1], "segundo")
    scm_git.commit_group(repo, plan["groups"][0], "primero")
    assert git(repo, "show", f"HEAD:{second}") == "segundo\n"
    assert git(repo, "status", "--porcelain=v1", "-z", "-uall") == ""


def test_commit_group_uses_literal_git_pathspecs(env: dict[str, Any]) -> None:
    repo = env["repo"]
    selected, unrelated = "nombre[1]\nñ.txt", "nombre1\nñ.txt"
    (repo / selected).write_text("seleccionado\n")
    (repo / unrelated).write_text("ajeno\n")
    plan = scm_git.plan_commits(repo, [{"id": "u1", "files": [selected]}])
    assert plan["groups"][0]["files"] == [selected]
    assert plan["unexpected"] == [unrelated]

    scm_git.commit_group(repo, plan["groups"][0], "ruta literal")

    assert git(repo, "show", f"HEAD:{selected}") == "seleccionado\n"
    assert (repo / unrelated).read_text() == "ajeno\n"
    status = subprocess.run(
        ["git", "status", "--porcelain=v1", "-z", "-uall"], cwd=repo, check=True, capture_output=True
    ).stdout
    assert status == b"?? " + unrelated.encode() + b"\0"


def test_foreign_staged_filename_matching_glob_is_blocked(env: dict[str, Any]) -> None:
    repo = env["repo"]
    selected, unrelated = "nombre[1]\nñ.txt", "nombre1\nñ.txt"
    (repo / selected).write_text("seleccionado\n")
    (repo / unrelated).write_text("ajeno\n")
    git(repo, "add", "--", unrelated)
    before = git(repo, "rev-parse", "HEAD")

    with pytest.raises(PolicyViolation, match="índice"):
        scm_git.commit_group(repo, {"files": [selected]}, "ruta literal")

    staged = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "-z"], cwd=repo, check=True, capture_output=True
    ).stdout
    assert staged == unrelated.encode() + b"\0"
    assert (repo / selected).read_text() == "seleccionado\n"
    assert (repo / unrelated).read_text() == "ajeno\n"
    assert git(repo, "rev-parse", "HEAD") == before


def test_staged_file_inside_replaced_directory_is_not_in_file_group(env: dict[str, Any]) -> None:
    repo = env["repo"]
    (repo / "reemplazado").mkdir()
    (repo / "reemplazado/ajeno.txt").write_text("ajeno\n")
    git(repo, "add", "--", "reemplazado/ajeno.txt")
    git(repo, "commit", "-q", "-m", "directorio")
    git(repo, "rm", "-q", "--", "reemplazado/ajeno.txt")
    (repo / "reemplazado").write_text("archivo nuevo\n")
    before = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "-z"], cwd=repo, check=True, capture_output=True
    ).stdout

    with pytest.raises(PolicyViolation, match="índice"):
        scm_git.commit_group(repo, {"files": ["reemplazado"]}, "reemplazo")

    after = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "-z"], cwd=repo, check=True, capture_output=True
    ).stdout
    assert after == before == b"reemplazado/ajeno.txt\0"
    assert (repo / "reemplazado").read_text() == "archivo nuevo\n"


def test_plan_does_not_match_glob_when_literal_filename_exists(env: dict[str, Any]) -> None:
    repo = env["repo"]
    literal, unrelated = "nombre[1]\nñ.txt", "nombre1\nñ.txt"
    (repo / literal).write_text("literal\n")
    git(repo, "--literal-pathspecs", "add", "--", literal)
    git(repo, "commit", "-q", "-m", "literal")
    (repo / unrelated).write_text("ajeno\n")

    plan = scm_git.plan_commits(repo, [{"id": "u1", "files": [literal]}])

    assert plan["groups"] == []
    assert plan["unexpected"] == [unrelated]


def test_commit_group_accepts_repository_subdirectory(env: dict[str, Any]) -> None:
    repo = env["repo"]
    directory = repo / "carpeta ñ"
    directory.mkdir()
    name = "carpeta ñ/archivo\nnuevo.txt"
    (repo / name).write_text("contenido\n")
    plan = scm_git.plan_commits(directory, [{"id": "u1", "files": [name]}])

    assert plan["unexpected"] == []
    scm_git.commit_group(directory, plan["groups"][0], "subdirectorio")

    assert git(repo, "show", f"HEAD:{name}") == "contenido\n"


def test_commit_rename_checks_source_quality_config(env: dict[str, Any]) -> None:
    repo = env["repo"]
    old, new = ".github/workflows/calidad\nñ.yml", "archivo\nnuevo.yml"
    (repo / old).parent.mkdir(parents=True)
    (repo / old).write_text("job: 1\n")
    git(repo, "add", "--", old)
    git(repo, "commit", "-q", "-m", "quality")
    git(repo, "mv", "--", old, new)
    group = scm_git.plan_commits(repo, [{"id": "u1", "files": [new]}])["groups"][0]
    before = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--no-renames", "-z"],
        cwd=repo, check=True, capture_output=True,
    ).stdout

    with pytest.raises(PolicyViolation, match="quality_or_ci_config"):
        scm_git.commit_group(repo, group, "renombrar configuración")

    after = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--no-renames", "-z"],
        cwd=repo, check=True, capture_output=True,
    ).stdout
    assert after == before
    assert (repo / new).read_text() == "job: 1\n"


def test_commit_group_does_not_discard_staged_file_deleted_in_worktree(env: dict[str, Any]) -> None:
    repo = env["repo"]
    name = "solo en índice\narchivo.txt"
    (repo / name).write_text("contenido preparado\n")
    git(repo, "add", "--", name)
    (repo / name).unlink()
    group = scm_git.plan_commits(repo, [{"id": "u1", "files": [name]}])["groups"][0]
    before = git(repo, "show", f":{name}")

    with pytest.raises(PolicyViolation):
        scm_git.commit_group(repo, group, "no descartar")

    assert git(repo, "show", f":{name}") == before


def test_commit_group_does_not_resolve_conflicts_implicitly(env: dict[str, Any]) -> None:
    repo = env["repo"]
    name = "conflicto\nñ.txt"
    (repo / name).write_text("base\n")
    git(repo, "add", "--", name)
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "checkout", "-q", "-b", "otra-rama")
    (repo / name).write_text("otro\n")
    git(repo, "commit", "-qam", "otro")
    git(repo, "checkout", "-q", "feature/us-1")
    (repo / name).write_text("nuestro\n")
    git(repo, "commit", "-qam", "nuestro")
    merge = subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "merge", "otra-rama"],
        cwd=repo, capture_output=True, check=False,
    )
    assert merge.returncode != 0
    before = subprocess.run(["git", "ls-files", "-u", "-z"], cwd=repo, check=True, capture_output=True).stdout
    assert before
    group = scm_git.plan_commits(repo, [{"id": "u1", "files": [name]}])["groups"][0]

    with pytest.raises(PolicyViolation, match="conflicto"):
        scm_git.commit_group(repo, group, "no resolver")

    after = subprocess.run(["git", "ls-files", "-u", "-z"], cwd=repo, check=True, capture_output=True).stdout
    assert after == before


def test_gradle_wrapper_is_the_only_allowed_binary(env: dict[str, Any]) -> None:
    repo = env["repo"]
    (repo / "gradle/wrapper").mkdir(parents=True)
    (repo / "gradle/wrapper/gradle-wrapper.jar").write_bytes(b"PK\x00")
    (repo / "other.jar").write_bytes(b"PK\x00")
    plan = scm_git.plan_commits(repo, [])
    assert [g["unit"] for g in plan["groups"]] == [scm_git.GRADLE_WRAPPER_UNIT]
    assert plan["unexpected"] == ["other.jar"]
    assert scm_git.precheck_files(repo, ["gradle/wrapper/gradle-wrapper.jar"]) == []
    assert {p["rule"] for p in scm_git.precheck_files(repo, ["other.jar"])} == {"binary"}


def test_push_is_guarded_and_idempotent(env: dict[str, Any]) -> None:
    repo, run = env["repo"], env["run"]
    (repo / "b.py").write_text("b = 1\n")
    (repo / "c.py").write_text("c = 1\n")
    invoke("integration", "commit", "run", run, "--project-dir", str(repo))
    done = invoke("integration", "push", run, "--branch", "feature/us-1", "--project-dir", str(repo))
    assert done.exit_code == 0, done.output
    again = invoke("integration", "push", run, "--branch", "feature/us-1", "--project-dir", str(repo))
    assert again.exit_code == 0 and "ya registrado" in again.output
    with pytest.raises(PolicyViolation):
        scm_git.push(repo, "origin", "develop", None)


def test_push_refuses_when_remote_changed(env: dict[str, Any]) -> None:
    repo = env["repo"]
    git(repo, "push", "-q", "origin", "develop")
    other = repo.parent / "other"
    git(repo.parent, "clone", "-q", str(env["remote"]), str(other))
    git(other, "checkout", "-q", "-b", "feature/us-1")
    (other / "z.py").write_text("z = 1\n")
    git(other, "add", ".")
    git(other, "commit", "-q", "-m", "otro")
    git(other, "push", "-q", "origin", "feature/us-1")
    (repo / "b.py").write_text("b = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "mio")
    with pytest.raises(PolicyViolation, match="no se sobrescribe"):
        scm_git.push(repo, "origin", "feature/us-1", None)


# -- GitLab con transporte falso -------------------------------------------------

class FakeGitLab:
    def __init__(self) -> None:
        self.mrs: list[dict[str, Any]] = []
        self.calls: list[tuple[str, str]] = []
        self.rate = False
        self.pipeline_status = "failed"

    def __call__(self, method: str, url: str, headers: dict[str, str], body: dict[str, Any] | None):
        self.calls.append((method, url))
        assert headers["PRIVATE-TOKEN"] == TOKEN
        if self.rate:
            return 429, None
        if method == "GET" and "/merge_requests?" in url:
            return 200, list(self.mrs)
        if method == "GET" and "/merge_requests/" in url:
            return (200, self.mrs[0]) if self.mrs else (404, None)
        if method == "POST" and url.endswith("/merge_requests"):
            mr = {"iid": 7, "web_url": "http://gl/mr/7", "source_branch": body["source_branch"],
                  "target_branch": body["target_branch"], "title": body["title"], "state": "opened", "sha": "a" * 40,
                  "description": body["description"]}
            self.mrs.append(mr)
            return 201, mr
        if method == "PUT":
            if url.endswith("/merge"):
                self.mrs[0]["state"] = "merged"
                self.mrs[0]["merged_at"] = "2026-10-13T10:00:00Z"
            elif "title" in body:
                self.mrs[0]["title"] = body["title"]
            elif "description" in body:
                self.mrs[0]["description"] = body["description"]
            return 200, self.mrs[0]
        if "/repository/branches/" in url:
            return (200, {"commit": {"id": "b" * 40}}) if "feature" in url else (404, None)
        if "/protected_branches/" in url:
            return (200, {}) if "develop" in url else (404, None)
        if "/pipelines?" in url:
            return 200, [{"id": 5, "sha": "a" * 40, "status": self.pipeline_status, "web_url": "u"},
                         {"id": 4, "sha": "c" * 40, "status": "success"}]
        if "scope[]=failed" in url:
            return 200, [{"id": 9, "name": "unit", "stage": "test", "status": "failed"}]
        if url.endswith("/trace"):
            return 200, "FAILED test\npassword = 'S3cretValue99!x'\n"
        if url.endswith("/retry"):
            return 201, {"id": 5, "sha": "a" * 40, "status": "pending"}
        return 404, None


CFG = GitLabConfig("https://gl.example", "grp/proj", "GL_TOKEN")


def adapters(fake: FakeGitLab):
    environ = {"GL_TOKEN": TOKEN}
    return GitLabScm(CFG, environ, fake), GitLabCi(CFG, environ, fake)


def test_contract_and_no_duplicate_mr_after_restart() -> None:
    fake = FakeGitLab()
    scm, ci = adapters(fake)
    assert contract_problems(scm, ci) == []
    first = scm.create_change_request("feature/us-1", "develop", "Titulo", "desc")
    second = scm.create_change_request("feature/us-1", "develop", "Titulo", "desc")
    assert first.id == second.id and first.draft
    assert sum(1 for m, u in fake.calls if m == "POST" and u.endswith("/merge_requests")) == 1
    assert fake.mrs[0]["title"].startswith("Draft: ")


def test_gitlab_merge_requires_approved_head_and_verifies_remote_state() -> None:
    fake = FakeGitLab()
    scm, _ = adapters(fake)
    mr = scm.create_change_request("feature/us-1", "develop", "Titulo", "desc")

    merged = scm.merge_change_request(mr.id, "a" * 40)

    assert merged.state == "merged"
    assert fake.mrs[0]["title"] == "Titulo"
    assert any(url.endswith("/merge_requests/7/merge") for method, url in fake.calls if method == "PUT")
    assert scm.merge_change_request(mr.id, "a" * 40).state == "merged"


def test_gitlab_merge_rejects_head_sha_changed_after_approval() -> None:
    fake = FakeGitLab()
    scm, _ = adapters(fake)
    mr = scm.create_change_request("feature/us-1", "develop", "Titulo", "desc")
    fake.mrs[0]["sha"] = "b" * 40

    with pytest.raises(WorkItemUnavailable, match="cambió desde la aprobación"):
        scm.merge_change_request(mr.id, "a" * 40)


def test_mr_description_is_redacted_and_ci_logs_too() -> None:
    fake = FakeGitLab()
    scm, ci = adapters(fake)
    scm.create_change_request("feature/us-1", "develop", "T", "clave password = 'S3cretValue99!x'")
    assert "S3cretValue99" not in fake.mrs[0]["description"]
    jobs = ci.failed_jobs("5")
    assert jobs and "S3cretValue99" not in jobs[0].log


def test_pipeline_correlated_by_sha_and_errors() -> None:
    fake = FakeGitLab()
    scm, ci = adapters(fake)
    assert ci.pipeline_for_sha("feature/us-1", "a" * 40).id == "5"
    assert ci.pipeline_for_sha("feature/us-1", "d" * 40) is None
    fake.rate = True
    with pytest.raises(RateLimited):
        ci.pipeline_for_sha("feature/us-1", "a" * 40)
    with pytest.raises(WorkItemUnavailable, match="GL_TOKEN"):
        GitLabCi(CFG, {}, fake).pipeline_for_sha("b", "a")
    fake.rate = False
    assert scm.remote_head("nope") is None


def _gitlab_env(repo: Path, monkeypatch: pytest.MonkeyPatch, fake: FakeGitLab) -> None:
    (repo / ".devkit" / "environments").mkdir(parents=True)
    (repo / ".devkit" / "environments" / "dev.yaml").write_text(yaml.safe_dump(
        {"provider": "gitlab", "gitlab": {"url": "https://gl.example", "project": "grp/proj", "token_ref": "GL_TOKEN"}}))
    monkeypatch.setenv("GL_TOKEN", TOKEN)
    monkeypatch.setattr(int_cmd, "TRANSPORT", fake)


def test_cli_mr_and_ci_flow(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    repo, run = env["repo"], env["run"]
    fake = FakeGitLab()
    _gitlab_env(repo, monkeypatch, fake)
    desc = tmp_path / "d.md"
    desc.write_text("hola")
    args = ("integration", "mr", run, "--branch", "feature/us-1", "--title", "T", "--description-file", str(desc),
            "--project-dir", str(repo))
    assert invoke(*args, "--evidence").exit_code == 0
    assert invoke(*args).exit_code == 0
    assert len(fake.mrs) == 1
    assert env["service"].find_action(run, "mr:feature/us-1") is not None
    status = invoke("integration", "ci", "status", "--branch", "feature/us-1", "--sha", "a" * 40,
                    "--project-dir", str(repo), "--evidence")
    assert status.exit_code == 1 and '"status": "failed"' in status.output
    fails = invoke("integration", "ci", "failures", "--branch", "feature/us-1", "--sha", "a" * 40,
                   "--project-dir", str(repo))
    assert fails.exit_code == 0 and "product_code" in fails.output and "S3cretValue99" not in fails.output
    retry = ["integration", "ci", "retry", run, "--branch", "feature/us-1", "--sha", "a" * 40, "--project-dir", str(repo)]
    assert invoke(*retry).exit_code == 0
    assert invoke(*retry).exit_code != 0


def test_cli_merge_requires_user_approval_and_green_ci_for_approved_sha(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, run = env["repo"], env["run"]
    fake = FakeGitLab()
    fake.pipeline_status = "success"
    _gitlab_env(repo, monkeypatch, fake)
    scm, _ = adapters(fake)
    mr = scm.create_change_request("feature/us-1", "develop", "T", "desc")

    current = env["service"].get(run)
    current.current_state = "INT.MERGE"
    env["service"].store.save(current, current.version)
    env["service"].record_action(run, "mr", "mr:feature/us-1", mr.id, mr.url)

    result = invoke(
        "integration", "merge", run, "--branch", "feature/us-1", "--target", "develop",
        "--approved-sha", "a" * 40, "--user-approved", "--project-dir", str(repo), "--evidence",
    )

    assert result.exit_code == 0, result.output
    assert '"gate_id": "merge_verified"' in result.output
    assert env["service"].get(run).merge_result["verified"] is True
    assert env["service"].find_action(run, f"merge:feature/us-1:{'a' * 40}") is not None
    assert scm.get_change_request(mr.id).state == "merged"


def test_cli_merge_refuses_without_user_approval(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    repo, run = env["repo"], env["run"]
    fake = FakeGitLab()
    _gitlab_env(repo, monkeypatch, fake)
    scm, _ = adapters(fake)
    mr = scm.create_change_request("feature/us-1", "develop", "T", "desc")
    current = env["service"].get(run)
    current.current_state = "INT.MERGE"
    env["service"].store.save(current, current.version)
    env["service"].record_action(run, "mr", "mr:feature/us-1", mr.id, mr.url)

    result = invoke(
        "integration", "merge", run, "--branch", "feature/us-1", "--approved-sha", "a" * 40,
        "--project-dir", str(repo),
    )

    assert result.exit_code != 0
    assert fake.mrs[0]["state"] == "opened"


def test_cli_merge_refuses_when_latest_ci_is_not_green(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    repo, run = env["repo"], env["run"]
    fake = FakeGitLab()
    _gitlab_env(repo, monkeypatch, fake)
    scm, _ = adapters(fake)
    mr = scm.create_change_request("feature/us-1", "develop", "T", "desc")
    current = env["service"].get(run)
    current.current_state = "INT.MERGE"
    env["service"].store.save(current, current.version)
    env["service"].record_action(run, "mr", "mr:feature/us-1", mr.id, mr.url)

    result = invoke(
        "integration", "merge", run, "--branch", "feature/us-1", "--target", "develop",
        "--approved-sha", "a" * 40, "--user-approved", "--project-dir", str(repo),
    )

    assert result.exit_code != 0 and "CI no está verde" in result.output
    assert fake.mrs[0]["state"] == "opened"


def test_protection_block(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    repo, run = env["repo"], env["run"]
    _gitlab_env(repo, monkeypatch, FakeGitLab())
    desc = tmp_path / "d.md"
    desc.write_text("x")
    out = invoke("integration", "mr", run, "--branch", "feature/us-1", "--target", "release", "--title", "T",
                 "--description-file", str(desc), "--protection", "block", "--project-dir", str(repo))
    assert out.exit_code == 1 and "no está protegida" in out.output


# -- clasificador y reparación -------------------------------------------------------

@pytest.mark.parametrize("log,category", [
    ("connection reset by peer", "transient"),
    ("AssertionError: expected 1", "product_code"),
    ("gitleaks found a secret detection issue", "security"),
    ("no space left on device", "infrastructure"),
    ("algo raro", "unknown"),
])
def test_classifier(log: str, category: str) -> None:
    assert classify("job", "test", log)["category"] == category


def test_classifier_protected_scope_and_blocking_actions() -> None:
    result = classify("lint", "test", "error in .gitlab-ci.yml line 3", [".gitlab-ci.yml"])
    assert result["category"] == "protected_scope" and result["action"] == "blocked"
    assert classify("x", "y", "no space left")["action"] == "blocked"


def test_repair_journal_limit_and_same_cause(tmp_path: Path) -> None:
    journal = RepairJournal(tmp_path, 3)
    fields = {"gate": "unit", "root_cause": "NPE en A", "hypothesis": "h", "change": "c", "evidence": "e", "result": "failed"}
    journal.record(**fields)
    journal.record(**fields)
    assert journal.status()["escalate"]
    with pytest.raises(PolicyViolation):
        journal.record(**fields)


def test_repair_status_gate_rejects_relaxation(env: dict[str, Any]) -> None:
    repo, run = env["repo"], env["run"]
    run_dir = repo / ".devkit" / "runs" / run
    RepairJournal(run_dir).record(gate="unit", root_cause="r", hypothesis="h", change="c", evidence="e",
                                  result="passed")
    ok = invoke("integration", "repair", "status", run, "--project-dir", str(repo), "--evidence")
    assert ok.exit_code == 0 and '"repair_verified"' in ok.output
    (repo / ".gitlab-ci.yml").write_text("allow_failure: true\n")
    git(repo, "add", ".gitlab-ci.yml")
    bad = invoke("integration", "repair", "status", run, "--check-no-relaxation", "--base", "develop",
                 "--project-dir", str(repo))
    assert bad.exit_code == 1


def test_mr_template_sections_and_redaction() -> None:
    text = render_mr("run-1", "feature/x", "a" * 40, "sha256:1", [{"id": "u1", "title": "t", "ac_refs": ["AC-1"],
                     "status": "done"}], ["tests ok"], ["usar X"], [], work_item="US-1")
    for section in ("## Resumen", "## Decisiones", "## Riesgos", "## Validación", "## Límites conocidos", "AC-1"):
        assert section in text
    assert "S3cretValue99" not in render_mr("r", "b", "s", None, [], ["password = 'S3cretValue99!x'"], [], [])


def test_render_mr_cli(env: dict[str, Any]) -> None:
    out = invoke("integration", "render-mr", env["run"], "--branch", "feature/us-1", "--validation", "ok",
                 "--project-dir", str(env["repo"]))
    assert out.exit_code == 0 and "## Cambios" in out.output
