# 10 — Perfiles por stack (Android, iOS, KMP, CMP, Python, Angular)

> Transversal: todo el runtime (02) es agnóstico de stack. Lo específico vive en **perfiles** declarativos que cada área (04–07) consume. Un nuevo stack = un perfil + sus runners, sin tocar el núcleo.

## 1. Principio

`project.yaml` contiene `stacks: [...]` (uno o varios, p. ej. un repo KMP con módulo Python de apoyo) y una sección por perfil: `stacks.<perfil>.commands`, marcadores de detección, gates y capas de test. Sustituye a la sección `mobile.*` de la propuesta inicial.

## 2. Matriz de perfiles

Los comandos son **valores por defecto a confirmar** en INIT (`project.lock.yaml`); el proyecto los sobrescribe.

| Perfil | Detección (04) | Orquestador existente | Skills/agentes expertos existentes | Gates por defecto (05) | Capas QA objetivo (07) |
|---|---|---|---|---|---|
| Android Compose | `settings.gradle*`, `@Composable`/`androidx.compose` | `devkit-android-project-orchestrator` | `devkit-android-compose-expert`, `devkit-android-patterns`, `devkit-jetpack-compose-patterns`, `devkit-android-gradle-modularization`, `devkit-android-clean-architecture-quality` | Gradle build, lint/Detekt/Spotless, tests unitarios, cobertura (JaCoCo) | Integración/E2E app↔API en emulador/entorno; automático cuando sea viable, asistido/manual para capacidades físicas |
| Android Legacy | `res/layout/*.xml` sin Compose | idem | `devkit-android-legacy-expert`, `devkit-android-xml-java-patterns`, `devkit-android-gradle-modularization` | idem | Integración/E2E en emulador/dispositivo, modalidad automática o asistida/manual explícita |
| iOS SwiftUI | `*.xcodeproj/xcworkspace`, `Package.swift`, SwiftUI | `devkit-ios-project-orchestrator` | `devkit-ios-swiftui-expert`, `devkit-ios-patterns`, `devkit-ios-swift-concurrency`, `devkit-ios-clean-architecture-quality` | `xcodebuild build/test`, SwiftLint/SwiftFormat, cobertura Xcode | Integración/E2E app↔API en simulador/entorno; asistido/manual para capacidades físicas |
| iOS UIKit | idem sin SwiftUI | idem | `devkit-ios-uikit-expert`, `devkit-uikit-patterns` | idem | Integración/E2E en simulador/dispositivo, con modalidad explícita |
| KMP | `shared/` con `commonMain`, targets Android+iOS | `devkit-kmp-project-orchestrator` | `devkit-kmp-expert`, `devkit-kmp-shared-module-patterns` | Gradle `check`/`allTests` por target, lint, cobertura de `commonMain`; build del target iOS en macOS | Integración/E2E sobre app host y servicios del entorno; manual si hay acción no automatizable |
| CMP | `composeApp`, Compose Multiplatform | `devkit-cmp-project-orchestrator` | `devkit-cmp-expert`, `devkit-cmp-ui-patterns` | Como KMP + targets desktop/iOS/Android que existan | Integración/E2E sobre app host y servicios del entorno según targets |
| Python | `pyproject.toml`/`requirements*`, `pytest` | `devkit-backend-python-project-orchestrator` | `devkit-python-expert-pattern`, `devkit-python-patterns`, `devkit-python-clean-architecture-quality` | build/instalación, formato y lint (herramientas del proyecto), `pytest`, cobertura (`pytest-cov`) | API/contrato y E2E contra servicio real levantado/desplegado (Docker si aplica); no unit tests en QA |
| Web Angular | `angular.json` o `@angular/core` en `package.json`; greenfield: perfil objetivo aprobado explícitamente | `devkit-development-lifecycle-orchestrator` | `devkit-angular-expert`, `devkit-angular-development` | `npm` y gates definidos por el proyecto | Tests de componente e integración/E2E según los flujos críticos de la aplicación |

### 2.1 Activos oficiales de Android (fuera del repo)

Fuente de verdad: `github.com/android/skills` (Apache-2.0, estándar abierto de agent skills) y el CLI `android`; las copias de `~/.claude/skills/` son solo un fallback sin versión conocida (ADR-011). Catálogo y comandos verificados el 2026-10-09 en `01b-official-verification.md` §4.1.

