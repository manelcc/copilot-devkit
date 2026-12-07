---
name: "devkit-run-development"
description: "Recorre los steps de DEV de un run agéntico: worktree aislado, unidades de cambio, gates de calidad con evidencia, hallazgos con decisiones D.5 y bucle de corrección acotado."
triggers:
  - "implementa el run"
  - "ejecuta el área de desarrollo del run"
  - "continúa con IA el desarrollo manual"
non_triggers:
  - "inicializa el run"
  - "proyecto en modo legacy"
---

# Devkit Run Development

## Purpose

Ejecuta el área DEV del runtime sobre un plan ya aprobado. Cada gate produce evidencia con `--evidence`
que `devtools run checkpoint` valida. No hace push, MR ni merge.

## When to use

- El run está en `DEV` y el plan está aprobado.
- Se reanuda un run interrumpido en DEV (`devtools unit list` indica la unidad siguiente).
- La persona pide por chat continuar con IA una implementación que estaba en modo manual.
- QA devolvió el run con `devtools run rework` (`DEV.IMPLEMENT` con los defectos en `pending_items`): corrige, repite todos los gates de `DEV.GATES` (están obsoletos) y vuelve a `DEV.READY`.

**Trigger phrases:**
- "implementa el run"
- "ejecuta el área de desarrollo del run"

## When NOT to use

- Para planificar o resolver la US → `devkit-run-initialization`.
- En proyectos con `lifecycle.mode: legacy`.

## Inputs

**Contexto requerido:**
- `run_id` y plan JSON aprobado (v3; v2 también es válido si ya estaba aprobado).
- Comandos de gates en `.devkit/project.yaml` (`gates.<gate>`) si el perfil no tiene valores por defecto (iOS, Spring).

**Contexto opcional:**
- `mobile.device_smoke.steps` para el smoke en dispositivo.

## Steps

**Run multirrepositorio:** conserva el coordinador como `--project-dir`, inicializa primero las
unidades en `DEV.PREPARE` y después valida `plan-current`. El worktree y la base de cada unidad se
obtienen de `run repository list`; no ofrezcas ubicación local ni uses `workspace create`. Tras marcar
las unidades con `unit set`, ejecuta cada gate con `multirepo gate <run> <gate> --repo <id>` en todos
los repositorios y adjunta la evidencia de `multirepo aggregate <run> <gate>` a cada checkpoint.
Usa `--findings` y `multirepo decision` por repositorio para las auditorías. Si se necesitan escrituras
protegidas o excepciones HIGH/MEDIUM, detén el run y escala: no están soportadas en esta vía. Mantén
los worktrees al reanudar y reejecuta los gates obsoletos. Guía: `docs/agentic-architecture/13-guia-piloto-mycardiochef.md`, sección 7.

1. **PREPARE:** `devtools gate plan-current <run> --plan plan.json --work-item wi.json --evidence`; confirma `execution_mode` en `devtools run status`. El modo manual/auto se elige en INIT y no se vuelve a preguntar al reanudar; si la persona solicita cambiarlo durante DEV, sigue el paso IMPLEMENT. En un run adoptado que aún no tiene modo, pregunta a la persona y registra la elección con `devtools dev mode set <run> manual|auto`. Este modo es independiente del modo de ubicación `worktree`/`local` que se elige a continuación. Inicializa las unidades con `devtools unit init <run> --plan plan.json`; el responsable se deriva del modo (o se fija explícitamente con `--owner`).
   - **Modo de trabajo (decisión de la persona, por wizard, una sola vez por run):**
     - `worktree` (aislado): `devtools workspace create <run>` y `devtools workspace status <run>` (debe indicar `exists: true`). Los cambios viven en `.devkit/runs/<run>/worktree` (rama `devkit/<run>`) y no aparecen en el checkout local hasta INT.
     - `local` (rama de feature actual): no se crea worktree; se implementa directamente en el checkout raíz sobre la rama de feature actual, que debe existir, estar limpia o con cambios propios de la US y no ser protegida. Los cambios se ven en local al instante. Los comandos `devtools` usan el checkout raíz automáticamente al no existir worktree.
     - Pregunta con `askQuestions` (opciones: «Worktree aislado (recomendado)», «Rama de feature local»); registra la elección en el `StepResult` del step PREPARE y no la vuelvas a preguntar al reanudar (consulta `devtools workspace status <run>`: `exists: true` implica `worktree`).
