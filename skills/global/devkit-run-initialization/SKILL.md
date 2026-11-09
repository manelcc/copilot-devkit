---
name: "devkit-run-initialization"
description: "Recorre los steps de INIT de un run agéntico con los comandos devtools, generando la evidencia de cada gate y el plan trazable pendiente de aprobación humana."
triggers:
  - "inicializa el run"
  - "prepara el plan de la US en modo runtime"
non_triggers:
  - "implementa la US"
  - "proyecto en modo legacy"
---

# Devkit Run Initialization

## Purpose

Ejecuta el área INIT del runtime: inventario, stack, configuración, capacidades, US, baseline,
contexto y plan. Cada step genera evidencia con `--evidence` que el motor de gates valida en
`devtools run checkpoint`. No modifica código ni aprueba el plan.

## When to use

- Hay un run activo en `INIT` y hay que avanzar hasta `READY`.
- Se reanuda un run interrumpido en INIT.

**Trigger phrases:**
- "inicializa el run"
- "prepara el plan de la US en modo runtime"

## When NOT to use

- Para implementar o validar calidad → `devkit-development-lifecycle`.
- En proyectos con `lifecycle.mode: legacy`.

## Inputs

**Contexto requerido:**
- `run_id`: run activo (`devtools run start`; en un workspace coordinador se abre después en el repositorio hijo objetivo).
- La US la elige el usuario entre las candidatas del backlog (`backlog candidates`), o la indica con `--us`.

**Contexto opcional:**
- `--resolve módulo=perfil` para stacks ambiguos; `--env` para el entorno GitLab.
- `--target-profile perfil` cuando la US o la petición confirmada consiste en crear un bootstrap greenfield de ese stack.

## Steps

0. **SELECCIÓN DE US (interactiva aunque el agente sea autónomo):**
   a. *Config guiada:* si falta `.devkit/project.yaml`, no pedir al usuario que ejecute comandos. Detectar repositorios Git hijos, mostrar la propuesta (`lifecycle.mode: runtime`, `repository.role: coordinator`, `repository.repos` y `backlog`) y pedir aprobación para escribirla. Después guiar, una pregunta por turno, la creación de `.devkit/environments/default.yaml`: pedir URL/proyecto GitLab, el fichero que contiene el token (`token_env_file`, por ejemplo `.env.dev`) y el nombre de la variable (`token_ref`). Nunca pedir el token. Escribir y validar ambos ficheros solo tras aprobación; cargar esa variable automáticamente en cada llamada.
   b. *Documentación:* leer `documentation` en `.devkit/project.yaml`. Si falta, preguntar por la fuente oficial (repositorio/wiki), ubicación e índice antes de cerrar INIT; no inventar ni escoger entre fuentes ambiguas. Leer el índice y referencias relevantes. Si `required: true` y no se puede acceder, bloquear INIT. Adjuntar evidencia `documentation_context` al checkpoint CONTEXT, con índice/referencias consultados y resumen; no copiar contenido sensible a logs.
   c. *Candidatas:* si el usuario no ha indicado la US, `devtools backlog candidates --json` y **mostrar 4 candidatas** (las IN-PROGRESS primero, luego BACKLOG por prioridad) con id, título, repo, prioridad y enlace. El usuario elige; el agente nunca elige solo.
   d. *Resolver repo:* usar el campo `target_path` de la candidata y exigir que exista y sea un Git repo. Si falta el mapeo, bloquear y pedir añadir `repository.repos.<repo>`; no asumir ni cambiar de repositorio silenciosamente.
   e. *Abrir run:* cambiar el contexto de trabajo al `target_path` resuelto y ejecutar allí `devtools run start --us <id> --pre-branch`. `<id>` es el IID del proveedor y solo identifica el run; nunca usarlo por sí solo como identificador textual de la historia.
