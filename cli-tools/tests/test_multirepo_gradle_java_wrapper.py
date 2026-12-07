from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner
from devtools.cli import main
from devtools.runtime import (
    baseline,
    gaterun,
    generated_output,
    multirepo,
    multirepo_gates,
)
from devtools.runtime.baseline import BaselineCommand
from devtools.runtime.errors import PolicyViolation, ValidationError
from devtools.runtime.models import RunState
from devtools.runtime.projectconfig import load_settings
from devtools.runtime.store import FileStateStore

WRAPPER_JVM = ["-Xmx64m", "-Xms64m", "-Dorg.gradle.appname=gradlew"]
DIST_HASHES = {"8.11.1": "bpt9gzteqjrbo1mjrsomdt32c", "8.14.6": "aynuqaj6iwevsbr5c5qdwq08s"}


def wrapper(root: Path, jar_bytes: bytes | None = None) -> tuple[Path, Path]:
    script = root / "gradlew"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        "#!/bin/sh\nDEFAULT_JVM_OPTS='\"-Xmx64m\" \"-Xms64m\"'\n"
        "printf ran > wrapper-was-run\nexit 99\n", encoding="utf-8",
    )
    script.chmod(0o755)
    jar = root / "gradle" / "wrapper" / "gradle-wrapper.jar"
    jar.parent.mkdir(parents=True, exist_ok=True)
    if jar_bytes is None:
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("org/gradle/wrapper/GradleWrapperMain.class", b"synthetic class")
    else:
        jar.write_bytes(jar_bytes)
    return script, jar


def java_home(root: Path) -> Path:
    java = root / "java home" / "bin" / "java"
    java.parent.mkdir(parents=True, exist_ok=True)
    java.write_text("not actually executed", encoding="utf-8")
    java.chmod(0o755)
    return java


def cached_distribution(jar: Path, home: Path, version: str = "8.14.6") -> tuple[Path, Path, Path]:
    filename = f"gradle-{version}-bin.zip"
    jar.with_suffix(".properties").write_text(
        "distributionBase=GRADLE_USER_HOME\n"
        "distributionPath=wrapper/dists\n"
        f"distributionUrl=https\\://services.gradle.org/distributions/{filename}\n"
        "zipStoreBase=GRADLE_USER_HOME\nzipStorePath=wrapper/dists\n", encoding="ascii",
    )
    cache = home / "wrapper" / "dists" / filename.removesuffix(".zip") / DIST_HASHES[version]
    library = cache / f"gradle-{version}" / "lib"
    library.mkdir(parents=True)
    marker = cache / f"{filename}.ok"
    marker.touch()
    launcher = library / f"gradle-launcher-{version}.jar"
    with zipfile.ZipFile(launcher, "w") as archive:
        archive.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")
        archive.writestr("org/gradle/launcher/bootstrap/EntryPoint.class", b"synthetic class")
    return cache, marker, launcher