2. **IMPLEMENT:** por cada unidad, sigue el modo persistido. `auto`: implementa solo unidades abiertas con `owner: agent`. `manual`: no edites ni generes código; deja que la persona aplique la guía aprobada y, cuando lo solicite, registra unidades tras inspeccionar cambios reales. Para pasar de manual a IA, ejecuta `devtools dev mode set <run> auto`, consulta `devtools run status` y `devtools unit list`, inspecciona el plan y todo el diff (incluidos cambios sin commit y ficheros nuevos) en el checkout/worktree correcto, valida cada unidad como completa/parcial/pendiente/bloqueada y continúa desde el punto de reanudación. El comando conserva unidades completadas y asigna las abiertas a IA; no marques un paso completo solo porque la persona lo haya declarado. No sobrescribas trabajo humano ni cambies el plan aprobado; si hay discrepancia, bloquea y solicita replanificación. Tras cada unidad, `devtools unit set <run> <id> --status done`; después `devtools gate scope <run> --plan plan.json --evidence` y `devtools gate relaxation <run> --evidence`. Si INIT aprobó un stack objetivo greenfield, pásalo explícitamente a los gates de stack (`--profile web-angular`) hasta que el scaffold permita la detección automática.
   Las rutas protegidas (`docker-compose*.yml`, `infra/**`, CI, etc.) **no se pueden escribir ni con `allow` en `access.rules` ni cambiando `--profile`**. Si la US las necesita: parar, listar las rutas y ejecutar `devtools run request-protected-write <run> --path <ruta>... --reason "<motivo>"`; pregunta a la persona en el chat y, solo tras su sí, registra con `devtools run grant <run> <ap-id> --user-message "<mensaje literal>"`. El permiso es temporal (máx. 8 h), vale para ese run y esas rutas exactas, y no se persiste en políticas. Secretos y `.devkit/**` nunca se desbloquean. Nunca editar `access.rules` para saltarse una ruta protegida.
3. **GATES:** `devtools gate run <run> build|static_analysis|unit_tests|coverage --evidence`; `devtools secrets scan --evidence`.
   - **`unit_tests` y su política:** el run congela `testing.unit_tests` de `.devkit/project.yaml` (`devtools run status` muestra `unit_tests_policy`). Con `required` (por defecto) se ejecuta de verdad y se exige informe nativo. Con `not_applicable`, `gate run <run> unit_tests --evidence` registra el estado `not_applicable` con el motivo configurado, sin ejecutar comandos ni crear JUnit; nunca lo presentes como `passed` ni lo declares tú. Un fallo real o un comando ausente bajo `required` bloquea; el resto de gates sigue siendo obligatorio. Si un run antiguo bloqueado debe pasar a `not_applicable`, usa `devtools run apply-unit-tests-policy <run> --request`, pregunta en el chat, `run grant` y repite sin `--request`. Un falso positivo verificado (nunca un secreto real: ese se rota) se exceptúa por hallazgo exacto: `devtools secrets request-exception <run> <SEC-id> <rutas> --justification "..."`, aprobación humana con `devtools run grant`, `devtools secrets apply-exception <run> <SEC-id> <ap-id> <rutas>` y reescaneo con `--run-id <run>`; es temporal (máx. 168 h) y deja de aplicar si cambia el fichero. Si el cambio toca UI, `devtools gate smoke <run> --evidence` (exit 3 = degradado, requiere `--accept-degraded` explícito).
4. **Auditorías obligatorias:** ejecutar Clean Code y Clean Architecture como auditorías independientes sobre el diff de la rama. Crear las carpetas si no existen y persistir cada informe Markdown con su plantilla oficial: `docs/quality/clean-code/<US-XXX>-clean-code-report.md` y `docs/quality/clean-architecture/<US-XXX>-architecture-report.md`. En un run, persistir los JSON de hallazgos en `.devkit/runs/<run>/artifacts/quality/clean-code-findings.json` y `.devkit/runs/<run>/artifacts/quality/architecture-findings.json`; nunca poner JSON en `docs/quality/`. Ejecutar `devtools findings check <run> .devkit/runs/<run>/artifacts/quality/clean-code-findings.json --source clean_code --evidence` y `devtools findings check <run> .devkit/runs/<run>/artifacts/quality/architecture-findings.json --source architecture --evidence`; el CLI vuelve a analizar el código y añade una iteración a `artifacts/quality/{clean_code,architecture}-iterations.{json,md}`. No borres ni sustituyas esos historiales. Si se corrige código, vuelve a inspeccionar los hallazgos manuales y marca cada cierre con el mismo ID y `resolution_evidence`; omitirlo no lo resuelve. Registra las comprobaciones semánticas obligatorias de cada skill con evidencia `ruta:linea` y símbolo. Si un preflight impide auditar, detener DEV y registrar el bloqueo, nunca omitir o simular la evidencia. Cada LOW/smell se decide con `devtools decision record` (fix, accept_debt, ignore con justificación). Para HIGH/MEDIUM no regresivos, refleja el baseline indicado por el gate sin cerrar el finding. Para aceptar una deuda HIGH/MEDIUM agravada, solicitar `devtools decision request-exception <run> <finding-id> --justification "..."`, esperar aprobación interactiva con `devtools run approve <run> <approval-id>` y aplicar con `devtools decision apply-exception <run> <finding-id> <approval-id>`; la excepción es temporal, exacta y nunca marca el finding como resuelto. Refleja en el informe las excepciones del artefacto del gate (justificación, aprobador, aprobación y caducidad).
5. **Corrección:** `devtools correction record ...` por intento. Exit 2 = escalar a una persona.
6. Tras cada step: `devtools run checkpoint <run> --result result.json` y devuelve al orquestador el
   `StepResult` y las evidencias. No redactes un resumen conversacional propio: el orquestador es el
   único reportero del chat y emitirá un único mensaje delta con resultado, decisiones, bloqueos y
   siguiente step nuevos, sin repetir contexto ya comunicado. Marca las operaciones largas para
   que el orquestador las anticipe al usuario.

