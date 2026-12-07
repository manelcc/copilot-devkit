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
- `run_id`: run activo (`devtools run start`; en un workspace coordinador monorrepo se abre en el hijo objetivo, y en multirrepo permanece en el coordinador).
- La US la elige el usuario entre las candidatas del backlog (`backlog candidates`), o la indica con `--us`.

**Contexto opcional:**
- `--resolve módulo=perfil` para stacks ambiguos; `--env` para el entorno GitLab.
- `--target-profile perfil` cuando la US o la petición confirmada consiste en crear un bootstrap greenfield de ese stack.

## Steps

**Run multirrepositorio (opt-in):** si la persona confirma que la historia afecta a varios repositorios,
permanece en el workspace coordinador y usa `run start --multi-repo --repo <id> ...`. Antes de
`INIT.DISCOVER`, solicita con `run repository request-branch` y obtiene aprobación humana individual
para cada rama; créala con `run repository create-branch` y verifica `repository list`. No uses
`run branch` ni sustituyas un checkout ausente por otro. Ejecuta `multirepo gate <run> <gate> --repo <id>`
en cada repo y aporta `multirepo aggregate <run> <gate>` al checkpoint de `project_inventory`,
`stack_detection`, `capability_manifest`, `baseline_report` y `project_context`. Resuelve un stack
ambiguo con `--resolve <módulo>=<perfil>` en su gate `stack_detection`; el contexto reutiliza esa
decisión. La configuración, el work item y `documentation_context` siguen siendo del coordinador.
Los comandos monorrepo de esos gates y los pasos de selección y rama monorrepo de abajo no aplican.
En el plan, añade `repo_id` a cada cambio y enumera todas sus rutas literales en los pasos; la
cobertura de ficheros y todos los repositorios son obligatorios.
Runs anteriores no se migran automáticamente. Procedimiento y límites: `docs/agentic-architecture/13-guia-piloto-mycardiochef.md`, sección 7.

