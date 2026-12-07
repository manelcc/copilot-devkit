# 09 — Plan de migración, consolidación y portabilidad

> Dependencias: avanza en paralelo a 04–07; cierra tras ellas · Objetivo: pasar del ciclo conducido por chat al runtime sin romper a los equipos consumidores

## 1. Principios

1. Strangler: coexistencia de `lifecycle.mode: legacy | shadow | runtime` por proyecto consumidor.
2. Un solo punto de verdad por artefacto (sin duplicados `.github/` vs raíz).
3. Cada paso es reversible volviendo a `legacy`.
4. Convenciones DevKit: prefijo `devkit-`, validación con `scripts/devkit-validate-skill.sh`, simetría agents/skills/prompts.

## 2. Modos de ciclo

| Modo | Comportamiento | Uso |
|---|---|---|
| `legacy` | Ciclo actual por chat, sin estado | Estado actual |
| `shadow` | Ciclo actual + escritura paralela de estado vía `run checkpoint`; sin enforcement | Medir fidelidad del estado (Ola 2–3) |
| `runtime` | Estado y gates mandan; el chat solo razona | Destino |

## 3. Cambios sobre artefactos existentes

| Artefacto | Cambio |
|---|---|
| `skills/global/devkit-development-lifecycle` | Se reduce a router de áreas + modo; la lógica pasa a `devkit-run-initialization|development|integration|qa` |
| `devkit-development-lifecycle-orchestrator` y orquestadores por stack | Eliminan Regla de Oro duplicada; invocan `run start`; mantienen detección de subtipo y routing |
| `devkit-project-config-wizard` | Emite `project.yaml` (+ md legado durante una versión) |
| `devkit-clean-code-guardian`, `devkit-clean-architecture-quality` | Añaden salida `findings.json` |
| `devkit-mr-description-generator` | Plantilla v2 con `run_id` y evidencias |
| `devkit-qa-testcase-agent` | Modo runtime (07) |
| `docs/plan-implementation/_TEMPLATE-implementation-plan.md` | Versión v2 con matriz AC→cambio→test→riesgo |
| CLI `devtools` | Nuevos grupos: `run`, `config`, `policy`; `scaffold` genera `.devkit/` y `.gitignore` |
| Agentes nuevos | `devkit-initialization-specialist`, `devkit-development-specialist`, `devkit-integration-specialist`, `devkit-qa-specialist` |
| `devkit-ai-architecture-expert` | Sin cambios; dueño de los ADR |

## 4. Consolidación del repositorio (G9)

| WP | Entregable | Aceptación |
|---|---|---|
| WP-09.1 | Decidir fuente única entre `.github/{skills,agents}` y `{skills,agents}/` y automatizar la copia con `devtools sync` | Sin ficheros divergentes; CI lo comprueba |
| WP-09.2 | Renombrar/retirar agentes sin prefijo `devkit-` o duplicados | Lista de alias y retirada documentada |
| WP-09.3 | Actualizar `docs/DEVKIT-REFERENCE.md` y `README.md` | Reflejan áreas, entry points y modos |

## 5. Plan de adopción por proyecto consumidor

1. `devtools sync` trae nuevos artefactos y esquemas.
2. `devtools config migrate` genera `.devkit/project.yaml` desde el md existente y lo valida.
3. Modo `shadow` en una US real; comparar estado vs git y vs informes.
4. Modo `runtime` por área, en este orden: INIT → DEV → QA → INT.
5. Retirar `legacy` tras **dos US completas** en `runtime` sin incidentes de política ni duplicados externos.

## 6. Portabilidad multi-stack y multi-proveedor

> Los perfiles se definen en `10-stack-profiles.md` (Ola 1). Aquí solo se valida su portabilidad y se retiran duplicados.

| WP | Entregable | Aceptación |
|---|---|---|
| WP-09.4 | Perfiles por stack: Android Compose, Android Legacy, iOS SwiftUI, iOS UIKit, KMP, CMP | Cada perfil con comandos y gates por defecto probados en fixtures |
| WP-09.5 | Backend Kotlin/Python/Spring con el mismo runtime (solo perfiles y runners distintos) | Prueba de humo con un fixture por stack |
| WP-09.6 | Contract tests multi-proveedor (GitLab, GitHub, Azure DevOps) | Mismos escenarios, mismos resultados |
| WP-09.7 | Evaluar runtime headless/event-driven (ADR-001, fase B) | Decisión con evidencia: coste, latencia, operación |