def completed(argv: list[str], **_kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(argv, 0, stdout="Gradle test version\n", stderr="")


@pytest.mark.parametrize(("literal", "options"), [
    ("", []),
    ('"-Xmx64m" "-Xms64m"', ["-Xmx64m", "-Xms64m"]),
    ('-Dfile.encoding=UTF-8 "-Xmx64m" "-Xms64m"', ["-Dfile.encoding=UTF-8", "-Xmx64m", "-Xms64m"]),
    ('"-Dlabel=hello world" "-Xmx64m"', ["-Dlabel=hello world", "-Xmx64m"]),
])
def test_literal_wrapper_jvm_options_and_appname_are_preserved(
    tmp_path: Path, monkeypatch, literal: str, options: list[str],
) -> None:
    script, jar = wrapper(tmp_path)
    script.write_text("#!/bin/sh\nDEFAULT_JVM_OPTS='" + literal + "'\nexit 99\n", encoding="utf-8")
    java = java_home(tmp_path)
    calls = []
    monkeypatch.setattr(baseline.subprocess, "run", lambda argv, **kw: calls.append((argv, kw)) or completed(argv))

    result = baseline._run_one(
        BaselineCommand("test", ("./gradlew", "test", "--tests", "a b")), tmp_path,
        {"JAVA_HOME": str(java.parent.parent)}, gradle_java_wrapper=True,
    )
    expected = [str(java), *options, "-Dorg.gradle.appname=gradlew", "-classpath", str(jar),
                "org.gradle.wrapper.GradleWrapperMain", "test", "--tests", "a b"]
    assert result["outcome"] == "passed"
    assert result["execution"]["argv"] == expected
    assert calls[0][0] == expected
    assert not calls[0][1].get("shell", False)


@pytest.mark.parametrize("assignment", [
    "DEFAULT_JVM_OPTS=\"-Xmx64m $HOME\"",
    "DEFAULT_JVM_OPTS='-Xmx64m $(touch marker)'",
    "DEFAULT_JVM_OPTS='-Xmx64m `touch marker`'",
    "DEFAULT_JVM_OPTS='-Xmx64m'; touch marker",
    "DEFAULT_JVM_OPTS='\"-Xmx64m'",
    "DEFAULT_JVM_OPTS='-Dkey=foo\\ bar'",
    "DEFAULT_JVM_OPTS='-Dkey=\"value\"'",
    "DEFAULT_JVM_OPTS='-Xmx64m'\nDEFAULT_JVM_OPTS='-Xms64m'",
    "DEFAULT_JVM_OPTS='-Xmx64m'\nDEFAULT_JVM_OPTS+='-Xms64m'",
    "export DEFAULT_JVM_OPTS='-Xmx64m'",
    "DEFAULT_JVM_OPTS='@jvm-options-file'",
    "# DEFAULT_JVM_OPTS='-Xmx64m'",
])
def test_ambiguous_or_dynamic_wrapper_options_are_rejected_without_execution(
    tmp_path: Path, monkeypatch, assignment: str,
) -> None:
    script, _jar = wrapper(tmp_path)
    script.write_text("#!/bin/sh\n" + assignment + "\nexit 99\n", encoding="utf-8")
    java = java_home(tmp_path)
    monkeypatch.setattr(baseline.subprocess, "run", lambda *_a, **_kw: pytest.fail("unexpected process"))

    result = baseline._run_one(
        BaselineCommand("test", ("./gradlew", "test")), tmp_path,
        {"JAVA_HOME": str(java.parent.parent)}, gradle_java_wrapper=True,
    )
    assert result["outcome"] == "not_runnable"
    assert "DEFAULT_JVM_OPTS" in result["output_tail"]
    assert result["execution"]["argv"] is None
    assert not (tmp_path / "marker").exists()


def test_offline_cli_requires_java_wrapper_mode(tmp_path: Path) -> None:
    result = CliRunner().invoke(main, [
        "multirepo", "gate", "run-test", "baseline_report", "--repo", "api",
        "--project-dir", str(tmp_path), "--gradle-offline",
    ])
    assert result.exit_code != 0
    assert "requiere --gradle-java-wrapper" in result.output


def test_cli_explains_manual_verification_and_offline_scope() -> None:
    result = CliRunner().invoke(main, ["multirepo", "gate", "--help"])
    text = " ".join(result.output.split())
    assert result.exit_code == 0
    assert "verificar manualmente que no haya otras personalizaciones" in text
    assert "--gradle-offline" in text and "requiere --gradle-java-wrapper" in text


@pytest.mark.parametrize("version", ["8.11.1", "8.14.6"])
def test_offline_uses_exact_cached_distribution_and_keeps_all_arguments(
    tmp_path: Path, monkeypatch, version: str,
) -> None:
    _script, jar = wrapper(tmp_path / "checkout")
    java = java_home(tmp_path)
    home = tmp_path / "gradle home"
    _cache, marker, launcher = cached_distribution(jar, home, version)
    calls = []
    monkeypatch.setattr(baseline.subprocess, "run", lambda argv, **kw: calls.append((argv, kw)) or completed(argv))
    args = ("./gradlew", "test", "--tests", "a b", "--", "task-with-dashes")

    result = baseline._run_one(
        BaselineCommand("test", args, timeout=77), jar.parents[2],
        {"JAVA_HOME": str(java.parent.parent), "GRADLE_USER_HOME": str(home)},
        gradle_java_wrapper=True, gradle_offline=True,
    )
    expected = [str(java), *WRAPPER_JVM, "-classpath", str(jar), "org.gradle.wrapper.GradleWrapperMain",
                "--offline", *args[1:]]
    assert result["outcome"] == "passed"
    assert result["argv"] == list(args)
    assert result["execution"]["argv"] == expected
    assert calls[0][0] == expected
    assert calls[0][1]["timeout"] == 77 and not calls[0][1].get("shell", False)
    preflight = result["execution"]["offline_preflight"]
    assert preflight["status"] == "ready"
    assert preflight["marker"] == str(marker)
    assert preflight["launcher"] == str(launcher)
    assert preflight["home_source"] == "GRADLE_USER_HOME"
    assert not (jar.parents[2] / "wrapper-was-run").exists()


@pytest.mark.parametrize("problem", [
    "missing_marker", "missing_distribution", "multiple_directories", "missing_launcher",
    "multiple_launchers", "corrupt_launcher", "missing_launcher_class", "wrong_distribution",
])
def test_offline_blocks_incomplete_or_wrong_cache_before_java(
    tmp_path: Path, monkeypatch, problem: str,
) -> None:
    _script, jar = wrapper(tmp_path / "checkout")
    java = java_home(tmp_path)
    home = tmp_path / "gradle-home"
    cache, marker, launcher = cached_distribution(jar, home)
    if problem == "missing_marker":
        marker.unlink()
        (cache / "gradle-8.14.6-bin.zip").write_bytes(b"archive not installed")
    elif problem == "missing_distribution":
        shutil.rmtree(launcher.parents[1])
    elif problem == "multiple_directories":
        (cache / "extra-dir").mkdir()
    elif problem == "missing_launcher":
        launcher.unlink()
    elif problem == "multiple_launchers":
        (launcher.parent / "gradle-launcher-extra.jar").touch()
    elif problem == "corrupt_launcher":
        launcher.write_bytes(b"not a zip")
    elif problem == "missing_launcher_class":
        with zipfile.ZipFile(launcher, "w") as archive:
            archive.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")
    else:
        properties = jar.with_suffix(".properties")
        properties.write_text(
            properties.read_text(encoding="ascii").replace("8.14.6", "8.11.1"), encoding="ascii",
        )
    monkeypatch.setattr(baseline.subprocess, "run", lambda *_a, **_kw: pytest.fail("unexpected Java process"))

    result = baseline._run_one(
        BaselineCommand("test", ("./gradlew", "test")), jar.parents[2],
        {"JAVA_HOME": str(java.parent.parent), "GRADLE_USER_HOME": str(home)},
        gradle_java_wrapper=True, gradle_offline=True,
    )
    assert result["outcome"] == "not_runnable"
    assert result["execution"]["argv"] is None
    assert result["execution"]["offline_preflight"]["status"] == "blocked"
    assert "offline:" in result["output_tail"]


@pytest.mark.parametrize("extra", [
    ("-g", "somewhere"), ("-qg/somewhere",), ("--gradle-user-home=/somewhere",),
    ("-Dgradle.user.home=/somewhere",), ("-qDuser.home=/somewhere",),
    ("--system-prop=user.home=/somewhere",),
    ("--no-offline",), ("--offline=false",),
])
def test_offline_rejects_cache_overrides_or_conflicting_options(
    tmp_path: Path, monkeypatch, extra: tuple[str, ...],
) -> None:
    _script, jar = wrapper(tmp_path / "checkout")
    java = java_home(tmp_path)
    home = tmp_path / "gradle-home"
    cached_distribution(jar, home)
    monkeypatch.setattr(baseline.subprocess, "run", lambda *_a, **_kw: pytest.fail("unexpected Java process"))

    result = baseline._run_one(
        BaselineCommand("test", ("./gradlew", "test", *extra)), jar.parents[2],
        {"JAVA_HOME": str(java.parent.parent), "GRADLE_USER_HOME": str(home)},
        gradle_java_wrapper=True, gradle_offline=True,
    )
    assert result["outcome"] == "not_runnable"
    assert result["execution"]["offline_preflight"]["status"] == "blocked"
    assert "offline:" in result["output_tail"]


@pytest.mark.parametrize("option", ["-Duser.home=/other", "-Dgradle.user.home=/other", "-javaagent:/agent.jar"])
def test_offline_rejects_unverified_jvm_options(tmp_path: Path, monkeypatch, option: str) -> None:
    script, jar = wrapper(tmp_path / "checkout")
    script.write_text(f"#!/bin/sh\nDEFAULT_JVM_OPTS='{option}'\n", encoding="utf-8")
    java = java_home(tmp_path)
    home = tmp_path / "gradle-home"
    cached_distribution(jar, home)
    monkeypatch.setattr(baseline.subprocess, "run", lambda *_a, **_kw: pytest.fail("unexpected Java process"))

    result = baseline._run_one(
        BaselineCommand("test", ("./gradlew", "test")), jar.parents[2],
        {"JAVA_HOME": str(java.parent.parent), "GRADLE_USER_HOME": str(home)},
        gradle_java_wrapper=True, gradle_offline=True,
    )
    assert result["outcome"] == "not_runnable"
    assert "DEFAULT_JVM_OPTS" in result["output_tail"]


@pytest.mark.parametrize("properties", [
    (b"distributionUrl=https\\://services.gradle.org/distributions/gradle-8.14.6-bin.zip\n"
     b"distributionUrl=https\\://services.gradle.org/distributions/gradle-8.11.1-bin.zip\n"),
    (b"distributionPath=somewhere-else\ndistributionUrl=https\\://services.gradle.org/distributions/"
     b"gradle-8.14.6-bin.zip\n"),
    b"distributionUrl=https\\://services.gradle.org/distributions/gradle-8.14.6-bin.zip\x85#ambiguous\n",
    b"distribution\\u0055rl=https\\://services.gradle.org/distributions/gradle-8.14.6-bin.zip\n",
])
def test_offline_rejects_ambiguous_properties_without_executing_java(
    tmp_path: Path, monkeypatch, properties: bytes,
) -> None:
    _script, jar = wrapper(tmp_path / "checkout")
    java = java_home(tmp_path)
    home = tmp_path / "gradle-home"
    cached_distribution(jar, home)
    jar.with_suffix(".properties").write_bytes(properties)
    monkeypatch.setattr(baseline.subprocess, "run", lambda *_a, **_kw: pytest.fail("unexpected Java process"))

    result = baseline._run_one(
        BaselineCommand("test", ("./gradlew", "test")), jar.parents[2],
        {"JAVA_HOME": str(java.parent.parent), "GRADLE_USER_HOME": str(home)},
        gradle_java_wrapper=True, gradle_offline=True,
    )
    assert result["outcome"] == "not_runnable"
    assert result["execution"]["offline_preflight"]["status"] == "blocked"
    assert "offline:" in result["output_tail"]


@pytest.mark.parametrize("problem", ["missing_properties", "symlink_jar", "empty_home"])
def test_offline_rejects_unverifiable_layout(tmp_path: Path, monkeypatch, problem: str) -> None:
    _script, jar = wrapper(tmp_path / "checkout")
    java = java_home(tmp_path)
    home = tmp_path / "gradle-home"
    cached_distribution(jar, home)
    env = {"JAVA_HOME": str(java.parent.parent), "GRADLE_USER_HOME": str(home)}
    if problem == "missing_properties":
        jar.with_suffix(".properties").unlink()
    elif problem == "symlink_jar":
        target = jar.with_name("actual-wrapper.jar")
        jar.rename(target)
        jar.symlink_to(target.name)
    else:
        env["GRADLE_USER_HOME"] = ""
    monkeypatch.setattr(baseline.subprocess, "run", lambda *_a, **_kw: pytest.fail("unexpected Java process"))

    result = baseline._run_one(
        BaselineCommand("test", ("./gradlew", "test")), jar.parents[2], env,
        gradle_java_wrapper=True, gradle_offline=True,
    )
    assert result["outcome"] == "not_runnable"
    assert result["execution"]["offline_preflight"]["status"] == "blocked"
    assert "offline:" in result["output_tail"]


def test_offline_probes_java_user_home_when_gradle_home_is_unset(tmp_path: Path, monkeypatch) -> None:
    _script, jar = wrapper(tmp_path / "checkout")
    java = java_home(tmp_path)
    user_home = tmp_path / "jvm-user"
    cached_distribution(jar, user_home / ".gradle")
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        if argv[1:] == ["-XshowSettings:properties", "-version"]:
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr=f"    user.home = {user_home}\n")
        return completed(argv)

    monkeypatch.setattr(baseline.subprocess, "run", run)
    result = baseline._run_one(
        BaselineCommand("test", ("./gradlew", "test")), jar.parents[2],
        {"JAVA_HOME": str(java.parent.parent), "HOME": str(tmp_path / "different-shell-home")},
        gradle_java_wrapper=True, gradle_offline=True,
    )
    assert result["outcome"] == "passed"
    preflight = result["execution"]["offline_preflight"]
    assert preflight["home_source"] == "java.user.home"
    assert preflight["gradle_user_home"] == str(user_home / ".gradle")
    assert preflight["java_user_home_probe"] == {
        "argv": [str(java), "-XshowSettings:properties", "-version"], "outcome": "passed", "exit_code": 0,
    }
    assert len(calls) == 2 and all(not kwargs.get("shell", False) for _, kwargs in calls)
    assert calls[1][0] == result["execution"]["argv"]


