# 00 — Plan maestro: ciclo de desarrollo mobile agéntico, autónomo y reanudable

> Estado: propuesta para aprobación · Propietario: `devkit-ai-architecture-expert` · Sigue a: `01-as-is-and-gap-analysis.md`

## 1. Objetivo

Seguimiento de DEVKIT-01 a DEVKIT-05 (2026-11-09): [plan aprobado de aprobaciones y evidencia manual](devkit-plan-manual-evidence-chat-approvals.md) y [procedimiento comun para proyectos consumidores](devkit-guide-manual-run-recovery.md). La entrega conserva gates, historial y autorizacion humana entre areas.


Convertir el ciclo actual (`devkit-development-lifecycle`, conducido por chat) en un **workflow durable, gobernado y reanudable** que:

1. Pueda **iniciarse en cualquier área** (Initialization, Development, Integration, QA) si se cumplen sus precondiciones.
2. **Persista** dónde estaba el trabajo y qué queda pendiente, para retomarlo días después.
3. Separe lo **determinista** (estados, gates, políticas, idempotencia) de lo **razonado por LLM** (análisis, código, diagnóstico).
4. Se migre **por áreas**, sin romper el ciclo actual mientras dure la transición.
5. Mantenga una frontera explícita entre DEV y QA: DEV demuestra calidad de implementación
   (incluidos tests unitarios); QA comprueba integración y recorridos end-to-end contra un
   entorno identificado, mediante ejecuciones automáticas y pruebas asistidas por una persona.

## 2. Decisión arquitectónica central

Dos capas, con contrato único entre ellas:

```
+-----------------------------------------------------------+
| Capa de razonamiento (LLM)                                |
| Agentes DevKit existentes + nuevos especialistas por área |
| Leen/escriben estado SOLO vía `devtools run ...`          |
+----------------------------+------------------------------+
                             | contrato: StepResult / Evidence (JSON Schema)
+----------------------------v------------------------------+
| Capa determinista (runtime Python en cli-tools/devtools)  |
| StateStore | StateMachine | GateEngine | PolicyEngine     |
| ApprovalService | ArtifactStore | Event log | Ports       |
+----------------------------+------------------------------+
                             |
+----------------------------v------------------------------+
| Adaptadores: Git local | GitLab | GitHub | Azure DevOps    |
| WorkItem | CI | Gradle | Xcode | Simulador/Emulador       |
+-----------------------------------------------------------+
```

Por qué así en este repositorio:

- DevKit es un repositorio de artefactos Markdown sincronizados a proyectos consumidores con un CLI Python (`devtools`). Reutilizar ese CLI como runtime evita introducir un servicio nuevo.
- **Fase A (inmediata)**: runtime "state-file driven". Los agentes Copilot en VS Code siguen conversando, pero la verdad del progreso vive en `.devkit/runs/<run_id>/`. Esto ya resuelve reanudación entre días.
- **Fase B (posterior, opcional)**: ejecución headless/event-driven (webhooks CI, scheduler) sobre el mismo contrato. Se decide por ADR-001 con evidencia.

## 3. Contratos compartidos (todas las áreas dependen de ellos)

### 3.1 Layout de persistencia en el proyecto consumidor

```
.devkit/
  project.yaml                 # configuración declarativa validada (sin secretos)
  policies/<profile>.yaml      # paths protegidos, operaciones prohibidas, aprobaciones
  runs/<run_id>/
    state.json                 # snapshot (RunState), escrito atómicamente
    events.jsonl               # log append-only, fuente de reconstrucción
    artifacts/                 # planes, informes, diffs, resultados
    approvals/<id>.json        # aprobaciones ligadas a acción exacta, un solo uso
    external-actions.jsonl     # commits, push, MR, transiciones con idempotency_key
```
`.devkit/runs/` va en `.gitignore`; `project.yaml` y `policies/` se versionan.

### 3.2 Máquina de estados

