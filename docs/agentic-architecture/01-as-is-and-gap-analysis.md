# 01 — Análisis as-is y brechas

> Base de evidencia: lectura de `skills/global/devkit-development-lifecycle/SKILL.md`, `agents/global/devkit-development-lifecycle-orchestrator.agent.md`, `agents/android/devkit-android-project-orchestrator.agent.md`, `docs/plan-implementation/_TEMPLATE-implementation-plan.md`, `cli-tools/devtools/cli.py` y listados de `skills/`, `agents/`, `cli-tools/devtools/commands/`.
> Pendiente de revisión en profundidad: orquestador iOS, KMP/CMP, skills de wizard y MR (ver WP-01.1).

## 1. Qué existe

| Elemento | Ubicación | Rol actual |
|---|---|---|
| Ciclo completo | `skills/global/devkit-development-lifecycle` | Fases -1, 0, A–I secuenciales, conducidas por chat |
| Orquestador genérico | `agents/global/devkit-development-lifecycle-orchestrator.agent.md` | Config, rama, delega por stack |
| Orquestadores por stack | `agents/android/`, `agents/ios/`, `agents/multiplatform/*`, `agents/backend/*` | Detectan subtipo y enrutan skills |
| Config del ciclo | `.github/devkit-project.config.md` (wizard) | Tests, gates, umbrales, commits, MR |
| Gates de calidad | `devkit-clean-code-guardian`, `devkit-clean-architecture-quality` | Informes en `docs/quality/...` |
| QA | `devkit-qa-testcase-agent`, `devkit-test-strategy-planning` | Casos y smoke en `docs/test-cases`, `docs/smoke-test` |
| Git/MR | `devkit-git-workflow`, `devkit-mr-description-generator`, `devkit-gitlab-backlog-us` | Commits y descripción MR |
| CI/CD | `skills/global/devops/*` | Generación de pipelines |
| Expertos mobile | `skills/android/*`, `skills/ios/*` | Patrones, arquitectura, testing XCTest |
| CLI | `cli-tools/devtools` (`sync`, `scaffold`, `validate`, `list`, `promote`) | Distribución de artefactos |

## 2. Mapeo fases actuales → áreas objetivo

| Fase actual | Área objetivo | Observación |
|---|---|---|
| -1 Regla de Oro (rama) | INIT + Policy | Pasa a política `no_work_on_protected_branch` en código |
| 0 Config | INIT.CONFIG | Config en Markdown; falta esquema validable |
| A.1–A.1.3 Plan, expertos, test cases | INIT.CONTEXT / INIT.PLAN | Persisten docs, no estado del flujo |
| A.1.4 Hard stop de plan | INIT.PLAN (aprobación) | Aprobación solo en chat |
| B Implementación (auto/manual/híbrido) | DEV.IMPLEMENT | Modo híbrido ya existe: base para entry-point manual |
| C Tests | DEV.GATES | |
| D Quality gates + D.5 | DEV.GATES | Persisten informes; decisiones LOW anotadas en md |
| E Bucle de corrección | DEV.GATES (reparación) | Límite `MAX_ITERATIONS` reutilizable |
| F E2E / G Smoke | QA | Hay plan/fichas, informes y runner Android con evidencia básica; todavía no se demuestra de forma obligatoria que un PASS proceda de una ejecución real. No hay runner funcional para todos los perfiles ni flujo estructurado para manual/asistido |
| H Commits atómicos | INT.COMMIT | |
| I MR description | INT.MR | |
| — Push, creación MR, CI | INT.PUSH/MR/CI | **No existen** |

## 3. Brechas críticas

| # | Brecha | Impacto | Plan |
|---|---|---|---|
| G1 | No hay estado estructurado del run; el progreso vive en el chat | No se puede reanudar con fiabilidad | 02 |
| G2 | Aprobaciones y hard stops son texto en prompts, sin cumplimiento por código | Autonomía no gobernable | 03 |
| G3 | Config solo en Markdown sin esquema | Sin validación ni overrides | 03 |
| G4 | Sin adopción de trabajo en curso (no se puede entrar en DEV/INT/QA) | No cumple "iniciar en distintas áreas" | 02, 04 |
| G5 | Sin evidencia machine-readable de gates (informes en prosa) | Transiciones no verificables | 02, 05 |
| G6 | No hay integración SCM/CI (push, MR, pipeline, reparación) | Pipeline incompleto | 06 |
| G7 | QA no valida de forma estricta la procedencia de los resultados ni la integridad de las evidencias; permite informes externos, casos omitidos y capa unitaria. Ejecución Android limitada y faltan adaptadores/flujo manual en otros perfiles | Riesgo de falso PASS y de no verificar la integración; la evidencia no identifica de forma suficiente qué entorno/artefacto se probó | 07, 08, 10 |
| G8 | Sin trazas, métricas ni evaluaciones del propio ciclo | Sin forma de medir regresiones del agente | 08 |
| G9 | Artefactos duplicados (`.github/skills|agents` vs `skills|agents`) y agentes con nombres sin prefijo `devkit-` | Deriva y ambigüedad | 09 |
| G10 | Orquestadores por stack con lógica duplicada de Regla de Oro | Mantenimiento | 03, 09 |
| G11 | Sin protección de paths ni scopes de credenciales | Riesgo de seguridad | 03 |

## 4. Fortalezas a conservar

- Regla de Oro de rama y protocolo de aprobación git.
- Gates independientes con persistencia de informes y clasificación HIGH/MEDIUM/LOW.
- Límite de iteraciones y escalado al usuario.
- Handoffs por stack y política de routing de calidad.
- Modo híbrido de implementación.

## 5. Riesgos de la migración detectados

- El skill actual es muy largo (>500 líneas) y mezcla orquestación, políticas y plantillas; al dividirlo por áreas hay que preservar comportamientos de hard stop.
- Orden actual: E2E/smoke antes de commits; el diseño objetivo los mueve al área QA entre DEV e INT. Ver decisión D-QA-2 en `07`.

## 6. Work packages de esta fase

| WP | Entregable | Aceptación |
|---|---|---|
| WP-01.1 | Inventario completo de agentes/skills/prompts por stack, con duplicados y huérfanos | `docs/agentic-architecture/inventory.md` generado y revisado. **Estado: hecho (falta diff de contenido entre duplicados)** |
| WP-01.2 | Verificación oficial de APIs/scopes GitLab, GitHub, Azure DevOps y del runtime elegido | Tabla hecho/fuente/fecha; lo no confirmado queda marcado. **Estado: parcial, ver `01b-official-verification.md` §6** |
| WP-01.3 | ADR-001..006 redactados | Aprobados por el equipo |
| WP-01.4 | Trace de dos US reales ya completadas contra la máquina de estados | Lista de pasos reales no cubiertos |