def test_offline_probe_failure_never_launches_the_wrapper(tmp_path: Path, monkeypatch) -> None:
    _script, jar = wrapper(tmp_path / "checkout")
    java = java_home(tmp_path)
    cached_distribution(jar, tmp_path / "unused-home")
    calls = []

    def run(argv, **_kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="no settings")

    monkeypatch.setattr(baseline.subprocess, "run", run)
    result = baseline._run_one(
        BaselineCommand("test", ("./gradlew", "test")), jar.parents[2],
        {"JAVA_HOME": str(java.parent.parent)}, gradle_java_wrapper=True, gradle_offline=True,
    )
    assert result["outcome"] == "not_runnable"
    assert "user.home" in result["output_tail"]
    assert calls == [[str(java), "-XshowSettings:properties", "-version"]]
    assert result["execution"]["offline_preflight"]["java_user_home_probe"]["outcome"] == "failed"


def test_offline_leaves_non_gradle_commands_unchanged(tmp_path: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(baseline.subprocess, "run", lambda argv, **kw: calls.append((argv, kw)) or completed(argv))
    command = BaselineCommand("other", (sys.executable, "-c", "print('not Gradle')"))
    result = baseline._run_one(command, tmp_path, {}, gradle_java_wrapper=True, gradle_offline=True)
    assert result["outcome"] == "passed"
    assert result["execution"] == {"mode": "direct", "argv": list(command.argv)}
    assert calls[0][0] == list(command.argv)


def test_default_keeps_configured_wrapper_and_opt_in_preserves_arguments(tmp_path: Path, monkeypatch) -> None:
    script, jar = wrapper(tmp_path)
    java = java_home(tmp_path)
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return completed(argv)

    monkeypatch.setattr(baseline.subprocess, "run", run)
    args = ("./gradlew", "test", "--tests", "name with spaces", "-Dsample=a b", "--no-daemon")
    command = BaselineCommand("test", args, timeout=77)
    env = {"JAVA_HOME": str(java.parent.parent), "PATH": "/usr/bin"}

    default = baseline._run_one(command, tmp_path, env)
    assert calls[-1][0] == [str(script), *args[1:]]
    assert "execution" not in default

    direct = baseline._run_one(command, tmp_path, env, gradle_java_wrapper=True)
    expected = [str(java), *WRAPPER_JVM, "-classpath", str(jar), "org.gradle.wrapper.GradleWrapperMain", *args[1:]]
    assert direct["argv"] == list(args)
    assert direct["execution"] == {"mode": "gradle_java_wrapper", "argv": expected}
    assert calls[-1][0] == expected
    assert calls[-1][1]["cwd"] == tmp_path
    assert calls[-1][1]["timeout"] == 77
    assert not calls[-1][1].get("shell", False)
    assert not (tmp_path / "wrapper-was-run").exists()


def test_java_from_path_and_non_gradle_command_keep_provenance(tmp_path: Path, monkeypatch) -> None:
    _, jar = wrapper(tmp_path / "module with spaces")
    java = tmp_path / "bin" / "java"
    java.parent.mkdir()
    java.write_text("not actually executed", encoding="utf-8")
    java.chmod(0o755)
    calls = []
    monkeypatch.setattr(baseline.subprocess, "run", lambda argv, **kw: calls.append((argv, kw)) or completed(argv))

    command = BaselineCommand("test", ("./module with spaces/gradlew", "test", "--tests", "x y"))
    result = baseline._run_one(command, tmp_path, {"PATH": str(java.parent)}, gradle_java_wrapper=True)
    assert result["execution"] == {
        "mode": "gradle_java_wrapper",
        "argv": [str(java), *WRAPPER_JVM, "-classpath", str(jar), "org.gradle.wrapper.GradleWrapperMain",
                 "test", "--tests", "x y"],
    }

    ordinary = BaselineCommand("other", (sys.executable, "-c", "print('ok')"))
    result = baseline._run_one(ordinary, tmp_path, {"PATH": str(java.parent)}, gradle_java_wrapper=True)
    assert result["execution"] == {"mode": "direct", "argv": list(ordinary.argv)}
    assert calls[-1][0] == list(ordinary.argv)
    assert all(not kwargs.get("shell", False) for _, kwargs in calls)


def test_relative_path_entries_are_resolved_from_worktree(tmp_path: Path, monkeypatch) -> None:
    checkout, caller = tmp_path / "checkout", tmp_path / "caller"
    checkout.mkdir()
    caller.mkdir()
    _, jar = wrapper(checkout / "tools")
    java = checkout / "bin" / "java"
    java.parent.mkdir()
    java.write_text("synthetic binary", encoding="utf-8")
    java.chmod(0o755)
    wrong_java = caller / "bin" / "java"
    wrong_java.parent.mkdir()
    wrong_java.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    wrong_java.chmod(0o755)
    monkeypatch.chdir(caller)
    monkeypatch.setattr(baseline.subprocess, "run", completed)

    result = baseline._run_one(BaselineCommand("test", ("gradlew", "test")), checkout,
                               {"PATH": os.pathsep.join(("tools", "bin"))}, gradle_java_wrapper=True)
    assert result["outcome"] == "passed"
    assert result["execution"]["argv"] == [
        str(java), *WRAPPER_JVM, "-classpath", str(jar), "org.gradle.wrapper.GradleWrapperMain", "test",
    ]


@pytest.mark.parametrize("missing", ["jar", "invalid_jar", "missing_main", "java_home", "java_path", "script"])
def test_missing_wrapper_or_java_is_explicit_and_never_runs_script(
    tmp_path: Path, monkeypatch, missing: str,
) -> None:
    script, jar = wrapper(tmp_path)
    java = java_home(tmp_path)
    env = {"JAVA_HOME": str(java.parent.parent), "PATH": str(java.parent)}
    if missing == "jar":
        jar.unlink()
    elif missing == "invalid_jar":
        jar.write_bytes(b"not a jar")
    elif missing == "missing_main":
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("unrelated.class", b"not the wrapper")
    elif missing == "java_home":
        env["JAVA_HOME"] = str(tmp_path / "missing home")
    elif missing == "java_path":
        env.pop("JAVA_HOME")
        env["PATH"] = str(tmp_path / "missing bin")
    else:
        script.unlink()
    monkeypatch.setattr(baseline.subprocess, "run", lambda *_a, **_kw: pytest.fail("unexpected process"))

    result = baseline._run_one(BaselineCommand("test", ("./gradlew", "test")), tmp_path, env,
                               gradle_java_wrapper=True)
    assert result["outcome"] == "not_runnable"
    assert result["execution"] == {"mode": "gradle_java_wrapper", "argv": None}
    assert {"jar": "gradle-wrapper.jar", "invalid_jar": "inválido", "missing_main": "GradleWrapperMain",
            "java_home": "JAVA_HOME", "java_path": "java",
            "script": "gradlew"}[missing] in result["output_tail"]


def test_java_shebang_is_rejected_without_executing_it(tmp_path: Path, monkeypatch) -> None:
    wrapper(tmp_path)
    java = java_home(tmp_path)
    java.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    monkeypatch.setattr(baseline.subprocess, "run", lambda *_a, **_kw: pytest.fail("unexpected process"))
    result = baseline._run_one(
        BaselineCommand("test", ("./gradlew", "test")), tmp_path, {"JAVA_HOME": str(java.parent.parent)},
        gradle_java_wrapper=True,
    )
    assert result["outcome"] == "not_runnable"
    assert "java no puede ser un script" in result["output_tail"]
    assert result["execution"]["argv"] is None


def test_failed_and_timed_out_execution_keeps_real_argv(tmp_path: Path, monkeypatch) -> None:
    _, jar = wrapper(tmp_path)
    java = java_home(tmp_path)
    env = {"JAVA_HOME": str(java.parent.parent)}
    command = BaselineCommand("test", ("./gradlew", "test"))
    expected = [str(java), *WRAPPER_JVM, "-classpath", str(jar), "org.gradle.wrapper.GradleWrapperMain", "test"]
    monkeypatch.setattr(
        baseline.subprocess, "run",
        lambda argv, **_kw: subprocess.CompletedProcess(argv, 3, stdout="", stderr="failure"),
    )
    failed = baseline._run_one(command, tmp_path, env, gradle_java_wrapper=True)
    assert failed["outcome"] == "failed"
    assert failed["execution"]["argv"] == expected

    def timeout(argv, **_kw):
        raise subprocess.TimeoutExpired(argv, 1, output=b"partial")

    monkeypatch.setattr(baseline.subprocess, "run", timeout)
    timed_out = baseline._run_one(command, tmp_path, env, gradle_java_wrapper=True)
    assert timed_out["outcome"] == "timeout"
    assert timed_out["execution"]["argv"] == expected


def test_baseline_runs_all_configured_commands_and_scrubs_environment(tmp_path: Path, monkeypatch) -> None:
    _, jar = wrapper(tmp_path)
    java = java_home(tmp_path)
    calls = []
    monkeypatch.setattr(baseline.subprocess, "run", lambda argv, **kw: calls.append((argv, kw)) or completed(argv))

    class NoGit:
        def available(self):
            return False

    commands = [
        BaselineCommand("first", ("./gradlew", "test", "--tests", "a b")),
        BaselineCommand("middle", (sys.executable, "-c", "print(2)")),
        BaselineCommand("last", ("./gradlew", "check", "-x", "test")),
    ]
    report = baseline.run_baseline(
        tmp_path, commands, {"JAVA_HOME": str(java.parent.parent), "PATH": "/usr/bin", "API_TOKEN": "secret"},
        git=NoGit(), gradle_java_wrapper=True,
    )
    prefix = [str(java), *WRAPPER_JVM, "-classpath", str(jar), "org.gradle.wrapper.GradleWrapperMain"]
    assert [call[0] for call in calls] == [
        [*prefix, "test", "--tests", "a b"], list(commands[1].argv), [*prefix, "check", "-x", "test"],
    ]
    assert [result["execution"]["mode"] for result in report["results"]] == [
        "gradle_java_wrapper", "direct", "gradle_java_wrapper",
    ]
    assert all("API_TOKEN" not in kwargs["env"] and not kwargs.get("shell", False) for _, kwargs in calls)
    assert report["status"] == "green"


def test_default_gate_keeps_original_version_probe_and_result_schema(tmp_path: Path, monkeypatch) -> None:
    script, _jar = wrapper(tmp_path)
    calls = []
    monkeypatch.setattr(baseline.subprocess, "run", lambda argv, **kw: calls.append((argv, kw)) or completed(argv))
    monkeypatch.setattr(gaterun, "gate_inputs_hash", lambda *_args: "sha256:test")
    spec = gaterun.GateSpec("build", (BaselineCommand("build", ("./gradlew", "assemble")),))

    report = gaterun.run_gate(tmp_path, "HEAD", spec)
    assert [call[0] for call in calls] == [[str(script), "--version"], [str(script), "assemble"]]
    assert "tool_version_probe" not in report and "execution" not in report["results"][0]
    assert report["status"] == "passed"


@pytest.mark.parametrize("gate", ["build", "static_analysis", "unit_tests", "coverage"])
def test_gradle_profile_gates_keep_all_tasks_and_do_not_probe_script(
    tmp_path: Path, monkeypatch, gate: str,
) -> None:
    _, jar = wrapper(tmp_path)
    java = java_home(tmp_path)
    junit = tmp_path / "build" / "test-results" / "test" / "TEST-example.xml"
    junit.parent.mkdir(parents=True)
    junit.write_text('<testsuite tests="1" failures="0" errors="0"/>', encoding="utf-8")
    coverage = tmp_path / "build" / "reports" / "jacoco" / "test" / "report.xml"
    coverage.parent.mkdir(parents=True)
    coverage.write_text(
        '<report><package name="p"><sourcefile name="A.kt"><line nr="1" ci="1"/>'
        "</sourcefile></package></report>", encoding="utf-8",
    )
    calls = []
    monkeypatch.setattr(baseline.subprocess, "run", lambda argv, **kw: calls.append((argv, kw)) or completed(argv))
    monkeypatch.setattr(gaterun, "gate_inputs_hash", lambda *_a, **_kw: "sha256:test")
    monkeypatch.setattr(gaterun, "added_lines", lambda *_a: {})
    spec = gaterun.load_gate_spec(tmp_path, gate, "backend-kotlin")

    report = gaterun.run_gate(tmp_path, "HEAD", spec, {"JAVA_HOME": str(java.parent.parent)},
                              gradle_java_wrapper=True)
    prefix = [str(java), *WRAPPER_JVM, "-classpath", str(jar), "org.gradle.wrapper.GradleWrapperMain"]
    assert report["status"] == "passed"
    assert calls[0][0] == [*prefix, "--version"]
    assert calls[1][0] == [*prefix, *spec.commands[0].argv[1:]]
    assert report["tool_version_probe"]["execution"]["argv"] == calls[0][0]
    assert report["results"][0]["execution"]["argv"] == calls[1][0]
    assert all(not kwargs.get("shell", False) for _, kwargs in calls)


@pytest.mark.parametrize("gate", ["baseline_report", "build", "static_analysis", "unit_tests", "coverage"])
def test_cli_forwards_explicit_options(tmp_path: Path, monkeypatch, gate: str) -> None:
    captured = {}

    def execute(*args, **kwargs):
        captured.update(kwargs)
        return {"status": "passed"}

    monkeypatch.setattr(multirepo_gates, "execute", execute)
    result = CliRunner().invoke(main, [
        "multirepo", "gate", "run-test", gate, "--repo", "api", "--project-dir", str(tmp_path),
        "--gradle-java-wrapper", "--gradle-offline", "--cleanup-generated-file", "docs/index.html",
    ])
    assert result.exit_code == 0, result.output
    assert captured["gradle_java_wrapper"] is True
    assert captured["gradle_offline"] is True
    assert captured["cleanup_generated_file"] == "docs/index.html"


def test_cli_default_options_remain_off(tmp_path: Path, monkeypatch) -> None:
    captured = {}

    def execute(*args, **kwargs):
        captured.update(kwargs)
        return {"status": "passed"}

    monkeypatch.setattr(multirepo_gates, "execute", execute)
    result = CliRunner().invoke(main, [
        "multirepo", "gate", "run-test", "baseline_report", "--repo", "api", "--project-dir", str(tmp_path),
    ])
    assert result.exit_code == 0, result.output
    assert not captured.get("gradle_java_wrapper")
    assert not captured.get("gradle_offline")
    assert not captured.get("cleanup_generated_file")


@pytest.mark.parametrize("option", ["--gradle-java-wrapper", "--gradle-offline", "--cleanup-generated-file"])
def test_cli_rejects_options_for_non_command_gates(tmp_path: Path, option: str) -> None:
    extra = [option, "docs/index.html"] if option == "--cleanup-generated-file" else [option]
    if option == "--gradle-offline":
        extra.insert(0, "--gradle-java-wrapper")
    result = CliRunner().invoke(main, [
        "multirepo", "gate", "run-test", "scope", "--repo", "api", "--project-dir", str(tmp_path), *extra,
    ])
    assert result.exit_code != 0 and "solo se admite" in result.output


def test_cli_rejects_multiple_cleanup_paths(tmp_path: Path) -> None:
    result = CliRunner().invoke(main, [
        "multirepo", "gate", "run-test", "baseline_report", "--repo", "api", "--project-dir", str(tmp_path),
        "--cleanup-generated-file", "one", "--cleanup-generated-file", "two",
    ])
    assert result.exit_code != 0 and "una sola ruta" in result.output


@pytest.fixture(scope="session")
def synthetic_wrapper_jar(tmp_path_factory) -> tuple[bytes, Path]:
    home = os.environ.get("JAVA_HOME")
    javac = str(Path(home) / "bin" / "javac") if home else shutil.which("javac")
    java = Path(home) / "bin" / "java" if home else Path(shutil.which("java") or "")
    if not javac or not Path(javac).is_file() or not java.is_file():
        pytest.skip("JDK no disponible para el wrapper JVM sintético")
    directory = tmp_path_factory.getbasetemp() / "synthetic-java-wrapper"
    source = directory / "src" / "org" / "gradle" / "wrapper" / "GradleWrapperMain.java"
    source.parent.mkdir(parents=True)
    source.write_text(
        """
package org.gradle.wrapper;
import java.nio.file.*;
import java.util.*;
public class GradleWrapperMain {
  public static void main(String[] args) throws Exception {
    List<String> values = Arrays.asList(args);
    if (values.contains("--version")) { System.out.println("Synthetic Gradle"); return; }
    Path output = Path.of("docs", "index.html");
    if (values.contains("--emit-docs")) {
      Files.createDirectories(output.getParent());
      Files.writeString(output, "generated output\\n");
    }
    if (values.contains("--symlink-output")) {
      Files.createDirectories(output.getParent());
      Files.createSymbolicLink(output, Path.of("missing-target"));
    }
    if (values.contains("--directory-output")) Files.createDirectories(output);
    if (values.contains("--hardlink-output")) {
      Files.createDirectories(output.getParent());
      Files.createLink(output, Path.of("existing.txt"));
    }
    if (values.contains("--other-change")) Files.writeString(Path.of("other-change.txt"), "new");
    if (values.contains("--emit-junit") || values.contains("--emit-coverage")) {
      Path reports = Path.of(".devkit", "gates");
      Files.createDirectories(reports);
      if (values.contains("--emit-junit")) Files.writeString(reports.resolve("junit.xml"),
          "<testsuite tests=\\"1\\" failures=\\"0\\" errors=\\"0\\"/>");
      if (values.contains("--emit-coverage")) Files.writeString(reports.resolve("coverage.xml"),
          "<report><package name=\\"p\\"><sourcefile name=\\"A.kt\\">"
          + "<line nr=\\"1\\" ci=\\"1\\"/></sourcefile></package></report>");
    }
    if (values.contains("--external-junit")) {
      Path reports = Path.of("reports");
      Files.createDirectories(reports);
      Files.writeString(reports.resolve("junit.xml"),
          "<testsuite tests=\\"1\\" failures=\\"0\\" errors=\\"0\\"/>");
    }
    if (values.contains("--print-jvm-props")) {
      System.out.println("jvm-properties=" + System.getProperty("fixture.jvm.marker") + "|"
          + System.getProperty("file.encoding") + "|" + System.getProperty("org.gradle.appname"));
    }
    System.out.println(String.join("|", args));
    if (values.contains("--fail")) System.exit(3);
  }
}
""", encoding="utf-8",
    )
    classes = directory / "classes"
    classes.mkdir()
    subprocess.run([javac, "-d", str(classes), str(source)], check=True, capture_output=True, text=True)
    class_file = classes / "org" / "gradle" / "wrapper" / "GradleWrapperMain.class"
    jar = directory / "gradle-wrapper.jar"
    with zipfile.ZipFile(jar, "w") as archive:
        archive.write(class_file, class_file.relative_to(classes))
    return jar.read_bytes(), java


@pytest.fixture
def synthetic_run(tmp_path: Path, monkeypatch, synthetic_wrapper_jar, request):
    jar_bytes, java = synthetic_wrapper_jar
    coordinator = tmp_path / "coordinator"
    repository = tmp_path / "repository"
    checkout = tmp_path / "checkout"
    for path in (coordinator, repository, checkout):
        path.mkdir()
    subprocess.run(["git", "init", "-q", str(checkout)], check=True, capture_output=True)
    base = subprocess.run(["git", "mktree"], cwd=checkout, input="", check=True,
                          capture_output=True, text=True).stdout.strip()
    wrapper(checkout, jar_bytes)
    (checkout / "existing.txt").write_text("original\n", encoding="utf-8")
    config = repository / ".devkit" / "project.yaml"
    config.parent.mkdir()
    parameters = getattr(request, "param", ["test", "--emit-docs"])
    gate = parameters.get("gate") if isinstance(parameters, dict) else None
    arguments = parameters["args"] if isinstance(parameters, dict) else parameters
    command = {"id": "test", "argv": ["./gradlew", *arguments]}
    data = {"baseline": {"commands": [command]}}
    if gate:
        spec = {"commands": [command]}
        if gate == "unit_tests":
            spec["junit"] = [parameters.get("junit", ".devkit/gates/junit.xml")]
        if gate == "coverage":
            spec["report"] = ".devkit/gates/coverage.xml"
        data["gates"] = {gate: spec}
        monkeypatch.setattr(multirepo, "load_plan", lambda *_args: None)
        git_run = gaterun.run_git
        monkeypatch.setattr(
            gaterun, "run_git",
            lambda cwd, *args: base if args == ("rev-parse", "HEAD") else git_run(cwd, *args),
        )
    config.write_text(yaml.safe_dump(data), encoding="utf-8")
    repo = {
        "root": str(repository), "git_common_dir": str(checkout / ".git"),
        "base_branch": "develop", "base_sha": base, "branch": "feature/test",
        "checkout": str(checkout), "status": "ready", "protected_branches": [],
        "config_hash": load_settings(repository).config_hash,
    }
    run_id = "run-synthetic"
    store = FileStateStore(coordinator / ".devkit" / "runs")
    step = "DEV.GATES" if gate else "INIT.BASELINE"
    store.create(RunState(run_id, "US-test", "feature/test", "active", step, "", "",
                          schema_version=2, repositories={"api": repo}))
    monkeypatch.setattr(multirepo_gates, "_integrity", lambda *_args: None)
    monkeypatch.setenv("JAVA_HOME", str(java.parent.parent))
    return coordinator, repository, checkout, store, run_id, java


def invoke_gate(coordinator: Path, run_id: str, *extra: str, gate: str = "baseline_report"):
    return CliRunner().invoke(main, [
        "multirepo", "gate", run_id, gate, "--repo", "api",
        "--project-dir", str(coordinator), *extra,
    ])


@pytest.mark.parametrize("synthetic_run", [["test", "--print-jvm-props"]], indirect=True)
def test_real_java_receives_literal_jvm_properties_and_appname(synthetic_run) -> None:
    coordinator, _repository, checkout, _store, run_id, _java = synthetic_run
    script = checkout / "gradlew"
    script.write_text(
        "#!/bin/sh\nDEFAULT_JVM_OPTS='-Dfile.encoding=UTF-8 -Dfixture.jvm.marker=from-wrapper "
        "\"-Xmx64m\" \"-Xms64m\"'\nprintf ran > wrapper-was-run\nexit 99\n", encoding="utf-8",
    )
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper")
    assert result.exit_code == 0, result.output
    report = json.loads((coordinator / json.loads(result.output)["artifact"]).read_text(encoding="utf-8"))
    assert "jvm-properties=from-wrapper|UTF-8|gradlew" in report["results"][0]["output_tail"]
    assert "-Dfixture.jvm.marker=from-wrapper" in report["results"][0]["execution"]["argv"]
    assert not (checkout / "wrapper-was-run").exists()


@pytest.mark.parametrize("synthetic_run", [
    {"gate": None, "args": ["test", "--emit-docs"]},
    {"gate": "build", "args": ["assemble", "--emit-docs"]},
    {"gate": "static_analysis", "args": ["check", "-x", "test", "--emit-docs"]},
    {"gate": "unit_tests", "args": ["test", "--emit-docs", "--emit-junit"]},
    {"gate": "coverage", "args": ["jacocoTestReport", "--emit-docs", "--emit-coverage"]},
], indirect=True)
def test_cli_offline_persists_argv_cache_and_native_gate_results(synthetic_run, monkeypatch, request) -> None:
    coordinator, _repository, checkout, store, run_id, java = synthetic_run
    parameters = request.node.callspec.params["synthetic_run"]
    gate = parameters["gate"] or "baseline_report"
    jar = checkout / "gradle/wrapper/gradle-wrapper.jar"
    home = checkout.parent / "gradle-home"
    _cache, marker, _launcher = cached_distribution(jar, home)
    monkeypatch.setenv("GRADLE_USER_HOME", str(home))
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper", "--gradle-offline",
                         "--cleanup-generated-file", "docs/index.html", gate=gate)
    assert result.exit_code == 0, result.output
    report = json.loads((coordinator / json.loads(result.output)["artifact"]).read_text(encoding="utf-8"))
    prefix = [str(java), *WRAPPER_JVM, "-classpath", str(jar),
              "org.gradle.wrapper.GradleWrapperMain", "--offline"]
    command = report["results"][0]
    assert report["gradle_offline_requested"] is True
    assert command["argv"] == ["./gradlew", *parameters["args"]]
    assert command["execution"]["argv"] == [*prefix, *parameters["args"]]
    assert command["execution"]["offline_preflight"]["status"] == "ready"
    assert command["execution"]["offline_preflight"]["marker"] == str(marker)
    assert report["generated_output_cleanup"]["action"] == "removed"
    if gate != "baseline_report":
        probe = report["tool_version_probe"]
        assert probe["execution"]["argv"] == [*prefix, "--version"]
        assert probe["execution"]["offline_preflight"]["status"] == "ready"
    if gate == "unit_tests":
        assert report["details"]["junit"]["tests"] == 1
    if gate == "coverage":
        assert report["details"]["coverage"]["measured_percent"] == 100
    assert not (checkout / "wrapper-was-run").exists()
    assert multirepo_gates.aggregate(store, store.load(run_id), gate)["status"] == "passed"


