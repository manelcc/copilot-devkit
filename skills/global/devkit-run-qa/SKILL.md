---
name: "devkit-run-qa"
description: "Recorre los steps de QA de un run agéntico: plan de riesgo, casos trazables a AC, ejecución en dispositivo con evidencias, triage de fallos y propuesta de regresión con aprobación humana."
triggers:
  - "ejecuta QA del run"
  - "propón la regresión del run"
  - "triage de fallos de QA"
non_triggers:
  - "implementa el run"
  - "abre la MR del run"
  - "proyecto en modo legacy"
---

# Devkit Run QA

## Purpose

Ejecuta el área QA del runtime entre DEV e INT, sobre el código local exacto que se va a integrar (ligado por
`devtools qa tree-hash`). Parte de las **fichas de prueba** (`test_cards`) aprobadas con el plan de INIT. Cada gate
produce evidencia con `--evidence` que `devtools run checkpoint` valida. No cambia código productivo.

**Cuándo corre QA:** QA verifica integración y recorridos E2E; no ejecuta ni sustituye tests unitarios, que son
responsabilidad de DEV. Sus casos pueden ser automáticos, asistidos o manuales. Si el plan tiene fichas QA, la
QA es obligatoria aunque requieran participación humana; saltarla exige `qa_waiver`. La persona puede diferirla
desde `DEV.READY` (`devtools run request-area-approval <run> --skip-qa --reason "..."`) para acumular varios
runs; ese waiver no convierte los casos omitidos en aprobados.

## When to use

- El run está en `QA` (tras `DEV.READY`) o se adopta (`run start --area QA --adopt`).
- Se reanuda: `devtools qa pending` indica solo los casos no ejecutados con ese SHA.

**Trigger phrases:**
- "ejecuta QA del run"
- "propón la regresión del run"
- "triage de fallos de QA"

## When NOT to use

- Implementar o integrar → `devkit-run-development` y `devkit-run-integration`.
- En proyectos con `lifecycle.mode: legacy`.

## Inputs

**Contexto requerido:**
- `run_id`, criterios de aceptación (`ac.json`: lista de `{id, text}`) y el plan aprobado con `test_cards`.
- Hash del código bajo prueba: `devtools qa tree-hash <run>` (úsalo como `--build-sha`).
- Gate `unit_tests` de DEV en PASS y sus informes nativos guardados con hashes en los artefactos del run; solo si la política congelada del run es `not_applicable` basta el registro `not_applicable` de DEV (sin informe). Una ficha o afirmación manual no sustituye esa evidencia.
- `qa.approved_frameworks` (solo capas `integration` y `e2e`) en `.devkit/project.yaml`.
- Entorno y versión del target identificables. Los comandos `qa.commands` automáticos no están
  acreditados frente al oráculo aprobado y `run-configured` los rechaza.

**Contexto opcional:**
- Journeys `qa/journeys/*.xml`; perfil de dispositivo fijo.

## Steps

**Run multirrepositorio:** trabaja desde el coordinador. `qa tree-hash` identifica el conjunto de
árboles; el gate unitario debe estar vigente en todos los repositorios. El informe QA queda obsoleto
si cambia cualquier repositorio. `qa.commands` no es una vía verificable aunque declare `repo_id`.
La atestación manual por repositorio no está disponible en esta vía; si es necesaria, bloquea y
escala, sin inventar evidencia.

