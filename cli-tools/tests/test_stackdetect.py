from __future__ import annotations

from pathlib import Path

import pytest

from devtools.runtime.stackdetect import detect_stacks


def write(root: Path, rel: str, content: str = "") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def by_path(result: dict) -> dict[str, dict]:
    return {m["path"]: m for m in result["modules"]}


ANDROID_BUILD = 'plugins { id("com.android.application") }\n'
COMPOSE_BUILD = ANDROID_BUILD + "android { buildFeatures { compose = true } }\ndependencies { implementation(\"androidx.compose.ui:ui\") }\n"


def test_android_compose(tmp_path: Path) -> None:
    write(tmp_path, "app/build.gradle.kts", COMPOSE_BUILD)
    write(tmp_path, "app/src/main/java/Main.kt", "@Composable fun Screen() {}")
    module = by_path(detect_stacks(tmp_path))["app"]
    assert module["profile"] == "android-compose"
    assert module["confidence"] == "high"
    assert module["languages"] == ["kotlin"]


def test_android_legacy_with_layouts(tmp_path: Path) -> None:
    write(tmp_path, "app/build.gradle", "apply plugin: 'com.android.application'")
    write(tmp_path, "app/src/main/java/Main.java", "class Main {}")
    write(tmp_path, "app/src/main/res/layout/activity_main.xml", "<LinearLayout/>")
    module = by_path(detect_stacks(tmp_path))["app"]
    assert module["profile"] == "android-legacy"
    assert module["languages"] == ["java"]


def test_android_compose_and_views_is_ambiguous_until_decided(tmp_path: Path) -> None:
    write(tmp_path, "app/build.gradle.kts", COMPOSE_BUILD)
    write(tmp_path, "app/src/main/kotlin/Main.kt", "class Main")
    write(tmp_path, "app/src/main/res/layout/legacy.xml", "<View/>")
    result = detect_stacks(tmp_path)
    module = by_path(result)["app"]
    assert module["status"] == "ambiguous"
    assert module["profile"] is None
    assert set(module["candidates"]) == {"android-compose", "android-legacy"}
    assert result["unresolved"] == ["app"]

    decided = detect_stacks(tmp_path, {"app": "android-compose"})
    assert by_path(decided)["app"]["profile"] == "android-compose"
    assert by_path(decided)["app"]["confidence"] == "decided"
    assert decided["unresolved"] == []


def test_android_root_build_without_sources_is_ignored(tmp_path: Path) -> None:
    write(tmp_path, "build.gradle.kts", 'plugins { id("com.android.application") version "8" apply false }')
    write(tmp_path, "app/build.gradle.kts", COMPOSE_BUILD)
    write(tmp_path, "app/src/main/kotlin/Main.kt", "@Composable fun A() {}")
    assert list(by_path(detect_stacks(tmp_path))) == ["app"]


def test_kmp_and_cmp(tmp_path: Path) -> None:
    write(tmp_path, "shared/build.gradle.kts", 'plugins { kotlin("multiplatform") }')
    write(tmp_path, "shared/src/commonMain/kotlin/Greeting.kt", "class Greeting")
    write(tmp_path, "composeApp/build.gradle.kts",
          'plugins { kotlin("multiplatform"); id("org.jetbrains.compose") }')
    write(tmp_path, "composeApp/src/commonMain/kotlin/App.kt", "@Composable fun App() {}")
    modules = by_path(detect_stacks(tmp_path))
    assert modules["shared"]["profile"] == "kmp"
    assert modules["composeApp"]["profile"] == "cmp"


@pytest.mark.parametrize("build, expected", [
    ("plugins { id(\"org.springframework.boot\") }", "backend-spring"),
    ("dependencies { implementation(\"io.ktor:ktor-server-core\") }", "backend-kotlin"),
])
def test_backend_profiles(tmp_path: Path, build: str, expected: str) -> None:
    write(tmp_path, "service/build.gradle.kts", build)
    write(tmp_path, "service/src/main/kotlin/App.kt", "fun main() {}")
    assert by_path(detect_stacks(tmp_path))["service"]["profile"] == expected


def test_kotlin_without_signals_has_no_profile(tmp_path: Path) -> None:
    write(tmp_path, "lib/build.gradle.kts", "plugins { kotlin(\"jvm\") }")
    write(tmp_path, "lib/src/Main.kt", "fun main() {}")
    result = detect_stacks(tmp_path)
    assert by_path(result)["lib"]["status"] == "unknown"
    assert result["unresolved"] == ["lib"]


def test_ios_swiftui_uikit_and_mixed(tmp_path: Path) -> None:
    write(tmp_path, "ui/Package.swift", "// swift-tools-version:5.9")
    write(tmp_path, "ui/Sources/App.swift", "import SwiftUI\nstruct A: App {}")
    write(tmp_path, "kit/Package.swift", "// swift-tools-version:5.9")
    write(tmp_path, "kit/Sources/VC.swift", "import UIKit\nclass VC {}")
    write(tmp_path, "mixed/Package.swift", "// swift-tools-version:5.9")
    write(tmp_path, "mixed/Sources/A.swift", "import SwiftUI")
    write(tmp_path, "mixed/Sources/B.swift", "import UIKit")
    modules = by_path(detect_stacks(tmp_path))
    assert modules["ui"]["profile"] == "ios-swiftui"
    assert modules["kit"]["profile"] == "ios-uikit"
    assert modules["mixed"]["status"] == "ambiguous"


