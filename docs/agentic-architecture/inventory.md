# Inventario de artefactos DevKit (WP-01.1)

> Fecha: 2026-10-09 · Método: listado de `agents/`, `.github/agents/`, `skills/`, `.github/skills/`, `prompts/`, `instructions/`.
> Limitación: no se ha comparado el contenido de los duplicados (solo nombres y rutas). Pendiente un `diff` por pareja antes de WP-09.1.

## 1. Orquestadores y especialistas mobile (base reutilizable)

| Stack | Orquestador | Especialistas / skills |
|---|---|---|
| Android | `agents/android/devkit-android-project-orchestrator` | compose: `devkit-android-compose-expert`, `devkit-android-expert-pattern`, `devkit-android-clean-architecture-quality`; legacy: `devkit-android-legacy-expert`; skills: `devkit-android-patterns`, `devkit-android-gradle-modularization`, `devkit-jetpack-compose-patterns`, `devkit-migrate-xml-to-compose`, `devkit-android-xml-java-patterns`, `devkit-android-clean-architecture-quality` |
| iOS | `agents/ios/devkit-ios-project-orchestrator` | swiftui: `devkit-ios-swiftui-expert`, `devkit-ios-clean-architecture-quality`; uikit: `devkit-ios-uikit-expert`; skills: `devkit-ios-patterns`, `devkit-ios-swift-concurrency`, `devkit-swiftui-testing-xctest`, `devkit-uikit-patterns` |
| KMP | `devkit-kmp-project-orchestrator` | `devkit-kmp-expert`, skill `devkit-kmp-shared-module-patterns` |
| CMP | `devkit-cmp-project-orchestrator` | `devkit-cmp-expert`, skill `devkit-cmp-ui-patterns` |
| Global | `devkit-development-lifecycle-orchestrator`, `devkit-devops-orchestrator`, `devkit-scrum-master`, `devkit-qa-testcase-agent`, `devkit-gitlab-backlog-us-agent`, `devkit-ai-architecture-expert` | skills globales: lifecycle, git-workflow, mr-description-generator, clean-code-guardian, clean-architecture-quality, project-config-wizard, test-strategy-planning, user-story-authoring, backlog-planning, devops (gitlab/github/azure/environments) |
| Backend | kotlin-ktor, python, spring-java | fuera del alcance mobile; reutilizan el mismo runtime vía perfiles (09) |

## 2. Duplicados y deriva

| Hallazgo | Evidencia | Acción (plan) |
|---|---|---|
| `.github/agents/` contiene 11 agentes sin prefijo `devkit-`: `android-expert-pattern`, `devops-agent`, `feature-lifecycle-agent`, `kotlin-expert-pattern`, `kotlin-mcp-expert`, `kotlin-server-quality`, `payload-logging-trace`, `project-orchestrator`, `qa-testcase-agent`, `scrum-master`, `x-correlation-id-strategy` | listado de `.github/agents` | 09 / WP-09.2 |
| Pares duplicados con y sin prefijo en `.github/agents` (p. ej. `kotlin-expert-pattern` y `devkit-kotlin-expert-pattern`) | idem | 09 / WP-09.1 |
| `.github/agents/_TEMPLATE.agent.md` aparece registrado como agente (`<agent-name>`) en la lista de agentes del entorno | lista de agentes de la sesión | Excluir plantillas del registro; 09 |
| `.github/skills/` conserva 14 skills con nombres antiguos (`android-patterns`, `clean-code-guardian`, `git-operations`, `mr-description-generator`, `scrum-master/*`, …) y copias de `global/devops` | listado | 09 / WP-09.1 |
| Existen además copias en `~/.copilot/skills/` (salida de `devtools sync`) | lista de skills de la sesión | Esperado; el origen único debe ser `skills/` |
| `instructions/` mezcla `backend-kotlin.instructions.md` y `devkit-backend-kotlin.instructions.md` | listado | 09 |
| Hay carpetas de `instructions/` y `prompts/` vacías (`.gitkeep`) para casi todos los stacks | listado | Rellenar con prompts de entrada por área (02–07) |
| Agente `feature-lifecycle-agent` solapa con `devkit-development-lifecycle-orchestrator` | nombres y propósito | Retirar o alias; 09 |

## 3. Huecos frente a la arquitectura objetivo

| Hueco | Impacto | Plan |
|---|---|---|
| No hay skill de testing Android (solo `devkit-unit-testing-kotlin` para backend y `devkit-swiftui-testing-xctest` para iOS) | Gates y QA Android sin guía propia | 05, 07 (nuevo skill `devkit-android-testing`) |
| No hay skill de calidad de arquitectura para Android legacy ni iOS UIKit | Gates D.2 genéricos | 05 |
| No hay skills de SCM/CI en runtime (solo generación de pipelines) | No hay push/MR/monitorización | 06 |
| No hay prompts de entrada para el ciclo (`prompts/global/` vacío salvo backlog) | Sin puntos de entrada por área | 02–07 |
| Sin esquemas JSON de estado/evidencia | Persistencia no verificable | 02 |
| Sin tests del CLI más allá del paquete vacío `cli-tools/tests/__init__.py` | Riesgo al ampliar `devtools` | 02 / WP-02.9 |

## 4. Activos externos de Android (fuera del repo)

Ubicación: `~/.claude/skills/`. Contenido leído: `android-cli` (con `references/interact.md` y `references/journeys.md`). Los demás (`agp-9-upgrade`, `edge-to-edge`, `migrate-xml-views-to-jetpack-compose`, `navigation-3`, `play-billing-library-version-upgrade`, `r8-analyzer`) solo se han listado por nombre y descripción.

- El CLI `android` ofrece: `sdk`, `create`, `describe`, `docs search/fetch`, `emulator`, `run`, `layout` (árbol de UI en JSON), `screen capture/resolve`, `skills`, `update`, `init`, `info`.
- Define **journeys**: XML de acciones en lenguaje natural que el agente evalúa una a una, con resultado `PASSED/FAILED/SKIPPED` y lista de comandos adb ejecutados.
- Qué implica: base para QA en dispositivo y regresión (07 §5.2), políticas de dispositivo (03 §2.9) y detección en INIT (04). Verificado en línea el 2026-10-09 (`01b-official-verification.md` §4.1); la fuente de verdad es `github.com/android/skills`, no la copia local.
- Solape: `migrate-xml-views-to-jetpack-compose` con `devkit-migrate-xml-to-compose` (ADR-009 en `10-stack-profiles.md`).

## 5. Conclusión

La base de especialistas por stack es suficiente; la brecha está en estado, políticas, SCM/CI, QA mobile y consolidación de duplicados. No hace falta crear agentes por stack nuevos: los especialistas por área (INIT/DEV/INT/QA) son transversales y delegan en los existentes.