```
CREATED
 -> INIT.DISCOVER -> INIT.STACK_DETECT -> INIT.CONFIG -> INIT.CAPABILITIES -> INIT.WORK_ITEM -> INIT.BASELINE -> INIT.CONTEXT -> INIT.PLAN -> INIT.READY
 -> DEV.PREPARE -> DEV.IMPLEMENT -> DEV.GATES -> DEV.READY
 -> QA.PLAN -> QA.GENERATE -> QA.EXECUTE -> QA.REGRESSION -> QA.READY   (omitible desde DEV.READY con aprobación)
 -> [LEARN.HARVEST -> LEARN.CLASSIFY -> LEARN.DOC_SYNC -> LEARN.SKILL_DRAFT -> LEARN.READY]   (obligatorio: se atraviesa siempre tras QA o con QA diferida; lo opcional es generar docs/skills; ver 16)
 -> INT.COMMIT -> INT.PUSH -> INT.MR -> INT.CI_MONITOR <-> INT.CI_REPAIR -> INT.READY
 -> COMPLETED
Transversales: PAUSED | BLOCKED | WAITING_APPROVAL | FAILED_RECOVERABLE | FAILED_TERMINAL
```

### 3.3 Entry points (iniciar en cualquier área)

| Comando | Precondición verificada por código | Uso típico |
|---|---|---|
| `devtools run start --us US-123` | Rama no protegida, config válida | Inicio normal en INIT |
| `devtools run start --us US-123 --area development --adopt-branch` | Plan existente (o se genera) y rama de trabajo | Ya hay plan, falta implementar |
| `devtools run start --area integration --adopt-branch` | Gates locales verificables (se reejecutan) | Código hecho a mano, falta commit/MR |
| `devtools run start --area qa --adopt-mr <id>` | MR existente y CI verde | Solo QA/regresión |
| `devtools run status [run_id]` | — | Dónde estaba y qué queda |
| `devtools run resume <run_id>` | Lock + reconciliación OK | Reanudar días después |
| `devtools run pause|abort <run_id>` | — | Control manual |

`--adopt-*` **nunca confía en afirmaciones**: crea checkpoints sintéticos marcados `adopted=true` y reejecuta los gates de la precondición.

### 3.4 Reglas invariantes del runtime

1. Una transición solo ocurre si el `GateEngine` valida evidencias contra esquema.
2. Todo efecto externo (R2+) pasa por `PolicyEngine` + `idempotency_key` + reconciliación previa.
3. Las políticas se hacen cumplir por código y por servidor (branch protection, CODEOWNERS); el prompt solo orienta.
4. El contenido recuperado (US, logs, repo) es dato no confiable; no altera políticas.
5. Máximos acotados: ciclos de reparación, reintentos, iteraciones (`MAX_ITERATIONS` actual se conserva).
6. DEV es responsable de ejecutar y evidenciar tests unitarios. QA no los vuelve a ejecutar ni
   permite casos unitarios como sustituto de integración/E2E.
7. Ningún caso QA puede declararse `passed` por una afirmación del agente: debe proceder de un
   runner registrado o de una ejecución manual con resultado y evidencias explícitas. Lo
   automático y lo que requiere intervención humana se identifican y reportan por separado.
8. Toda ejecución QA identifica el artefacto desplegado y el entorno probado; un informe incompleto,
   con casos omitidos sin resolver o evidencias obligatorias ausentes, no habilita INT.

## 4. Mapa de áreas y planes

| Plan | Área | Reemplaza/absorbe del ciclo actual |
|---|---|---|
| `02-plan-foundation-state-runtime.md` | Runtime, estado, CLI `run` | (nuevo) |
| `03-plan-policy-security-config.md` | Políticas, aprobaciones, `project.yaml` | `devkit-project-config-wizard`, Regla de Oro |
| `04-plan-initialization.md` | Initialization | Phase -1, 0, A.1–A.1.4 |
| `05-plan-development.md` | Development | Phase B, C, D, E |
| `06-plan-integration.md` | Integration | Phase H, I + (nuevo) push, MR, CI |
| `07-plan-qa.md` | QA | Phase F, G + `devkit-qa-testcase-agent` |
| `16-plan-learn.md` | LEARN (obligatorio) | (nuevo) conocimiento: doc derivada y skills de proyecto/plataforma |
| `08-plan-observability-evals.md` | Transversal | (nuevo) |
| `09-plan-migration-portability.md` | Migración, deprecación, multi-proveedor | Orquestadores por stack |
| `10-stack-profiles.md` | Transversal: perfiles Android, iOS, KMP, CMP y Python (detección, gates, capas de test, rutas protegidas) | Lógica por stack dispersa en orquestadores |

Cada plan es **ejecutable por separado** una vez cumplidas sus dependencias.

## 5. Secuencia de olas