| Activo | Área | Uso |
|---|---|---|
| `android-cli` | INIT, DEV, QA | `info`/`describe` en INIT; `docs` para expertos; emulador, `run`, `layout`, `screen` y journeys en QA (07 §5.2) |
| `migrate-xml-views-to-jetpack-compose` | DEV | Migraciones XML → Compose; se compone con `devkit-migrate-xml-to-compose` (§2.2) |
| `agp-9-upgrade`, `navigation-3`, `edge-to-edge`, `play-billing-library-version-upgrade` | DEV | Tareas de migración dirigidas; deben pasar por plan aprobado y política de dependencias (R3 si es versión mayor) |
| `testing/testing-setup` | INIT, DEV, QA | Estrategia de tests (unidad, UI, capturas); sustituye al skill de testing Android que faltaba (WP-10.4) |
| `r8-analyzer` | DEV | Gate opcional sobre reglas keep |
| `android-profiler` | DEV, QA | Diagnóstico de rendimiento (opcional) |
| `play-policy-insights`, `android-intent-security` | DEV | Revisiones opcionales de cumplimiento y seguridad |
| `adaptive` | DEV | Interfaces adaptables (opcional) |

### 2.2 Resolución desde la web y composición (ADR-009, 010 y 011)

**Referenciar, no copiar.** Un wrapper fino con prefijo `devkit-` enruta al skill oficial; no hay copia versionada en el repo.

**Siempre desde la web (ADR-011).**
1. Al crear un run, un `SkillSourcePort` resuelve la última versión oficial (última release de `github.com/android/skills`) y la guarda en la caché del run. Adaptadores: GitHub por tag/SHA y CLI `android skills add|update --project <caché>`.
2. El manifiesto registra `{origen, tag, commit_sha, content_hash}`. Un run reanudado conserva su versión para ser reproducible; `run refresh-skills` la actualiza y registra qué cambió.
3. Una copia instalada localmente solo sirve de fallback sin conexión y queda marcada como "versión desconocida".
4. Reglas de seguridad en `03` §2.10: lista blanca de orígenes, sin ampliación de permisos y scripts con aprobación.

**Composición, no fusión (ADR-010).** Con el capability manifest (04 §3.1) no hace falta un skill fusionado: para una tarea como migrar XML a Compose se cargan juntos el skill oficial (procedimiento, siempre actual), `devkit-migrate-xml-to-compose` (convenciones del equipo) y el experto del stack. Precedencia: políticas y seguridad, luego procedimiento oficial y, en decisiones de estilo y arquitectura del equipo, las convenciones DevKit. Los conflictos se registran como decisión. Donde el solape sea total, el skill DevKit se reduce a un delta de convenciones (WP-10.8).

Backend Kotlin/Ktor y Spring/Java ya tienen orquestador y skills; se añaden como perfiles siguiendo el mismo formato (WP-10.5), fuera del alcance obligatorio actual.

### 2.3 iOS: activos oficiales

No hay un repositorio de skills oficial equivalente a `android/skills` en lo consultado. Lo oficial es: servidor MCP de Xcode (`xcrun mcpbridge`), `xcrun simctl`, `devicectl`, XCUIAutomation y los skills y plug-ins internos de Xcode (`01b` §4.2). Uso en QA: `07` §5.3.

## 3. Rutas protegidas por perfil (ADR-005)

| Perfil | Además de las comunes (CI, `infra/**`, `CODEOWNERS`, `.env*`) |
|---|---|
| Android | `gradle/wrapper/**`, `**/*.keystore`, `**/*.jks`, `fastlane/**`, `google-services.json` si contiene claves |
| iOS | `**/*.p12`, `**/*.mobileprovision`, `fastlane/**`, `*.xcconfig` con firma |
| KMP/CMP | Las de Android e iOS + `gradle/wrapper/**` |
| Python | `.env*`, ficheros de credenciales, `Dockerfile`/`docker-compose*` de despliegue, `*.lock` solo con aprobación (cambio de dependencias) |

## 4. Contratos que cada perfil debe cumplir