def test_ios_storyboard_counts_as_uikit(tmp_path: Path) -> None:
    (tmp_path / "App.xcodeproj").mkdir()
    write(tmp_path, "Sources/Main.swift", "print(1)")
    write(tmp_path, "Base.lproj/Main.storyboard", "<document/>")
    module = by_path(detect_stacks(tmp_path))["."]
    assert module["profile"] == "ios-uikit"


def test_python_service(tmp_path: Path) -> None:
    write(tmp_path, "api/pyproject.toml", '[project]\ndependencies = ["fastapi", "pytest"]')
    write(tmp_path, "api/app/main.py", "print(1)")
    module = by_path(detect_stacks(tmp_path))["api"]
    assert module["profile"] == "python"
    assert "framework web declarado" in module["evidence"]


def test_angular_web_project(tmp_path: Path) -> None:
    write(tmp_path, "package.json", '{"dependencies": {"@angular/core": "^19.0.0"}}')
    write(tmp_path, "angular.json", '{"version": 1, "projects": {"app": {}}}')
    write(tmp_path, "src/app/app.component.ts", "export class AppComponent {}")
    module = by_path(detect_stacks(tmp_path))["."]
    assert module["profile"] == "web-angular"
    assert module["confidence"] == "high"
    assert "@angular/core en package.json" in module["evidence"]


def test_generic_node_project_is_not_classified_as_angular(tmp_path: Path) -> None:
    write(tmp_path, "package.json", '{"dependencies": {"express": "^5.0.0"}}')
    write(tmp_path, "src/index.ts", "export const value = 1")
    assert detect_stacks(tmp_path)["modules"] == []


def test_mixed_monorepo_one_profile_per_module(tmp_path: Path) -> None:
    write(tmp_path, "android/build.gradle.kts", COMPOSE_BUILD)
    write(tmp_path, "android/src/Main.kt", "@Composable fun A() {}")
    write(tmp_path, "ios/Package.swift", "")
    write(tmp_path, "ios/Sources/A.swift", "import SwiftUI")
    write(tmp_path, "backend/pyproject.toml", "[project]")
    write(tmp_path, "backend/src/a.py", "")
    result = detect_stacks(tmp_path)
    assert result["profiles"] == ["android-compose", "ios-swiftui", "python"]
    assert result["unresolved"] == []


def test_empty_project_has_no_modules(tmp_path: Path) -> None:
    write(tmp_path, "README.md", "hola")
    assert detect_stacks(tmp_path)["modules"] == []


def test_empty_project_can_declare_bootstrap_target(tmp_path: Path) -> None:
    result = detect_stacks(tmp_path, target_profile="web-angular")
    module = by_path(result)["."]
    assert module["profile"] == "web-angular"
    assert module["confidence"] == "declared"
    assert module["status"] == "resolved"
    assert module["evidence"] == ["stack objetivo declarado explícitamente para bootstrap"]
    assert result["unresolved"] == []


def test_unclassified_root_manifest_can_declare_bootstrap_target(tmp_path: Path) -> None:
    write(tmp_path, "package.json", '{"dependencies": {"vite": "^6.0.0"}}')
    result = detect_stacks(tmp_path, target_profile="web-angular")
    assert by_path(result)["."]["confidence"] == "declared"
    assert result["profiles"] == ["web-angular"]


def test_target_profile_cannot_override_detected_module(tmp_path: Path) -> None:
    write(tmp_path, "package.json", '{"dependencies": {"@angular/core": "^19.0.0"}}')
    with pytest.raises(ValueError, match="solo se puede declarar"):
        detect_stacks(tmp_path, target_profile="web-angular")


def test_skipped_directories_are_ignored(tmp_path: Path) -> None:
    write(tmp_path, "node_modules/x/pyproject.toml", "[project]")
    write(tmp_path, ".venv/pyproject.toml", "[project]")
    assert detect_stacks(tmp_path)["modules"] == []


def test_markers_hash_changes_with_markers_only(tmp_path: Path) -> None:
    write(tmp_path, "pyproject.toml", "[project]")
    write(tmp_path, "a.py", "")
    first = detect_stacks(tmp_path)["markers_hash"]
    write(tmp_path, "a.py", "x = 1")
    assert detect_stacks(tmp_path)["markers_hash"] == first
    write(tmp_path, "pyproject.toml", "[project]\nname='x'")
    assert detect_stacks(tmp_path)["markers_hash"] != first


def test_resolution_validation(tmp_path: Path) -> None:
    write(tmp_path, "pyproject.toml", "[project]")
    with pytest.raises(ValueError, match="perfil desconocido"):
        detect_stacks(tmp_path, {".": "cobol"})
    with pytest.raises(ValueError, match="inexistentes"):
        detect_stacks(tmp_path, {"nope": "python"})