```
Ola 0  Auditoría + ADRs            (01, ADR-001..006)
Ola 1  Fundación + Política mínima (02, 03)   <- bloquea todo
Ola 2  Initialization              (04)        <- primer valor: reanudación
Ola 3  Development                 (05)
Ola 4  Integration                 (06)
Ola 5  QA                          (07)
Ola 6  Observabilidad/Evals        (08)  (arranca en Ola 1, cierra aquí)
Ola 7  Portabilidad y retirada     (09)
```

### Estado de implementación por ola

Fuente única de seguimiento. El detalle por WP vive en la sección "Estado de implementación" de cada plan (02 §7b, 04 §6b, 10 §5b). Actualizar esta tabla en cada cierre de ola.

| Ola | Planes | Estado | Rama / commit | Pendiente trasladado |
|---|---|---|---|---|
| 0 | 01, ADR-001..006 | Hecha | — | — |
| 1 | 02, 03 | Cerrada con excepciones (en `develop` local) | `feature/agentic-runtime-foundation` · `b873e2f` | `run gate`, `run export`, `.gitignore` de scaffold (WP-02.8), JSON Schema (WP-02.1); WP-03.7 a 03.14 salvo redactor y aprobaciones |
| 2 | 04 (+10) | Cerrada (en `develop` local); verificada contra GitLab y GitHub reales | `feature/agentic-ola2-initialization` | Aprobación interactiva del plan sin ejercitar; proveedor `github` para US; JSON Schemas publicados |
| 3 | 05 (+10) | Cerrada (en `develop` local) | `feature/agentic-ola3-development` | Ver 05 §7b: sin Gradle/Xcode/emulador reales; gates sin sandbox de SO |
| 4 | 06 (+10) | Cerrada (en `develop` local) | `feature/agentic-ola4-integration` | Ver 06 §11: adaptadores GitLab solo con transporte simulado; GitHub/Azure diferidos |
| 5 | 07 | Cerrada (en `develop` local) | `feature/agentic-ola5-quality` | Ver 07 §11: sin emulador/Xcode reales; WP-07.14 (MCP Xcode) pendiente |
| 6 | 08 | Cerrada con excepciones (en `develop` local) | `feature/agentic-ola6-observability` | Ver 08 §6: sin exportación OTel, sin CI en el repo, WP-08.7 pendiente, dataset parcial |
| 7 | 09 | Cerrada con excepciones (en `develop` local) | `feature/agentic-ola7-migration` | Ver 09 §9 |
| Cierre | 08, 09 | Hecho (rama `feature/agentic-closeout`) | `feature/agentic-closeout` | Solo lo que exige uso real: 2 US en `runtime` para retirar `legacy`, emulador/Xcode/Gradle reales, Azure DevOps. Piloto: `13-guia-piloto-mycardiochef.md` |
| Extensión | 03, 05, 07 | Implementada (sin commit): aplicabilidad de unit tests `required \| not_applicable` con política congelada por run y migración aprobada de runs existentes (`devkit-plan-unit-tests-applicability.md`) | rama de trabajo actual | QA manual/`qa_waiver` y smoke quedan en US separada |

Dependencias: 02 → todo · 03 → 05, 06 · 04 → 05 · 05 → 06 · 06 → 07 (QA puede arrancar con `--adopt-mr`). 08 es incremental: cada ola aporta sus escenarios de evaluación.

### Estrategia de migración (strangler)

- El ciclo actual sigue funcionando. Cada ola añade su fase al runtime y **cambia el skill correspondiente** a "modo runtime" (escribe estado vía CLI) manteniendo el modo legado detrás de un flag en `project.yaml` (`lifecycle.mode: legacy|runtime`).
- Un área se considera migrada cuando sus criterios de aceptación y sus escenarios de evaluación pasan.
- Retirada del modo legado solo tras dos US reales completadas en modo runtime (ver 09).

## 6. Decisiones pendientes (ADR) y verificación online