1. **PLAN:** `devtools qa plan <run> --acceptance ac.json --build-sha "$(devtools qa tree-hash <run>)" --cards plan.json --evidence` (gate `qa_plan`). Las fichas pasan a ser casos; los AC sin ficha se derivan a integración o E2E. No configures `unit` en QA. El plan aprobado cubre los pasos expandidos de `use`: si cambió una ficha o flujo, o una aprobación antigua no congeló su expansión, vuelve a INIT para una nueva revisión y aprobación; regenera matriz y evidencias.
2. **CASES:** `devtools qa cases <run> --acceptance ac.json --evidence` genera casos y matriz trazables (gate `qa_cases`). Comprueba que cada AC tenga oráculo, entorno y modalidad de ejecución adecuados.
3. **EXECUTE AUTOMATED:** para fichas HTTP declarativas usa `devtools qa run-http-cards <run> --cards plan.json --base-url <url> --build-sha <hash> --environment-id <id> --target-version <version>`; configura antes `qa.http.allowed_hosts` con el host exacto y puerto del entorno QA. Solo se ejecutan peticiones a esos hosts. Las fichas usan `http_request` y `http_assert` (status, presencia, ausencia o igualdad JSON); los valores esperados distinguen `null`, `0` y `false`. Las credenciales se referencian como `env:NOMBRE` y se inyectan en el entorno del runner. Se admite firma HMAC-SHA256 v1 con referencias `INTERNAL_AUTH_SERVICE_ID`, `INTERNAL_AUTH_KEY_ID` e `INTERNAL_AUTH_SECRET`; la firma usa el método, ruta/query canónica, hash de los bytes exactos del body, timestamp UTC y service id del contrato del proyecto. No se guarda la firma ni el secreto. Para fichas Android usa `devtools qa run-cards <run> --cards plan.json --device <id> --app-id <pkg> --build-sha <hash> --os "Android 14"`. Si hay varios runners, combina los informes con `--merge` y comprueba que cada AC quedó ejecutado. `run-configured` rechaza `qa.commands`: ni un `argv` shell-free ni exit code cero acreditan el oráculo. Si no hay runner verificable, bloquea o solicita resolver/diferir QA.
4. **EXECUTE ASSISTED / MANUAL:** para fichas Android `assisted`, avisa a la persona de la acción concreta y confirma que está presente; entonces ejecuta `run-cards` con `--assisted --assisted-by <identificador>`. El runner espera la señal declarada y además valida las aserciones del caso. Una ficha `manual` la ejecuta la persona con sus pasos; registra lo observado con `devtools qa attest <run> --case <id> --actor <id> --expected "<esperado>" --actual "<observado>" --result passed|failed --artifact <captura.png|video.mp4>`. La atestación requiere confirmación interactiva, copia los adjuntos permitidos y calcula sus hashes. No atribuyas ejecuciones manuales al runner.
5. **VALIDATE / TRIAGE:** los runners escriben `qa/raw-report.json`; finaliza con `devtools qa execute <run> --report <run-dir>/qa/raw-report.json --evidence`. Para una campaña solo manual, `qa run-configured --manual-only` puede generar el informe inicial pendiente sin consumir `qa.commands`; su código de salida será no-cero mientras haya casos sin resolver, pero deja el informe para completar con `qa attest`. Solo se acepta el artefacto esperado bajo el run, el build SHA planificado, un entorno coincidente, productores aprobados, metadatos de ejecución y evidencias existentes con hashes válidos. Para fichas automáticas/asistidas, los hashes de ficha y pasos del informe y `execution.json` deben corresponder al plan aprobado y a la matriz; la evidencia manual sigue el contrato de atestación. `pending_human` y `skipped` bloquean el gate: resuelve, corrige o difiere QA con aprobación explícita. Clasifica fallos y revisa `qa/report.md`, `qa/execution-report.json` y `qa/defects/`. No inventes informes ni edites el reporte para convertir un caso en PASS.
6. **REGRESSION:** `devtools qa regression propose <run> --evidence`; una persona aprueba `promote_regression` con `devtools qa regression params-hash` **en el chat** (registra con `devtools run grant <run> <ap-id> --user-message "<cita literal>"`, sin pedir abrir un terminal); después `devtools qa regression promote`.
7. Journeys: `devtools qa journey parse|report|replay`; el replay se propone solo tras N ejecuciones consecutivas verdes.
7b. **Defectos → DEV:** si el triage deja algún `product_defect` o un AC sin cumplir, QA no se cierra ni se bloquea: `devtools run rework <run> --reason "<defectos>"` devuelve el run a `DEV.IMPLEMENT` (válido desde `QA.EXECUTE`, `QA.REGRESSION` y `QA.READY`). Los gates de DEV quedan obsoletos y los defectos en `pending_items`. Tras corregir, DEV repite `DEV.GATES` y `DEV.READY`, y QA vuelve a empezar con el nuevo `tree-hash`. Los fallos de entorno se reintentan o bloquean; no vuelven a DEV.
8. Tras cada step: `devtools run checkpoint <run> --result result.json` y devuelve al orquestador el
   `StepResult` y las evidencias. No redactes un resumen conversacional propio: el orquestador es el
   único reportero del chat y emitirá un único mensaje delta con resultado, decisiones, bloqueos y
   siguiente step nuevos, sin repetir contexto ya comunicado. Marca las operaciones largas para
   que el orquestador las anticipe al usuario.

## Atestaciones manuales por chat