@pytest.mark.parametrize("synthetic_run", [["test"]], indirect=True)
def test_cli_offline_records_missing_cache_without_launching_java(synthetic_run, monkeypatch) -> None:
    coordinator, _repository, checkout, store, run_id, java = synthetic_run
    jar = checkout / "gradle/wrapper/gradle-wrapper.jar"
    home = checkout.parent / "gradle-home"
    _cache, marker, _launcher = cached_distribution(jar, home)
    marker.unlink()
    monkeypatch.setenv("GRADLE_USER_HOME", str(home))
    original = subprocess.run

    def run(argv, **kwargs):
        if argv[0] == str(java):
            pytest.fail("offline tried to launch Java without a validated distribution")
        return original(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper", "--gradle-offline")
    assert result.exit_code != 0 and "marcador .ok ausente" in result.output
    record = json.loads(result.output)
    report = json.loads((coordinator / record["artifact"]).read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert report["results"][0]["execution"]["argv"] is None
    assert report["results"][0]["execution"]["offline_preflight"]["status"] == "blocked"
    assert store.load(run_id).repositories["api"]["gates"]["baseline_report"]["status"] == "failed"
    assert not (checkout / "wrapper-was-run").exists()


def test_real_java_process_saves_argv_mode_and_cleanup_hash(synthetic_run) -> None:
    coordinator, _repository, checkout, store, run_id, java = synthetic_run
    before = multirepo.tree_hash(checkout, "api", store.load(run_id).repositories["api"]["base_sha"])
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper",
                         "--cleanup-generated-file", "docs/index.html")
    assert result.exit_code == 0, result.output
    record = json.loads(result.output)
    report = json.loads((coordinator / record["artifact"]).read_text(encoding="utf-8"))
    expected = [str(java), *WRAPPER_JVM, "-classpath", str(checkout / "gradle/wrapper/gradle-wrapper.jar"),
                "org.gradle.wrapper.GradleWrapperMain", "test", "--emit-docs"]
    assert report["results"][0]["argv"] == ["./gradlew", "test", "--emit-docs"]
    assert report["results"][0]["execution"] == {"mode": "gradle_java_wrapper", "argv": expected}
    assert report["results"][0]["output_tail"].strip() == "test|--emit-docs"
    assert report["generated_output_cleanup"] == {
        "path": "docs/index.html", "action": "removed", "sha256": "sha256:" + hashlib.sha256(
            b"generated output\n").hexdigest(),
    }
    assert not (checkout / "docs" / "index.html").exists()
    assert (checkout / "docs").is_dir()
    assert not (checkout / "wrapper-was-run").exists()
    assert before == multirepo.tree_hash(checkout, "api", store.load(run_id).repositories["api"]["base_sha"])
    assert multirepo_gates.aggregate(store, store.load(run_id), "baseline_report")["status"] == "passed"
    artifact = coordinator / record["artifact"]
    report["results"][0]["execution"]["argv"][-1] = "tampered"
    artifact.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValidationError, match="modificado"):
        multirepo_gates.aggregate(store, store.load(run_id), "baseline_report")


