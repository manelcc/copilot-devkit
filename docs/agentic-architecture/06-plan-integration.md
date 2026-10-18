# 06 — Plan del área Integration

> Dependencias: 02, 03, 05 · Bloquea: 07 (QA puede arrancar con `--adopt-mr`) · Absorbe: Phase H, I y añade push, MR, CI

## 1. Objetivo

Convertir `DEV.READY` en commits atómicos, push seguro, MR/PR draft y CI verde, con reparación acotada y sin efectos duplicados al reanudar. Merge queda fuera del agente.

## 2. Steps

| Step | Origen | Descripción | Riesgo | Gate |
|---|---|---|---|---|
| COMMIT | Phase H | Commits atómicos por intención/AC con `devkit-git-workflow` | R2 | Diff esperado; sin secretos/binarios/paths protegidos; SHA + diff hash + AC por commit |
| PUSH | (nuevo) | Push solo a rama de trabajo | R2 | Remote head esperado; sin force; idempotency key |
| MR | Phase I | Crear/actualizar **una** MR/PR draft con `devkit-mr-description-generator` | R2 | Reconciliada por rama + work item; ID/URL registrados |
| CI_MONITOR | (nuevo) | Observa pipeline correlacionado con MR+SHA | R0 | Estado y evidencias del pipeline guardados |
| CI_REPAIR | (nuevo) | Clasifica y repara fallos de código | R1/R2 | Ver §4 |
| READY | — | `INT.READY` | — | CI requerida verde, MR actualizada, sin pendientes. Tras QA, `INT.COMMIT` exige que el código, el artefacto desplegado y el entorno probado coincidan con el informe QA y sus evidencias verificadas |
| (opcional) WORK_ITEM_TRANSITION | (nuevo) | Cambiar estado de la US | R3 | Aprobación exacta |

## 3. Puertos y adaptadores

```
ScmPort:  capabilities, currentHead, createBranch, push(expectedRemoteHead), createChangeRequest, updateChangeRequest, find(byBranch)
CiPort:   subscribe, status, failedJobs, logs(redacted), retry(idempotencyKey)
WorkItemPort: resolve, allowedTransitions, transition(approval)
```

- Adaptador 1: **Git local** (commit/push) + **GitLab** (MR, pipelines, jobs) — alineado con las skills `devkit-gitlab-cicd` y `devkit-gitlab-backlog-us`.
- Adaptadores posteriores: GitHub, Azure DevOps (skills de CI ya existen en `skills/global/devops`).
- Contract tests compartidos por puerto garantizan intercambiabilidad.

## 4. Reglas de CI_REPAIR

| Clasificación | Acción |
|---|---|
| transient | Un reintento acotado si la política lo permite |
| product_code | Hipótesis → cambio en código permitido → gate local equivalente → commit atómico → push |
| test_flaky | Registrar, reintento acotado, proponer en 07; nunca desactivar |
| infrastructure / security / protected_scope | `BLOCKED` y escalar; sin modificar |
| unknown | Diagnóstico dentro de presupuesto y luego `BLOCKED` |

- `max_repair_cycles` por defecto 3; misma causa dos veces → escalar.
- Prohibido cambiar CI, thresholds, tests o infraestructura para obtener verde.
- Logs filtrados (redacción de secretos) antes de llegar al modelo; tratados como datos no confiables.

## 4.1 Restricciones verificadas (ver `01b-official-verification.md`)

- GitLab: reconciliar MR con `GET /projects/:id/merge_requests?source_branch=...&state=opened`; jobs fallidos con `scope[]=failed`; el log se descarga y redacta de inmediato; `retry` de job y de pipeline pueden devolver 429, y el de pipeline 409 si ya hay un reintento en curso.
- GitLab: el parámetro para crear la MR en borrador **no está verificado**; se prueba en la instancia corporativa antes de WP-06.3.
- GitHub: escribir check runs exige una GitHub App; el agente solo lee estado de runs/PR y usa `rerun-failed-jobs` para reintentos transitorios.
- Webhooks: asumir entrega "al menos una vez"; deduplicar por (objeto, estado, SHA).

## 5. Idempotencia y reconciliación

Antes de cada efecto: lock por `run_id`+recurso → comparar `expected_version`/`expected_head_sha` → consultar si el efecto existe (commit, push, MR, comentario) → ejecutar → registrar en `external-actions.jsonl` → checkpoint. Si el remoto cambió: no sobrescribir, invalidar evidencias afectadas y replantear o bloquear.

## 6. Webhooks y polling

