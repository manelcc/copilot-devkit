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
4. Modo `runtime` por área, en este orden: INIT → DEV → INT → QA.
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