@pytest.mark.parametrize("synthetic_run", [
    {"gate": "build", "args": ["assemble", "--emit-docs"]},
    {"gate": "static_analysis", "args": ["check", "-x", "test", "--emit-docs"]},
    {"gate": "unit_tests", "args": ["test", "--emit-docs", "--emit-junit"]},
    {"gate": "coverage", "args": ["jacocoTestReport", "--emit-docs", "--emit-coverage"]},
], indirect=True)
def test_real_java_process_runs_each_command_gate_with_native_validation(synthetic_run, request) -> None:
    coordinator, repository, checkout, store, run_id, java = synthetic_run
    parameters = request.node.callspec.params["synthetic_run"]
    gate = parameters["gate"]
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper",
                         "--cleanup-generated-file", "docs/index.html", gate=gate)
    assert result.exit_code == 0, result.output
    record = json.loads(result.output)
    report = json.loads((coordinator / record["artifact"]).read_text(encoding="utf-8"))
    prefix = [str(java), *WRAPPER_JVM, "-classpath", str(checkout / "gradle/wrapper/gradle-wrapper.jar"),
              "org.gradle.wrapper.GradleWrapperMain"]
    assert report["results"][0]["execution"]["argv"] == [*prefix, *parameters["args"]]
    assert report["tool_version_probe"]["execution"]["argv"] == [*prefix, "--version"]
    assert report["inputs_hash_scope"] == "before_execution"
    spec = gaterun.load_gate_spec(repository, gate, None)
    assert report["inputs_hash"] == gaterun.gate_inputs_hash(checkout, store.load(run_id).repositories["api"]["base_sha"], spec)
    assert report["generated_output_cleanup"]["action"] == "removed"
    assert report["status"] == "passed"
    if gate == "unit_tests":
        assert report["details"]["junit"]["tests"] == 1
        assert len(report["report_artifacts"]) == 1
    if gate == "coverage":
        assert report["details"]["coverage"]["measured_percent"] == 100
        assert len(report["report_artifacts"]) == 1
    assert not (checkout / "wrapper-was-run").exists()
    assert multirepo_gates.aggregate(store, store.load(run_id), gate)["status"] == "passed"