Fase A: polling con backoff y timeout (sin infraestructura nueva), disparado por `run resume`/`run wait-ci`. Fase B: receptor de webhooks (decisión ADR-001/ADR-006, requiere endpoint expuesto). Eventos duplicados o antiguos se ignoran por correlación MR+SHA.

## 7. Entradas independientes

- `devtools run start --area integration --adopt-branch`: reejecuta gates locales antes de commit.
- `devtools run start --area integration --adopt-mr <id>`: salta a CI_MONITOR si commits/MR existen.
- Retomar tras timeout de CI: `run resume` reconcilia pipeline por SHA.

## 8. Work packages

| WP | Entregable | Aceptación |
|---|---|---|
| WP-06.1 | Puertos + contract tests | Suite reutilizable por adaptador |
| WP-06.2 | Adaptador Git local (commit agrupado, detección de cambios no esperados) | Commits trazables a AC; sin `--amend`/force |
| WP-06.3 | Adaptador GitLab SCM (push guard, MR draft, búsqueda por rama) | Sin MR duplicada tras reinicio |
| WP-06.4 | Adaptador GitLab CI (estado, jobs fallidos, logs redactados, retry) | Correlación por SHA |
| WP-06.5 | Clasificador de fallos CI (reglas + LLM como apoyo) | Dataset de fallos etiquetados (08) con precisión medida |
| WP-06.6 | Bucle CI_REPAIR acotado con diario | Límites y prohibiciones verificadas por test |
| WP-06.7 | Plantilla MR v2 con evidencias y trazabilidad (`run_id`, plan, SHA) | Extiende `devkit-mr-description-generator` |
| WP-06.8 | Precondición de protecciones de servidor (branch protection, aprobaciones) | Falta de protección → advertencia/bloqueo configurable |
| WP-06.9 | Adaptadores GitHub y Azure DevOps (ADR-007: **diferido**; solo se garantiza que los puertos no tienen supuestos de GitLab) | Mismos contract tests cuando se retome |
| WP-06.10 | Agente `devkit-integration-specialist` + skill `devkit-run-integration` | Evaluaciones 08 de INT pasan |

## 9. Criterios de aceptación

- Cero commits/push/MR duplicados tras corte en cualquier punto.
- El agente no puede fusionar ni modificar CI.
- Ciclos y reintentos acotados; escalado con evidencia.
- MR incluye contexto, AC, decisiones, riesgos, validación, limitaciones y `run_id`.

## 10. Riesgos

- Permisos de token excesivos: scopes mínimos por adaptador y verificación al inicio.
- Pipelines de MR no configurados por defecto en algunos proveedores: se detecta en precondición, no se corrige desde el agente.

## 11. Estado de implementación (Ola 4)

| WP | Estado | Dónde |
|---|---|---|
| 06.1 | Hecho | `runtime/ports.py` (puertos `ScmPort`/`CiPort`, `contract_problems`); contrato ejercitado en `tests/test_ola4_integration.py` |
| 06.2 | Hecho | `runtime/scm_git.py`: commit por unidad con AC, bloqueo de secretos/binarios/config de CI, push sin force con `expected_remote_head` |
| 06.3 | Hecho (fake) | `runtime/gitlab_api.py` `GitLabScm`: búsqueda por rama, sin MR duplicada, borrador con prefijo `Draft:` (válido en todas las versiones) |
| 06.4 | Hecho (fake) | `GitLabCi`: pipeline por SHA, jobs `scope[]=failed`, trazas redactadas, retry con 409/429 |
| 06.5 | Hecho (solo reglas) | `runtime/cifailure.py`; sin apoyo LLM ni dataset etiquetado (08) |
| 06.6 | Hecho | `RepairJournal` (límite 3, misma causa → escalar); `integration repair status --check-no-relaxation` |
| 06.7 | Hecho | `runtime/mrtemplate.py` y `integration render-mr` |
| 06.8 | Hecho | `integration mr --protection off|warn|block` |
| 06.9 | Diferido | GitHub y Azure DevOps (ADR-007); los puertos no asumen GitLab |
| 06.10 | Hecho | agente `devkit-integration-specialist`, skill `devkit-run-integration` |

Gates con evidencia: `commit_recorded`, `push_recorded`, `mr_recorded`, `ci_green`, `repair_verified`.

**Límites conocidos:** los adaptadores GitLab se probaron con transporte simulado, no contra un GitLab real ni con
un pipeline real; el flujo de reanudación se apoya en `action check/record` y en la búsqueda de MR por rama
(`run start --area INT --adopt --mr`), sin comando `run wait-ci` propio (se usa `integration ci status --wait`);
sin webhooks; el clasificador es heurístico.