## 7. Criterios de aceptación del programa

Los del plan maestro (§7), más:

- Un proyecto consumidor puede volver a `legacy` en minutos.
- Documentación y `list`/`validate` del CLI reflejan los artefactos nuevos.
- Ningún artefacto nuevo sin prefijo `devkit-` ni sin pasar `devkit-validate-skill.sh`.

## 8. Riesgos

- Fatiga de cambio en equipos: modo `shadow` sin fricción y beneficios visibles (`run status`).
- Deriva entre copias de artefactos: WP-09.1 antes de crear los agentes nuevos.

## 9. Estado de implementación (Ola 7)

| WP | Estado | Dónde |
|---|---|---|
| Migración de config | Hecho | `devtools config migrate [--write] [--force]` (md legado → `project.yaml`, conserva `agent/repository/qa/baseline/lifecycle`) |
| Reversibilidad | Hecho | `devtools config set-mode legacy|shadow|runtime` |
| 09.1 | Parcial | `devtools repo audit [--strict]` detecta divergencia y artefactos solo en `.github/`. Hoy: 0 copias divergentes; **14 skills y 11 agentes legados solo en `.github/`** sin prefijo (ver abajo). La copia automática no se ha cambiado |
| 09.2 | Parcial | El informe `aliases` mapea cada nombre legado a su equivalente `devkit-`; **no se ha retirado nada** (afecta a consumidores: decisión del equipo) |
| 09.3 | Hecho | `docs/DEVKIT-REFERENCE.md` documenta áreas, entry points, modos y reversión |
| 09.4 / 09.5 | Parcial | Test por perfil: los 9 perfiles resuelven todos sus agentes y skills en este repo; fixtures de detección para Android Compose/Legacy y Python (el resto, en `test_stackdetect.py`). No se ejecutan comandos de build reales |
| 09.6 | Parcial | Contrato de puertos probado con GitLab (transporte simulado) y una implementación en memoria; GitHub y Azure DevOps sin adaptador |
| 09.7 | Hecho | `11-adr-001-fase-b-headless.md`: propuesta de no adoptar fase B aún, con criterios de reevaluación |

**Retirada aplicada en el cierre:** los artefactos legados sin prefijo se retiraron de `.github/`; `clean-architecture`, `kotlin-server-quality-skill` y `scrum-master-create-epics` se promovieron a `skills/` con prefijo `devkit-`; las referencias vivas se renombraron y `repo audit --strict` devuelve 0 hallazgos (test de repo). Lista original: agentes legados con equivalente `devkit-`: android-expert-pattern,
kotlin-expert-pattern, kotlin-mcp-expert, kotlin-server-quality, payload-logging-trace, qa-testcase-agent,
scrum-master, x-correlation-id-strategy. Sin equivalente (hay que decidir renombrar o retirar): devops-agent,
feature-lifecycle-agent, project-orchestrator. Skills con equivalente: android-patterns, clean-code-guardian,
kotlin-mcp-server-generator, logging-kotlin, mr-description-generator, postgresql-crud, unit-testing-kotlin. Sin
equivalente: clean-architecture, clean-architecture-python-quality, git-operations, kotlin-server-quality-skill,
middleware-webscraping-contract, scrum-master-create-epics, scrum-master-create-us.

**Cierre posterior:** `devkit-development-lifecycle` es ya un router (detalle en `references/legacy-phases.md`) y la Regla de Oro vive una sola vez; plantilla v2 de plan; `findings.json` en los guardianes ya existía; adaptador GitHub (`runtime/github_api.py`, seleccionado por `provider` en `.devkit/environments/<env>.yaml`). Azure DevOps sigue diferido.

**Pendiente original de la Ola 7 (histórico):** reducir `devkit-development-lifecycle` a router puro y quitar la Regla de Oro duplicada de
los orquestadores (el modo `runtime` ya delega); plantilla v2 de plan de implementación; salida `findings.json` en
los guardianes de calidad; adaptadores GitHub/Azure DevOps; aplicar el criterio de retirada de `legacy` (dos US reales
en `runtime`), que no se puede cumplir sin uso real.