@pytest.mark.parametrize("synthetic_run", [
    {"gate": "build", "args": ["assemble", "--emit-docs", "--fail"]},
], indirect=True)
def test_failed_gate_cleans_output_but_remains_failed(synthetic_run) -> None:
    coordinator, _repository, checkout, store, run_id, _java = synthetic_run
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper",
                         "--cleanup-generated-file", "docs/index.html", gate="build")
    assert result.exit_code != 0
    record = json.loads(result.output)
    report = json.loads((coordinator / record["artifact"]).read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert report["results"][0]["exit_code"] == 3
    assert report["generated_output_cleanup"]["action"] == "removed"
    assert not (checkout / "docs" / "index.html").exists()
    with pytest.raises(ValidationError, match="no está superado"):
        multirepo_gates.aggregate(store, store.load(run_id), "build")


@pytest.mark.parametrize("synthetic_run", [
    {"gate": "unit_tests", "args": ["test", "--external-junit"], "junit": "reports/junit.xml"},
], indirect=True)
def test_cleanup_never_removes_native_test_report(synthetic_run) -> None:
    coordinator, _repository, checkout, store, run_id, _java = synthetic_run
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper",
                         "--cleanup-generated-file", "reports/junit.xml", gate="unit_tests")
    assert result.exit_code != 0 and "informe nativo" in result.output
    assert (checkout / "reports" / "junit.xml").is_file()
    assert "unit_tests" not in store.load(run_id).repositories["api"].get("gates", {})