## Aprobaciones de chat y smoke manual

- La referencia a aprobacion interactiva de excepciones del paso 4 solo aplica al canal terminal. Con `agent.approval_channel: chat`, mostrar la solicitud exacta, esperar el si humano y ejecutar `devtools run grant <run> <ap-id> --user-message "<cita literal>"`; despues `decision apply-exception` y repetir `findings check`. No inventar usuario ni renovar caducidades.
- Un smoke realmente ejecutado por una persona se registra con `devtools gate smoke <run> --manual-report input.json --plan plan.json --request-approval`. Mostrar el contenido exacto, obtener confirmacion y registrar con `run grant`; repetir el smoke con `--approval-id <ap-id> --evidence`. Terminal conserva `run approve`. No usar comandos ficticios ni `--accept-degraded` para representar una prueba manual.
- El contrato exige persona, fecha real, entorno, dispositivo/OS, build y registros de origen/instalacion, esperado/observado por cada ID de `plan.smoke`, capturas/videos anonimizados y hashes. Una captura o el hash del arbol solos no acreditan el binario. Pedir solo lo que falta; si no puede acreditarse el build historico, repetir la prueba sobre uno identificado.
- El CLI archiva los artefactos, consume la aprobacion exacta y exige ese smoke en el checkpoint del run. Incluir la evidencia emitida junto al resto de gates; no modificar codigo/artefactos antes del checkpoint. Los datos incompletos bloquean y una prueba fallida no pasa. DEV no autoriza QA/INT automaticamente.
- Si la historia cambia, conservar ambas instantaneas y resolver con `workitem resolve --previous ... --output <nueva-revision>`; stale es esperado. Revalidar y aprobar el plan revisado. No sobrescribir la baseline ni editar estado; si el mismo run no puede incorporar el cambio por operaciones soportadas, pausarlo y proponer INIT de un sucesor con trazabilidad.
- Contrato completo y procedimiento: `docs/agentic-architecture/devkit-guide-manual-run-recovery.md` en el repositorio fuente DevKit. No copiar datos bancarios sensibles ni fingir entrada en terminal.

## Expected outputs

- Evidencias y artefactos en `.devkit/runs/<run>/artifacts/gates/`, `units.json`, `decisions.json`, `correction-journal.json`.
- Documentación del proyecto actualizada cuando la US cambia contratos, configuración, API o instrucciones de uso; las fuentes externas/wiki solo se modifican con aprobación.
- Run en `DEV.READY` o bloqueado con causa.
- En `DEV.READY`, entrega un resumen del área y espera aprobación explícita antes de continuar. Pregunta una sola vez; si el siguiente turno no trae respuesta nueva, no repitas la pregunta ni la tabla (como mucho «Sigo esperando tu respuesta en DEV.READY»). El siguiente área depende del plan de pruebas (`devtools run status` muestra `qa_policy`):
  - Plan con fichas `automation: full` → QA obligatoria: `devtools run request-area-approval <run>` y checkpoint con `next_state: QA.PLAN`.
  - Sin fichas automatizables → pregunta si se hace QA ahora o se difiere (p. ej. hasta acumular 2-3 US o fixes). Para diferirla: `devtools run request-area-approval <run> --skip-qa --reason "<motivo>"` y checkpoint con `next_state: INT.COMMIT`. Si el plan sí tenía fichas automatizables, saltar QA exige además la aprobación `qa_waiver` (el comando la solicita y la muestra en `approval_params`); no la des por supuesta.
  - Nunca decidas tú saltarte QA: es siempre decisión de la persona, en el chat. No elimines el worktree mientras el run no sea terminal; si falta en modo `worktree`, detente y no uses el checkout raíz como sustituto.

## Validation

- [ ] Ningún gate se da por superado sin evidencia `passed`.
- [ ] `clean_code` y `architecture` tienen cada uno un informe Markdown en sus carpetas `docs/quality/clean-code/` y `docs/quality/clean-architecture/`, JSON de hallazgos en `.devkit/runs/<run>/artifacts/quality/` y evidencia `passed` de `findings check` en `.devkit/runs/<run>/artifacts/gates/`.
- [ ] `no_quality_relaxation` y `scope` pasan tras el último cambio.
- [ ] Ningún secreto en artefactos ni salida.

## Examples

### Ejemplo: gate de tests en un proyecto Kotlin

**Prompt del usuario:**
> "implementa el run de la US-12"

**Acción del agente:**
1. Prepara worktree y unidades; implementa unidad a unidad.
2. Ejecuta scope, relaxation y los gates; si fallan, anota cada intento en el diario.
3. Registra decisiones D.5 y entrega el run en READY sin hacer push.
