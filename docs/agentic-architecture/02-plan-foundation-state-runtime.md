# 02 — Plan de fundación: estado, persistencia y runtime

> Dependencias: Ola 0 · Bloquea: 03–07 · Esfuerzo relativo: alto (base de todo)

## 1. Objetivo

Construir el núcleo determinista en `cli-tools/devtools/runtime/` y el grupo de comandos `devtools run`, de modo que cualquier agente pueda iniciar, consultar, actualizar y reanudar un run.

## 2. Alcance

Incluye: esquemas, StateStore, StateMachine, GateEngine, ArtifactStore, locks, reconciliación, CLI.
Excluye: lógica específica de cada área (planes 04–07), adaptadores SCM/CI (06).

## 3. Diseño

### 3.1 Módulos

```
cli-tools/devtools/runtime/
  schemas/            run-state, step-result, evidence, approval, external-action (JSON Schema)
  state/              StateStore (interfaz), FileStateStore (json + jsonl, lock atómico)
  machine/            definición declarativa de estados/transiciones/gates por área
  gates/              GateEngine: valida Evidence contra el contrato del step
  artifacts/          ArtifactStore con manifiesto y hashes
  reconcile/          Reconciler: compara estado vs git/remote y detecta divergencia
  ports/              WorkItemPort, ScmPort, CiPort, WorkspacePort (solo interfaces aquí)
cli-tools/devtools/commands/run_cmd.py
```

### 3.2 RunState (resumen)

Campos mínimos: `schema_version`, `run_id`, `project_id`, `work_item_id`, `status`, `current_area`, `current_step`, `attempt`, `repository{provider, base_branch, working_branch, head_sha}`, `plan{version, approved, pending_items[]}`, `completed_steps[{id, checkpoint, adopted}]`, `artifacts_manifest`, `approvals[]`, `policy{profile, hash}`, `recovery{last_safe_checkpoint, resume_hint}`, `gates{id -> {status, inputs_hash, evidence_ref}}`, `stacks_ref` (detección de lenguaje/stack) y `capability_manifest_ref` (agentes, skills y herramientas cargados por área).

### 3.3 StepResult / Evidence

Contrato único entre LLM y runtime. Evidencia de gate: `gate_id`, `command|tool`, `tool_version`, `inputs_hash`, `exit_code|status`, `started_at`, `finished_at`, `artifact_uri`, `summary`. Texto libre nunca vale como prueba.

### 3.4 Comandos

| Comando | Función |
|---|---|
| `run start` | Crea run, adquiere lock, valida precondición del área elegida |
| `run status` | Resume área/step/pendientes/último checkpoint/bloqueos |
| `run next` | Devuelve el siguiente step permitido y su contrato (entradas, evidencias exigidas) |
| `run checkpoint` | Recibe StepResult, valida, persiste, avanza estado |
| `run gate` | Registra/consulta evidencia de gate |
| `run pause | resume | abort` | Control; `resume` reconcilia antes de continuar |
| `run adopt` | Crea checkpoints sintéticos desde rama/MR existente |
| `run list` | Runs del proyecto con estado |
| `run export` | Informe legible (md) para handoff humano |

Salida estructurada con `--json` para agentes; texto legible por defecto.

### 3.5 Reanudación

1. Lock por `run_id` (fichero + PID/timestamp con expiración).
2. Validar `schema_version` (migraciones explícitas).
3. Reconciler: `head_sha`, rama, existencia de commits/MR/push registrados en `external-actions.jsonl`.
4. Invalidar solo gates cuyo `inputs_hash` cambió.
5. Continuar desde `last_safe_checkpoint`; registrar nueva sesión en `events.jsonl`.

## 4. Work packages

| WP | Entregable | Aceptación |
|---|---|---|
| WP-02.1 | JSON Schemas + validación en `devtools validate` | Esquemas versionados; ejemplos válidos e inválidos testeados |
| WP-02.2 | `FileStateStore` con escritura atómica y lock | Test de concurrencia: dos procesos no corrompen estado |
| WP-02.3 | Máquina de estados declarativa | Transiciones no declaradas rechazadas; test por transición |
| WP-02.4 | GateEngine | Rechaza transición sin evidencia, con hash obsoleto o aprobación pendiente |
| WP-02.5 | Comandos `run start/status/next/checkpoint/gate` | Contract tests con `--json` |
| WP-02.6 | `pause/resume/abort` + Reconciler | Test de reanudación tras corte en cada step |
| WP-02.7 | `run adopt` | Adopción desde rama con commits y desde MR simulada; gates reejecutados |
| WP-02.8 | `run export` + `.gitignore` de `.devkit/runs/` en `scaffold` | Informe generado; `scaffold` añade la regla |
| WP-02.9 | Tests unitarios ≥ umbral del proyecto | Cobertura según `.github/devkit-project.config.md` |

## 5. Criterios de aceptación del área

- `run status` es fiable tras matar el proceso en cualquier punto.
- Estado corrupto o con esquema desconocido falla con error claro, nunca avanza.
- Todo checkpoint tiene evidencia validable y evento asociado.

## 6. Entrada independiente

Esta área se puede arrancar sola: `devtools run start --us US-000 --dry-run` con una máquina de estados vacía de lógica (steps stub).

## 7. Migración desde lo actual

- Los informes `docs/quality/...` se enlazan como `artifact_uri`, no se mueven.
- Se añade un adaptador que extrae de los informes existentes el conteo HIGH/MEDIUM/LOW para producir Evidence mientras los skills de calidad no emitan JSON (5).

## 7b. Estado de implementación (rama `feature/agentic-runtime-foundation`)

| WP | Estado | Notas |
|---|---|---|
| WP-02.1 | Parcial | Validación en Python (`models.py`); sin ficheros JSON Schema publicados |
| WP-02.2 | Hecho | `FileStateStore`: escritura atómica, lock `flock` y control de versión; probado con procesos concurrentes |
| WP-02.3 | Hecho | `machine.py`; todos los estados alcanzables y bucle de reparación de CI acotado |
| WP-02.4 | Hecho | `gates.py`: evidencia exigida, aprobaciones y transiciones legales |
| WP-02.5 | Hecho | `run start/status/next/checkpoint/list`; falta `run gate` y `run export` |
| WP-02.6 | Hecho | `run pause/resume/abort` y `run reconcile`; la reconciliación solo cubre git y acciones registradas |
| WP-02.7 | Hecho | Se usa `run start --area <área> --adopt --reason`; los steps previos quedan marcados como no verificados y el primer step exige evidencia extra |
| WP-02.8 | Pendiente | `run export` y que `scaffold` genere `.gitignore` con `.devkit/runs/` |
| WP-02.9 | Hecho | 210 tests en la suite completa |

**Cierre de Ola 1**: cerrada con excepciones aceptadas y trasladadas a olas posteriores: `run gate`, `run export` y el `.gitignore` generado por `scaffold` (WP-02.8); ficheros JSON Schema publicados (WP-02.1); registro y detector de stacks (`devtools stack detect`, plan 10), que pasa a la Ola 2. Redactor de secretos y `devtools secrets scan` (WP-03.6) hechos en `8bc2aa0`.

Acciones externas: `run action record|check` con clave de idempotencia evita repetir commit, push o MR al reanudar. El push y la MR no se pueden verificar contra GitLab hasta tener el adaptador (06); se informan como `external_unverifiable`.

## 8. Riesgos

- Agentes que no llaman al CLI: mitigado en 04–07 con instrucciones de skill y `run status` mostrando divergencia con git.
- Evolución de esquemas: `schema_version` + migraciones desde el día uno.