1. **Detector**: devuelve `{stack, subtype, confidence, evidence[]}`; si es ambiguo, pregunta (regla ya existente).
2. **Gate runners**: un runner por gate requerido, salida con el esquema común de evidencia (02) y `findings.json` (05).
3. **Runner de test/QA**: DEV produce y conserva resultados unitarios/de componente; QA ejecuta
   exclusivamente integration/E2E y produce `execution-report.json` (07). Cada perfil declara
   capacidades `automated|assisted|manual`, target (local/Docker/entorno compartido), health/readiness,
   captura de logs/tráfico y evidencia nativa. Los resultados automáticos se originan en un runner;
   los manuales/asistidos requieren atestación y adjuntos identificados como evidencia humana.
4. **Handoffs**: el orquestador del perfil ya existente sigue siendo el punto de enrutado; el especialista de área lo invoca, no lo reemplaza.
5. **Evaluaciones**: al menos un fixture por perfil en 08.
6. **Capacidades**: cada perfil declara por área (INIT, DEV, INT, QA) los agentes, skills y herramientas requeridos y opcionales; INIT los resuelve en `capability-manifest.json` (04 §3.1).

## 5. Work packages

| WP | Entregable | Aceptación |
|---|---|---|
| WP-10.1 | Esquema `StackProfile` y registro de perfiles | Perfiles Android, iOS, KMP, CMP y Python cargables y validados |
| WP-10.2 | Detector multi-stack (reutiliza reglas de los orquestadores) | Fixtures de los 5 stacks (y de repos mixtos) detectados; ambigüedad → pregunta |
| WP-10.3 | Gate runners por perfil sobre una interfaz común | Un runner de referencia por perfil pasa el contract test |
| WP-10.4 | Skills de testing que faltan: KMP/CMP y Python (Android lo cubre el skill oficial `testing/testing-setup`, vía wrapper; iOS ya tiene `devkit-swiftui-testing-xctest`) | Skills con prefijo `devkit-`, validados con `devkit-validate-skill.sh` |
| WP-10.5 | Perfiles Backend Kotlin/Ktor y Spring/Java (opcional) | Mismo contrato; sin cambios en el núcleo |
| WP-10.6 | Detección y wrappers `devkit-` de los activos oficiales de Android (ADR-009) | INIT registra cuáles están disponibles; ausencia degrada sin fallar |
| WP-10.7 | Inventariar activos oficiales equivalentes de iOS | **Hecho** (§2.3 y `01b` §4.2) |
| WP-10.9 | Skill `devkit-android-gradle-modularization`: Gradle Kotlin DSL, version catalogs, convention plugins y módulos por capas (Android Compose y Legacy) | **Hecho**; skill en `skills/android/compose/`, registrado en DEV de ambos perfiles |
| WP-10.8 | Reducir `devkit-migrate-xml-to-compose` a un delta de convenciones sobre el skill oficial (ADR-010) | Sin pasos duplicados; el manifiesto carga ambos |
| WP-10.10 | Convenciones de UI por proyecto: `conventions.android.ui` en `project.yaml`, skill `devkit-android-xml-conventions` y `devtools gate conventions` (evidencia `ui_conventions`) | **Hecho**; `runtime/conventions.py`; `context build` las incluye; revisa solo líneas añadidas de `res/layout*/**.xml`; el gate pasa a requisito de `DEV.GATES` cuando el proyecto declara las convenciones; guía en [17](17-convenciones-ui-proyecto.md) |

## 6. Dependencias

10 se diseña en la Ola 1 (junto a 02 y 03) para que 04–07 nazcan stack-agnósticos; los runners (WP-10.3) se entregan con cada área.

### 5b. Estado de implementación

| WP | Estado | Notas |
|---|---|---|
| WP-10.1 | Hecho | `runtime/stacks.py`: perfiles Android Compose/Legacy, iOS SwiftUI/UIKit, KMP, CMP, Python, Backend Kotlin y Spring, con capacidades por área y rutas protegidas; `validate_registry()` y `devtools stack profiles` |
| WP-10.2 | Hecho | Detector multi-stack con fixtures de los perfiles y un monorepo mixto (ver 04 §6b) |
| WP-10.3 a 10.8 | Pendiente | Gate runners, skills de testing, perfiles opcionales y deltas de skills |