0. **SELECCIÓN DE US (interactiva aunque el agente sea autónomo):**
   a. *Config guiada:* si falta `.devkit/project.yaml`, no pedir al usuario que ejecute comandos. Detectar repositorios Git hijos, mostrar la propuesta (`lifecycle.mode: runtime`, `repository.role: coordinator`, `repository.repos` y `backlog`) y pedir aprobación para escribirla. Después guiar, una pregunta por turno, la creación de `.devkit/environments/default.yaml`: pedir URL/proyecto GitLab, el fichero que contiene el token (`token_env_file`, por ejemplo `.env.dev`) y el nombre de la variable (`token_ref`). Nunca pedir el token. Escribir y validar ambos ficheros solo tras aprobación; cargar esa variable automáticamente en cada llamada.
   b. *Documentación:* leer `documentation` en `.devkit/project.yaml`. Si falta, preguntar por la fuente oficial (repositorio/wiki), ubicación e índice antes de cerrar INIT; no inventar ni escoger entre fuentes ambiguas. Leer el índice y referencias relevantes. Si `required: true` y no se puede acceder, bloquear INIT. Adjuntar evidencia `documentation_context` al checkpoint CONTEXT, con índice/referencias consultados y resumen; no copiar contenido sensible a logs.
   c. *Candidatas:* si el usuario no ha indicado la US, ejecuta `devtools backlog candidates --json`. El orden no acredita elegibilidad y el selector no comprueba dependencias.
      - Antes de presentar recomendaciones, comprueba para cada candidata sus dependencias abiertas, decisiones y gates aplicables con evidencia fiable. Un prerrequisito obligatorio sin terminar impide recomendarla como ejecutable; TESTING no es DONE. No infieras bloqueos de `relates_to` por sí solo ni de texto ambiguo. Si falta evidencia, marca la elegibilidad como no verificada.
      - Si la ventana inicial no ofrece suficientes elegibles verificadas para el número configurado (por defecto cuatro), consulta `devtools backlog candidates --limit 10 --json` y comprueba las adicionales. Si la ventana de hasta 10 no basta, declara que no puedes encontrar más dentro de ella sin afirmar que no existan otras candidatas. Si la consulta falla, comunica el error y no inventes una lista.
      - Presenta como máximo el número configurado de elegibles verificadas en la lista recomendada, conservando el orden devuelto por el selector, con id, título, repo, prioridad y enlace. Explica aparte las bloqueadas y las no verificadas, con el motivo o la evidencia que falta, sin numerarlas como candidatas ejecutables. El usuario elige; el agente nunca elige solo.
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
8. **PLAN:** redactar el plan JSON v3 **incluyendo el plan de pruebas** (`test_cards`: una ficha por caso de QA, trazable a AC) y el tutorial en `tutorial_overview` e `implementation_steps`; leer el contrato, la rúbrica y el ejemplo de [`references/manual-guide.md`](references/manual-guide.md). Ejecutar `devtools plan validate --evidence` y `devtools plan render --plan <plan.json> --work-item <work-item.json> --output <ruta-del-plan.md> --json`. Antes de pedir la aprobación, verificar los tres documentos y presentarlos en el chat con los enlaces descritos en el cierre de `INIT.READY`. Después ejecutar `devtools plan request-approval <run_id> --plan <plan.json> --work-item <work-item.json>`; espera el sí explícito y registra con `devtools run grant <run> <ap-id> --user-message "<su mensaje literal>"`. Si el proyecto declara `agent.approval_channel: terminal`, debe ejecutar ella `devtools run approve`.
   - La guía es un **tutorial para una persona junior/middle**, no un informe: explica el recorrido general y lo que aprenderá; divide cada paso en acciones pequeñas y ordenadas. Para cada acción indica dónde buscar, si crear/insertar/sustituir/retirar, qué escribir y por qué; coloca el código completo y la explicación de sus partes relevantes junto a esa acción. Enseña el concepto o patrón aplicado y el motivo de elegirlo, o explica por qué no se necesita uno.
   - **IDE para iOS:** para cada módulo iOS afectado, usa Xcode por defecto, sin preguntar si no hay otra preferencia explícita, y registra el módulo, perfil e IDE en `tutorial_overview.environments`. Si el usuario pide otro IDE, registra y usa ese entorno en los pasos de ese módulo. En Xcode crea los archivos desde su interfaz, selecciona y comprueba el target apropiado; menciona que Xcode mantiene las referencias, pero no incluyas como pasos la edición manual de `project.pbxproj`, UUID o registros PBX que genera el IDE. Los detalles verificados para otros IDE pueden ir en `tutorial_appendices`, al final y como alternativa, no como pasos adicionales. Conserva los flujos propios de los demás stacks y las configuraciones que sí requieran intervención.
   - Cada paso referencia cambio, archivo, clase/símbolo, dependencias y tests; incluye una comprobación realizable, resultado esperado y orientación concreta si falla. Describe también cómo crear los tests necesarios, no solo sus IDs. No obligues a ejecutar tests cuyos requisitos aún no estén implementados ni inventes comandos.
   - Verifica en el repositorio las ubicaciones, anclas, firmas y APIs existentes; las clases nuevas son propuestas explícitas. No uses pseudocódigo, funciones ficticias para cambios de configuración, `...` ni comentarios que omitan lógica. Si falta información para producir instrucciones y código aplicables, bloquea y pide contexto. El validador comprueba estructura y referencias, no garantiza por sí solo la calidad pedagógica ni la corrección del código: revisa la rúbrica antes de presentar la guía.
   - **Ficha de prueba** (`test_cards[]`): `id`, `title`, `ac_refs`, `layer` (integration|e2e; **sin `unit`**: los tests unitarios son el gate de calidad de DEV, no fichas), `automation` (`full` sin intervención, `assisted` con acción de usuario, `manual`), `device` (none|any|emulator|physical; `any` = emulador o físico, se elige al ejecutar; usa `physical` solo si es imprescindible), `preconditions[]`, `steps[]` (cada paso con `description` legible; escribe el flujo completo, p. ej. login → tap en X → ver Y → tap en Z, sin dejar nada por inferir; `action`: launch/tap/swipe/text/keyevent/layout/wait/capture; `assert`: layout_contains/layout_absent/logcat_contains/logcat_absent con `expect`; `user_action`: `instruction`, `timeout_s`, `signal{source: logcat|layout, pattern}`), `evidence[]` (logcat, screenshot, layout, trace), `requires[]` (informativo, p. ej. `nfc`) y `regression_candidate`. Las fichas son el contrato de QA y la base de la regresión futura.
   - `devtools plan render` genera el plan en la ruta elegida, **`PLAN DE IMPLEMENTACIÓN MANUAL.md`** y **`test-plan.md`**. El JSON devuelve `plan_hash`, `documents.manual_guide`, `documents.implementation_plan`, `documents.test_plan`, `chat_markdown` y `warnings`, con rutas absolutas reales. El plan de pruebas incluye tests, smoke y, si existen, fichas con precondiciones y flujo numerado. Si un plan compatible carece de fichas, el documento lo advierte y solo enumera los tests/smoke declarados; no inventes fichas ni afirmes que se ejecutaron. Comunica el aviso. El hash de aprobación cubre también todo el tutorial.
   - Antes de presentar los enlaces, ejecuta el mismo `plan render` con `--check --json`: comprueba los tres archivos sin modificarlos y devuelve error si falta alguno o no coincide con el plan, work item y catálogo actuales. Verifica que `plan_hash` coincide con la revisión que se solicita aprobar y publica el `chat_markdown` devuelto como Markdown en el chat, no como bloque de código. Registra en `StepResult.artifacts` del checkpoint aprobado de `INIT.PLAN`, **en este orden**, las rutas absolutas reales del plan JSON, work item JSON, `manual_guide`, `implementation_plan` y `test_plan`; puedes añadir otros artefactos después.
   - Un plan v2 previo puede seguir usándose si ya estaba aprobado; para obtener una guía educativa hay que preparar y aprobar un plan v3, sin sobrescribir el plan ni la aprobación anteriores. Genera cada revisión en un directorio diferente: la guía y el test plan usan nombres fijos y se sobrescriben dentro del mismo directorio.
   - **Catálogo del proyecto antes de escribir fichas:** ejecuta `devtools qa catalog list`. Si ya existe un flujo (login, crear reserva…) NO lo repitas: usa un paso `{"kind":"use","flow":"<id>","params":{...}}`. Las credenciales de prueba van como `env:NOMBRE` (se resuelven al ejecutar, nunca en el plan). Si falta un tramo que se repetirá en otras features, propón registrarlo con `devtools qa catalog add-flow`. Cada `tap/swipe/text/keyevent` lleva `args` y `description` (qué se pulsa); sin eso el plan no valida.
   - La revisión aprobada incluye el snapshot de los pasos efectivos expandidos de cada `use`. Ejecuta `plan validate`, `render`, `approval-params` y `request-approval` con el mismo `--project-dir` y catálogo; sus hashes deben coincidir. Si cambia un flujo o una aprobación antigua no congeló su expansión, prepara una nueva revisión y aprobación en INIT antes de repetir QA. No edites la clave interna del snapshot.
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
- **Al llegar a `INIT.READY`**, el orquestador publica en el chat, inmediatamente antes de preguntar
  por DEV, una sección `### 📋 Documentos de INIT` con estos **tres enlaces Markdown clicables**,
  cada uno apuntando a su ruta absoluta real y verificada (usar `<...>` si contiene espacios):
  1. Guía de implementación manual.
  2. Plan de implementación.
  3. Plan de pruebas.
  Publica sin alterar el `chat_markdown` devuelto por la verificación y comunica los avisos aparte.
  Deben aparecer los tres en ese turno, aunque ya se mostraran antes de aprobar el plan; un resumen,
  nombres de archivo sin enlace o rutas solo en la salida de herramientas no los sustituyen.