def test_cli_reports_missing_jar_and_preserves_failed_artifact(synthetic_run) -> None:
    coordinator, _repository, checkout, store, run_id, _java = synthetic_run
    (checkout / "gradle/wrapper/gradle-wrapper.jar").unlink()
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper")
    assert result.exit_code != 0 and "gradle-wrapper.jar" in result.output
    record = json.loads(result.output)
    report = json.loads((coordinator / record["artifact"]).read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert report["results"][0]["outcome"] == "not_runnable"
    assert report["results"][0]["execution"] == {"mode": "gradle_java_wrapper", "argv": None}
    assert store.load(run_id).repositories["api"]["gates"]["baseline_report"]["status"] == "failed"
    assert not (checkout / "wrapper-was-run").exists()


@pytest.mark.parametrize("synthetic_run", [["test", "glpat-" + "A" * 24]], indirect=True)
def test_execution_provenance_keeps_existing_secret_redaction(synthetic_run) -> None:
    coordinator, _repository, _checkout, _store, run_id, _java = synthetic_run
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper")
    assert result.exit_code == 0, result.output
    artifact = coordinator / json.loads(result.output)["artifact"]
    text = artifact.read_text(encoding="utf-8")
    assert "glpat-" + "A" * 24 not in text
    report = json.loads(text)
    assert report["results"][0]["execution"]["argv"][-1] == "[REDACTED:gitlab_token]"
    assert report["results"][0]["argv"][1] == "test"


@pytest.mark.parametrize("synthetic_run", [["test"]], indirect=True)
def test_absent_output_is_recorded_without_a_fictitious_hash(synthetic_run) -> None:
    coordinator, _repository, checkout, _store, run_id, _java = synthetic_run
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper",
                         "--cleanup-generated-file", "docs/index.html")
    assert result.exit_code == 0, result.output
    report = json.loads((coordinator / json.loads(result.output)["artifact"]).read_text(encoding="utf-8"))
    assert report["generated_output_cleanup"] == {
        "path": "docs/index.html", "action": "not_present", "sha256": None,
    }
    assert not (checkout / "docs").exists()