1. **DISCOVER:** en el `target_path` resuelto, ejecuta `devtools project inventory --target-profile web-angular --evidence` si la petición confirmada solicita crear Angular desde cero y todavía no hay módulos detectados; en los demás casos, `devtools project inventory --evidence` → gate `project_inventory`. No pidas a mantenimiento que configure el perfil ni persistas el objetivo en `.devkit/project.yaml`. Si el framework no está especificado por la petición, pregunta al usuario qué stack quiere.
2. **STACK_DETECT:** para ese mismo caso greenfield, ejecuta `devtools stack detect --target-profile web-angular --evidence`; en los demás casos, `devtools stack detect --evidence` (usa el stack guardado en `project.yaml`; `--save` guarda decisiones nuevas); si hay ambigüedad (exit 1), pedir al usuario `--resolve`. El resultado greenfield declara el objetivo, no finge detección del código. Angular existente se detecta como `web-angular` mediante `angular.json` o `@angular/core` en `package.json`; TypeScript por sí solo no implica Angular. Conserva el perfil objetivo del run para `CAPABILITIES` (`--profile web-angular`), `CONTEXT` (`--target-profile web-angular`) y los gates DEV (`--profile web-angular`), de modo que la ausencia inicial de archivos no detenga el bootstrap.
3. **CONFIG:** `devtools config validate --evidence` → `config_valid`.
   La política `testing.unit_tests` (`required` por defecto o `not_applicable` con motivo) se valida aquí y se congela al iniciar el run; no la cambies desde el agente. Si el proyecto no tiene tests unitarios, pide que el equipo la declare en `.devkit/project.yaml` antes de iniciar el run.
4. **CAPABILITIES:** ejecuta `devtools capabilities resolve --profile web-angular --evidence` para el greenfield declarado; de otro modo, `devtools capabilities resolve --evidence` → `capability_manifest`.
5. **WORK_ITEM (GitLab, o manual para otros trackers):** `devtools workitem resolve --evidence` y, con el run en `INIT.WORK_ITEM`, `devtools backlog start <iid> --run-id <run_id> --evidence`. Adjunta las dos evidencias (`work_item_resolved` y `backlog_in_progress`) al mismo checkpoint. El comando verifica en GitLab que `BACKLOG` se retiró y `IN-PROGRESS` está presente.
   - **US fuera de GitLab (Taiga, Jira, otro tracker):** pide a la persona un fichero Markdown con front matter (`id`, `title`, `source`, `validated_by`, opcional `url`) y los «Criterios de aceptación» en el cuerpo, y ejecuta `devtools workitem resolve --manual-file <fichero> --evidence`. Es la vía legítima para `work_item_resolved`; la evidencia lleva origen y validador. `validated_by` lo aporta la persona; nunca lo inventes. Como no hay GitLab, `backlog_in_progress` se cubre con `backlog confirm` tras el sí explícito del usuario de que la US está en curso en su tracker.
   - Si falla la conexión o GitLab no está accesible, no afirmes que el cambio está verificado: explica el bloqueo y pregunta al usuario si puede comprobar/mover la Issue en GitLab y confirmar en el chat que está en `IN-PROGRESS` (y fuera de `BACKLOG`).
   - Solo tras un "sí" explícito ejecuta `devtools backlog confirm <iid> --run-id <run_id> --confirm-in-progress --evidence`. Adjunta esa evidencia `backlog_in_progress`; el run la registra como `user_confirmed`, distinta de la verificación automática. Sin confirmación explícita, deja INIT bloqueado. Esta alternativa no resuelve la US ni reemplaza `work_item_resolved`.
   - Si falta configuración/token, el proveedor no está soportado o el IID no coincide con el run, pregunta cómo proceder y no avances hasta resolverlo. GitHub todavía no está soportado; no uses backlog local como sustituto.