- Al reanudar, recupera los artefactos del checkpoint `INIT.PLAN` aprobado mediante
  `devtools run status <run_id> --json`: filtra `artifacts` por `state: INIT.PLAN` y
  `checkpoint: last_safe_checkpoint`; sus primeras cinco rutas siguen el orden indicado arriba.
  Compara el `plan_hash` de `plan render --check --json` con el `params_hash` de la aprobación
  `plan_approval` consumida en `INIT.PLAN`, consultable con `devtools run approvals <run_id> --json`.
  Si la aprobación es ambigua, no la supongas. Comprueba los avisos y los gates obsoletos.
  En runs anteriores sin estas rutas, localiza las entradas y documentos verificables; no deduzcas rutas.
  Si falta un documento, no coincide, faltan entradas o no se puede verificar la aprobación, informa
  del bloqueo y **no solicites el paso a DEV**. No sobrescribas modificaciones: restaura o genera
  una revisión en otro directorio tras comprobar el plan; si cambió el plan o el contenido que
  debe aprobarse, requiere nueva revisión y aprobación, mediante un run sucesor si `INIT.PLAN` ya se cerró.
- Tras publicar los enlaces, pregunta por la autorización de DEV y la elección `manual`/`auto`
  en el mismo wizard (o tabla si no está disponible). Detente hasta una respuesta explícita.
  Solo ante una autorización con modo elegido ejecuta `devtools dev mode set <run_id> manual|auto`,
  solicita `area_transition`, registra esa respuesta con `run grant` si el canal es `chat` y completa
  el checkpoint. Si `agent.approval_channel: terminal`, la persona concede la solicitud con `run approve`.
  Autopilot no sustituye la aprobación ni la elección de modo.

## Validation

- [ ] Cada gate tiene evidencia `passed` aceptada por el checkpoint.
- [ ] El hash aprobado coincide con `devtools plan approval-params`.
- [ ] Antes de cada solicitud de aprobación del plan o de paso INIT→DEV se presentan los tres enlaces
      verificados; si falta un documento, no se solicita la transición.
- [ ] Ningún secreto aparece en artefactos, eventos ni salida.

## Examples

### Ejemplo: iniciar una US en un proyecto Kotlin

**Prompt del usuario:**
> "inicializa el run de la US-12"

**Acción del agente:**
1. Ejecuta inventario, stack, config y capacidades con `--evidence` y registra cada checkpoint.
2. Resuelve la US, el baseline y el contexto; redacta y valida el plan.
3. Genera y verifica los tres documentos; publica `chat_markdown` y los avisos antes de solicitar
   la aprobación del plan y entregar su hash.
4. Con el plan aprobado, registra las rutas en el checkpoint de `INIT.PLAN`.
5. En `INIT.READY`, verifica de nuevo los documentos, vuelve a publicar `chat_markdown` y pregunta
   por la autorización de DEV y el modo `manual`/`auto`.