def test_cleanup_is_opt_in_and_does_not_weaken_tree_integrity(synthetic_run) -> None:
    coordinator, _repository, checkout, store, run_id, _java = synthetic_run
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper")
    assert result.exit_code != 0 and "inputs cambiaron" in result.output
    assert (checkout / "docs" / "index.html").is_file()
    assert "baseline_report" not in store.load(run_id).repositories["api"].get("gates", {})


@pytest.mark.parametrize("synthetic_run", [["test", "--emit-docs", "--other-change"]], indirect=True)
def test_cleanup_still_rejects_other_tree_changes(synthetic_run) -> None:
    coordinator, _repository, checkout, store, run_id, _java = synthetic_run
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper",
                         "--cleanup-generated-file", "docs/index.html")
    assert result.exit_code != 0 and "inputs cambiaron" in result.output
    assert (checkout / "other-change.txt").read_text(encoding="utf-8") == "new"
    assert (checkout / "existing.txt").read_text(encoding="utf-8") == "original\n"
    assert (checkout / "docs" / "index.html").read_text(encoding="utf-8") == "generated output\n"
    assert "baseline_report" not in store.load(run_id).repositories["api"].get("gates", {})


@pytest.mark.parametrize("relative", [
    "../outside", "/absolute/file", "docs/../index.html", "docs//index.html",
    ".git/config", ".devkit/project.yaml", "docs\\index.html",
])
def test_cleanup_rejects_unsafe_paths_before_execution(synthetic_run, relative: str) -> None:
    coordinator, _repository, checkout, _store, run_id, _java = synthetic_run
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper", "--cleanup-generated-file", relative)
    assert result.exit_code != 0
    assert not (checkout / "docs" / "index.html").exists()
    assert not (checkout / "wrapper-was-run").exists()


def test_cleanup_respects_protected_paths(synthetic_run) -> None:
    coordinator, _repository, checkout, _store, run_id, _java = synthetic_run
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper",
                         "--cleanup-generated-file", "gradle/wrapper/generated.txt")
    assert result.exit_code != 0 and "protegido" in result.output
    assert not (checkout / "docs" / "index.html").exists()


def test_cleanup_rejects_a_path_deleted_from_index_but_present_in_base(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True)
    output = tmp_path / "docs" / "index.html"
    output.parent.mkdir()
    output.write_text("original", encoding="utf-8")
    subprocess.run(["git", "add", "docs/index.html"], cwd=tmp_path, check=True, capture_output=True)
    base = subprocess.run(["git", "write-tree"], cwd=tmp_path, check=True,
                          capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "update-index", "--force-remove", "docs/index.html"],
                   cwd=tmp_path, check=True, capture_output=True)
    output.unlink()

    with pytest.raises(PolicyViolation, match="base"):
        generated_output.validate(tmp_path, base, "docs/index.html")
    assert not output.exists()


def test_cleanup_preserves_file_changed_while_hashing(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "docs" / "index.html"
    output.parent.mkdir()
    output.write_text("generated", encoding="utf-8")
    original_read = os.read
    modified = False

    def read_and_change(descriptor: int, size: int) -> bytes:
        nonlocal modified
        data = original_read(descriptor, size)
        if data and not modified:
            output.write_text("changed by another process", encoding="utf-8")
            modified = True
        return data

    monkeypatch.setattr(generated_output.os, "read", read_and_change)
    with pytest.raises(PolicyViolation, match="cambió"):
        generated_output.cleanup(tmp_path, "docs/index.html")
    assert output.read_text(encoding="utf-8") == "changed by another process"


@pytest.mark.parametrize("kind", ["file", "symlink", "parent-symlink", "tracked-missing"])
def test_cleanup_never_removes_preexisting_or_linked_paths(synthetic_run, tmp_path: Path, kind: str) -> None:
    coordinator, _repository, checkout, _store, run_id, _java = synthetic_run
    output = checkout / "docs" / "index.html"
    outside = tmp_path / "outside.txt"
    outside.write_text("do not remove", encoding="utf-8")
    if kind == "parent-symlink":
        (checkout / "docs").symlink_to(tmp_path, target_is_directory=True)
    else:
        output.parent.mkdir()
        if kind == "symlink":
            output.symlink_to(outside)
        else:
            output.write_text("preexisting", encoding="utf-8")
            if kind == "tracked-missing":
                subprocess.run(["git", "add", "docs/index.html"], cwd=checkout, check=True, capture_output=True)
                output.unlink()
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper",
                         "--cleanup-generated-file", "docs/index.html")
    assert result.exit_code != 0
    assert outside.read_text(encoding="utf-8") == "do not remove"
    if kind == "file":
        assert output.read_text(encoding="utf-8") == "preexisting"
    elif kind == "symlink":
        assert output.is_symlink()
    elif kind == "parent-symlink":
        assert (checkout / "docs").is_symlink()
    else:
        assert not output.exists()
    assert not (checkout / "wrapper-was-run").exists()


@pytest.mark.parametrize("synthetic_run", [
    ["test", "--symlink-output"], ["test", "--directory-output"], ["test", "--hardlink-output"],
], indirect=True)
def test_cleanup_refuses_generated_links_or_directory(synthetic_run, request) -> None:
    coordinator, _repository, checkout, store, run_id, _java = synthetic_run
    result = invoke_gate(coordinator, run_id, "--gradle-java-wrapper",
                         "--cleanup-generated-file", "docs/index.html")
    assert result.exit_code != 0
    output = checkout / "docs" / "index.html"
    flag = request.node.callspec.params["synthetic_run"][-1]
    if flag == "--symlink-output":
        assert output.is_symlink()
    elif flag == "--directory-output":
        assert output.is_dir()
    else:
        assert output.is_file() and output.stat().st_nlink == 2
        assert (checkout / "existing.txt").read_text(encoding="utf-8") == "original\n"
    assert "baseline_report" not in store.load(run_id).repositories["api"].get("gates", {})