- Con canal chat, no simular el `click.confirm` del flujo terminal. Preparar una declaracion por caso y ejecutar `devtools qa attest <run> --case <id> --manual-report input.json --request-approval`; mostrar el contenido exacto a la persona, esperar su confirmacion y registrar `devtools run grant <run> <ap-id> --user-message "<cita literal>"`. Aplicar con el mismo `qa attest` y `--approval-id <ap-id>`; finalizar mediante `qa execute --evidence` y checkpoint normales. El flujo interactivo existente sigue disponible para personas en terminal.
- Para una campana totalmente manual, `qa run-configured ... --manual-only --os "<OS probado>" --device <target>` prepara casos pending_human sin ejecutarlos. Fijar `--build-sha` con `qa tree-hash`, entorno y version reales. Su salida no-cero mientras queden pendientes no permite inventar resultados.
- La declaracion liga run, estado, hash canonico de la matriz, caso, persona, fecha original, entorno, dispositivo/OS, build/binario y registros de origen/instalacion, esperado, observado, resultado y evidencia anonimizada con hashes. El CLI valida tanto las copias como la correspondencia con el codigo y el informe/entorno planificados, y vuelve a comprobar al aceptar el checkpoint.
- Una confirmacion global no completa resultados especificos. Mantener pending_human si falta prueba, aprobacion o evidencia; un failed se conserva como fallo. Reutilizar pruebas previas solo con datos y evidencia suficientes del mismo build; pedir unicamente lo que falta, sin atribuir pruebas humanas al runner. Un smoke de DEV no inicia ni supera la campana QA.
- No presentar los hashes como prueba criptografica de ejecucion ni la cita como identidad autenticada. Nunca conservar PAN, CVV ni originales sensibles. Contrato completo: `docs/agentic-architecture/devkit-guide-manual-run-recovery.md` en la fuente DevKit.

## Expected outputs

- `qa/test-plan.json`, `traceability-matrix.json`, `environment.json`, `execution-report.json`, `report.md`,
  `evidence-manifest.json`, artefactos por caso con hashes, `defects/*.md` y `regression-proposal.json`.
- Las fichas con `regression_candidate` verdes alimentan la propuesta de regresión: se reutilizan tal cual, sin reescribirlas.
- Run en `QA.READY` o bloqueado con causa.
- Evidencia requerida ausente, alterada, sin procedencia admitida o con SHA/entorno discordante bloquea QA.
- Docker es inspeccionado, no provisionado: el runner configurado no levanta contenedores, no espera readiness ni los limpia.
- El runner genérico inicializa casos manuales pendientes; no ejecuta `qa.commands` automáticos sin vínculo verificable. No reemplaza adaptadores nativos por plataforma. La cobertura Android es la única ejecución móvil implementada.

- Regresión del proyecto: `devtools qa run-cards ... --regression` añade fichas del catálogo (`.devkit/testcards/cards/`) solo si coinciden con la matriz y revisión aprobadas; las demás requieren volver a INIT. Promover una ficha del plan (`devtools qa catalog promote --plan plan.json --card TC4 --as REG-reserva`) requiere el sí de la persona en el chat (`promote_regression`).

## Validation

- [ ] Todo AC trazado a casos de integración/E2E; los unitarios constan solo como gate/evidencia de DEV.
- [ ] Cada caso reporta modalidad real, entorno, versión, SHA, runner o persona, timestamps, pasos y evidencias verificables.
- [ ] No hay `pending_human`, `skipped`, fallo ni evidencia ausente/alterada en un QA aprobado.
- [ ] Sin framework/runner no aprobado; sin promoción a regresión sin aprobación.
- [ ] Fichas HTTP solo apuntan a `qa.http.allowed_hosts`; secretos se inyectan por entorno y no aparecen en plan/evidencia.
- [ ] Emulador/simulador eliminado al terminar o abortar.
- [ ] Si el código cambia tras la QA, `devtools integration commit run` falla (informe obsoleto): repite QA.
- [ ] Logcat y trazas pasan por la redacción de secretos y respetan la retención configurada.

## Examples

### Ejemplo: fallo de producto en QA

**Prompt del usuario:**
> "ejecuta QA del run us-12"

**Acción del agente:**
1. Planifica, ejecuta y clasifica: un caso falla de forma consistente (`product_defect`).
2. Deja el defecto con pasos reproducibles, SHA y entorno; el run queda bloqueado en EXECUTE.
3. No toca código productivo: devuelve el control a un ciclo de defecto autorizado.