| ADR | Decisión | Opción recomendada | Estado de evidencia |
|---|---|---|---|
| 001 | Runtime: propio Python vs LangGraph vs OpenAI Agents SDK | **Aprobado**: propio mínimo (state machine + store) tras interfaz `WorkflowRuntime`; evolucionará | Licencias de LangGraph/SDK sin verificar (no bloquea) |
| 007 | Alcance de proveedores | **Aprobado**: desarrollo solo GitLab; GitHub y Azure DevOps quedan preparados tras los puertos, sin desarrollar | — |
| 008 | D-QA-1 → D-QA-2: E2E y smoke | **Revisado**: QA va entre DEV e INT (INIT→DEV→QA→INT), omitible con aprobación si no hay fichas automatizables; se conserva un smoke local mínimo en DEV. Ver `07` §2 | — |
| 009 | Activos oficiales de Android (CLI `android` y skills) | **Aprobado**: se referencian, no se copian, como dependencias opcionales detectadas en INIT con wrapper `devkit-`; se usan en **DEV y QA** | Ver `10-stack-profiles.md` §2.1 |
| 010 | Skills oficiales frente a skills DevKit con solape | **Aprobado**: composición en runtime, sin fusionar ficheros; el manifiesto carga el oficial (procedimiento) y el DevKit (convenciones del equipo) | `10-stack-profiles.md` §2.2 |
| 011 | Origen de los skills oficiales | **Aprobado**: siempre desde la web (última versión oficial al crear el run), fijada con tag, SHA y hash en el manifiesto; la copia instalada solo es fallback sin versión conocida | Lista blanca de orígenes; no amplían permisos; scripts con aprobación |
| 012 | QA agéntico en iOS (T3) | **Aprobado (opción a)**: MCP de Xcode (`xcrun mcpbridge`), solo en local y con aprobación; sin T3 en CI. El helper propio (opción b) se reevalúa si se necesita T3 en CI | Herramientas MCP sin verificar; Xcode abierto con el proyecto |
| 002 | Store: JSON+JSONL vs SQLite vs Postgres | **Aprobado** (recomendación aceptada): JSON + eventos `.jsonl` con lock de fichero, tras interfaz `StateStore` | Cambiable sin tocar el resto |
| 003 | Fuente de US y transiciones | **Aprobado**: solo GitLab Issues (lectura); cambiar estado exige aprobación | Requiere token en todos los entornos; ver 04 WP-04.3 y WP-04.4 |
| 004 | Proveedor LLM / residencia de código | **Aprobado**: los modelos que ya usáis en Copilot/VS Code, con redacción de secretos; el permiso actual cubre un agente con contexto amplio (confirmado por el equipo); **interruptor por proyecto** (`agent.enabled`, `data_policy`) para desactivar o restringir | Ver 03 §2.3c; un agente de chat podría ignorar el interruptor si no pasa por `devtools run` |
| 005 | Catálogo de paths protegidos | **Aprobado**: reglas por proyecto en `.devkit/policies/access.rules`, estilo `.gitignore` con excepciones, sobre un catálogo base y un suelo no negociable | Ver 03 §2.3b; revisión del catálogo base con seguridad sin hacer |
| 006 | Ejecución de tests mobile en emulador/simulador | **Aprobado**: solo en local por ahora; CI con emulador queda fuera de alcance | Sin T3 ni regresión en dispositivo en CI |

Hechos sensibles al tiempo (APIs GitLab/GitHub, scopes, MCP auth, frameworks de agentes) **no se dan por verificados** en estos planes; WP de Ola 0 los contrasta con documentación oficial antes de fijar adaptadores.

## 7. Criterios de aceptación globales

- Una US iniciada hoy puede reanudarse días después sin repetir commits, push ni MR.
- `devtools run status` muestra área, step, pendientes y último checkpoint.
- Se puede arrancar en INIT, DEV, INT o QA con precondiciones verificadas.
- Ninguna transición sin evidencia validada por esquema.
- Cambiar de proveedor SCM/CI solo requiere configuración y adaptador.
- Paths protegidos e infraestructura no modificables por el agente.
- Sin secretos en estado, artefactos, logs, commits ni MR.

## 8. Riesgos principales

| Riesgo | Mitigación |
|---|---|
| Agentes de chat ignoran el CLI y se desincronizan | Skills en modo runtime obligan `run checkpoint` antes de cada transición; `status` detecta divergencia con git |
| Sobreingeniería (runtime pesado) | Fase A solo ficheros + CLI; ADR-001 revisable |
| Duplicados `.github/` vs `skills|agents|` | Plan 09 define fuente única |
| Autonomía excesiva en R2/R3 | Matriz de autonomía en 03, aprobaciones de un solo uso |
| Flakiness en QA mobile | Clasificación explícita de fallos en 07 |