6. **BASELINE:** `devtools baseline run --evidence`; separa fallos preexistentes de regresiones.
7. **CONTEXT:** ejecuta `devtools context build --target-profile web-angular --evidence` para el greenfield declarado; en los demás casos, `devtools context build --evidence`. Respeta reglas de acceso y redacta secretos. Además, lee el índice y las referencias documentales configuradas, y adjunta evidencia independiente `documentation_context`. Ambos gates (`project_context` y `documentation_context`) son obligatorios.
7b. **BRANCH (tras CONTEXT, antes de redactar el plan):** toma el identificador textual de la US (por ejemplo `US-05`) del título/contenido de la historia resuelta, no del IID del tracker (por ejemplo `22`). Si no está explícito o hay ambigüedad, pregunta al usuario y no crees la rama hasta confirmarlo. Propón `feature/<US-textual>-<slug-del-título>` y, con aprobación explícita, ejecuta `devtools run branch <run_id> --us-key <US-textual> --slug <título> [--base <rama>]`. El CLI rechaza IID numéricos como `--us-key`. Crea la rama desde la base local (sin push, árbol limpio), la asocia al run y la deshace si falla. `INIT.PLAN` no se cierra en una rama protegida.
8. **PLAN:** redactar el plan JSON v2 **incluyendo el plan de pruebas** (`test_cards`: una ficha por caso, trazable a AC) y ejecutar `devtools plan validate --evidence`; luego
   `devtools plan request-approval <run_id>`. La aprobación la da la persona en el chat: preséntale el plan, espera su sí y registra con `devtools run grant <run> <ap-id> --user-message "<su mensaje literal>"`. Si el proyecto declara `agent.approval_channel: terminal`, debe ejecutar ella `devtools run approve`.
   - **Ficha de prueba** (`test_cards[]`): `id`, `title`, `ac_refs`, `layer` (integration|ui_component|screenshot|e2e; **sin `unit`**: los tests unitarios son el gate de calidad de DEV, no fichas), `automation` (`full` sin intervención, `assisted` con acción de usuario, `manual`), `device` (none|any|emulator|physical; `any` = emulador o físico, se elige al ejecutar; usa `physical` solo si es imprescindible), `preconditions[]`, `steps[]` (cada paso con `description` legible; escribe el flujo completo, p. ej. login → tap en X → ver Y → tap en Z, sin dejar nada por inferir; `action`: launch/tap/swipe/text/keyevent/layout/wait/capture; `assert`: layout_contains/layout_absent/logcat_contains/logcat_absent con `expect`; `user_action`: `instruction`, `timeout_s`, `signal{source: logcat|layout, pattern}`), `evidence[]` (logcat, screenshot, layout, trace), `requires[]` (informativo, p. ej. `nfc`) y `regression_candidate`. Las fichas son el contrato de QA y la base de la regresión futura.
   - `devtools plan render` genera `implementation-plan.md` (con un resumen del plan de pruebas en §7) y, junto a él, **`test-plan.md`**: el Plan de Pruebas con cada ficha, sus precondiciones y su flujo numerado. Es el documento que se adjunta al informe de QA.
   - **Catálogo del proyecto antes de escribir fichas:** ejecuta `devtools qa catalog list`. Si ya existe un flujo (login, crear reserva…) NO lo repitas: usa un paso `{"kind":"use","flow":"<id>","params":{...}}`. Las credenciales de prueba van como `env:NOMBRE` (se resuelven al ejecutar, nunca en el plan). Si falta un tramo que se repetirá en otras features, propón registrarlo con `devtools qa catalog add-flow`. Cada `tap/swipe/text/keyevent` lleva `args` y `description` (qué se pulsa); sin eso el plan no valida.
   - Si el plan tiene alguna ficha `full`, QA será obligatoria; `devtools plan request-approval` lo registra en el run. Las fichas `assisted` (acercar una tarjeta NFC, etc.) llevan en el propio paso la instrucción para la persona y la señal que confirma que la hizo.
9. **Skills remotas (opcional):** `devtools skills resolve <run_id> --origin <origen>`; exit 2 = scripts nuevos a revisar.

Tras cada step: `devtools run checkpoint <run_id> --result result.json` y devuelve al orquestador el
`StepResult` y las evidencias. No redactes un resumen conversacional propio: el orquestador es el
único reportero del chat y emitirá un único mensaje delta con el resultado nuevo, decisiones,
bloqueos y siguiente step, sin repetir contexto ya comunicado. Marca en el resultado las operaciones
largas que requieran aviso previo al usuario.

## Expected outputs

- Evidencias por gate y artefactos en `.devkit/runs/<run_id>/artifacts/`.
- Plan validado (con plan de pruebas y fichas) con su hash y solicitud de aprobación registrada.
- Éxito: el run llega a `INIT.READY` tras la aprobación; fallo: step `BLOCKED` con causa.
- Al llegar a `INIT.READY`, resume la US y el plan y espera aprobación explícita antes de iniciar DEV.
  Autopilot no sustituye esa aprobación.

## Validation

- [ ] Cada gate tiene evidencia `passed` aceptada por el checkpoint.
- [ ] El hash aprobado coincide con `devtools plan approval-params`.
- [ ] Ningún secreto aparece en artefactos, eventos ni salida.

## Examples

### Ejemplo: iniciar una US en un proyecto Kotlin

**Prompt del usuario:**
> "inicializa el run de la US-12"

**Acción del agente:**
1. Ejecuta inventario, stack, config y capacidades con `--evidence` y registra cada checkpoint.
2. Resuelve la US, el baseline y el contexto; redacta y valida el plan.
3. Solicita la aprobación y entrega el hash para que la persona apruebe.
