from __future__ import annotations

from dataclasses import dataclass, field

AREAS = ("INIT", "DEV", "INT", "QA")
# Área opcional: sus capacidades ausentes degradan en lugar de bloquear INIT.CAPABILITIES.
OPTIONAL_AREAS = ("LEARN",)


@dataclass(frozen=True)
class AreaCapabilities:
    agents: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    required_tools: tuple[str, ...] = ()
    optional_tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class StackProfile:
    id: str
    label: str
    languages: tuple[str, ...]
    orchestrator: str
    areas: dict[str, AreaCapabilities] = field(default_factory=dict)
    protected_paths: tuple[str, ...] = ()


_COMMON_QA = ("devkit-test-strategy-planning",)
_QUALITY = ("devkit-clean-code-guardian",)

_ANDROID_PROTECTED = ("gradle/wrapper/**", "**/*.keystore", "**/*.jks", "fastlane/**")
_IOS_PROTECTED = ("**/*.p12", "**/*.mobileprovision", "fastlane/**")


def _areas(orchestrator: str, experts: tuple[str, ...], skills: tuple[str, ...], quality: tuple[str, ...],
           required: tuple[str, ...], optional: tuple[str, ...] = (),
           qa_optional: tuple[str, ...] = ()) -> dict[str, AreaCapabilities]:
    return {
        "INIT": AreaCapabilities(agents=(orchestrator,), skills=(), required_tools=("git",)),
        "DEV": AreaCapabilities(agents=(orchestrator, *experts), skills=(*skills, *_QUALITY, *quality),
                                required_tools=required, optional_tools=optional),
        "INT": AreaCapabilities(skills=("devkit-git-workflow", "devkit-mr-description-generator"),
                                required_tools=("git",)),
        "QA": AreaCapabilities(skills=_COMMON_QA, required_tools=required, optional_tools=qa_optional),
        "LEARN": AreaCapabilities(agents=("devkit-learning-specialist",),
                                  skills=("devkit-run-learning", "skill-generator"), required_tools=("git",)),
    }


def _profiles() -> dict[str, StackProfile]:
    android = "devkit-android-project-orchestrator"
    ios = "devkit-ios-project-orchestrator"
    profiles = [
        StackProfile(
            "android-compose", "Android Compose", ("kotlin",), android,
            _areas(android, ("devkit-android-compose-expert", "devkit-android-expert-pattern"),
                   ("devkit-jetpack-compose-patterns", "devkit-android-patterns", "devkit-android-gradle-modularization"),
                   ("devkit-android-clean-architecture-quality",), ("gradle",),
                   ("android-cli", "r8-analyzer"), ("android-cli", "adb", "emulator")),
            _ANDROID_PROTECTED),
        StackProfile(
            "android-legacy", "Android Legacy", ("java", "kotlin"), android,
            _areas(android, ("devkit-android-legacy-expert",),
                   ("devkit-android-xml-java-patterns", "devkit-android-gradle-modularization"),
                   ("devkit-android-clean-architecture-quality",), ("gradle",),
                   ("android-cli",), ("android-cli", "adb", "emulator")),
            _ANDROID_PROTECTED),
        StackProfile(
            "ios-swiftui", "iOS SwiftUI", ("swift",), ios,
            _areas(ios, ("devkit-ios-swiftui-expert",),
                   ("devkit-ios-patterns", "devkit-ios-swift-concurrency", "devkit-swiftui-testing-xctest"),
                   ("devkit-ios-clean-architecture-quality",), ("xcodebuild",), ("swiftlint", "swiftformat"),
                   ("xcrun",)),
            _IOS_PROTECTED),
        StackProfile(
            "ios-uikit", "iOS UIKit", ("swift",), ios,
            _areas(ios, ("devkit-ios-uikit-expert",), ("devkit-uikit-patterns", "devkit-ios-patterns"),
                   ("devkit-ios-clean-architecture-quality",), ("xcodebuild",), ("swiftlint", "swiftformat"),
                   ("xcrun",)),
            _IOS_PROTECTED),
        StackProfile(
            "kmp", "Kotlin Multiplatform", ("kotlin",), "devkit-kmp-project-orchestrator",
            _areas("devkit-kmp-project-orchestrator", ("devkit-kmp-expert",), ("devkit-kmp-shared-module-patterns",),
                   ("devkit-clean-architecture-quality",), ("gradle",)),
            (*_ANDROID_PROTECTED, *_IOS_PROTECTED)),
        StackProfile(
            "cmp", "Compose Multiplatform", ("kotlin",), "devkit-cmp-project-orchestrator",
            _areas("devkit-cmp-project-orchestrator", ("devkit-cmp-expert",), ("devkit-cmp-ui-patterns",),
                   ("devkit-clean-architecture-quality",), ("gradle",)),
            (*_ANDROID_PROTECTED, *_IOS_PROTECTED)),
        StackProfile(
            "python", "Python", ("python",), "devkit-backend-python-project-orchestrator",
            _areas("devkit-backend-python-project-orchestrator", ("devkit-python-expert-pattern",),
                   ("devkit-python-patterns",), ("devkit-python-clean-architecture-quality",), ("python",),
                   ("ruff", "pytest")),
            ("Dockerfile", "docker-compose*", "*.lock")),
             StackProfile(
                 "web-angular", "Web Angular", ("typescript",), "devkit-development-lifecycle-orchestrator",
                 _areas("devkit-development-lifecycle-orchestrator", ("devkit-angular-expert",),
                     ("devkit-angular-development",), (), ("node", "npm"))),
        StackProfile(
            "backend-kotlin", "Backend Kotlin/Ktor", ("kotlin",), "devkit-backend-kotlin-project-orchestrator",
            _areas("devkit-backend-kotlin-project-orchestrator", ("devkit-kotlin-expert-pattern",),
                   ("devkit-unit-testing-kotlin",), ("devkit-clean-architecture-quality",), ("gradle",)),
            ()),
        StackProfile(
            "backend-spring", "Backend Spring/Java", ("java",), "devkit-backend-java-project-orchestrator",
            _areas("devkit-backend-java-project-orchestrator", ("devkit-spring-java-expert",),
                   ("devkit-spring-java-patterns",), ("devkit-clean-architecture-quality",), ("gradle",)),
            ()),
    ]
    return {p.id: p for p in profiles}


PROFILES: dict[str, StackProfile] = _profiles()


def get_profile(profile_id: str) -> StackProfile:
    try:
        return PROFILES[profile_id]
    except KeyError:
        raise KeyError(f"perfil desconocido '{profile_id}'; válidos: {', '.join(sorted(PROFILES))}") from None


def validate_registry() -> list[str]:
    """Problemas de coherencia del registro: áreas completas, sin duplicados y con orquestador."""
    problems: list[str] = []
    for profile in PROFILES.values():
        for area in AREAS:
            if area not in profile.areas:
                problems.append(f"{profile.id}: falta el área {area}")
        if not profile.orchestrator.startswith("devkit-"):
            problems.append(f"{profile.id}: el orquestador debe llevar prefijo devkit-")
        for area, caps in profile.areas.items():
            for names in (caps.agents, caps.skills):
                if len(set(names)) != len(names):
                    problems.append(f"{profile.id}.{area}: nombres duplicados")
    return problems
