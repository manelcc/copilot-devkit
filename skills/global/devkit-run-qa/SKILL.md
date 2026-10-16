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

**Cuándo corre QA:** si el plan tiene alguna ficha `automation: full`, QA es obligatoria (saltarla exige
`qa_waiver`). Si no, la persona puede diferirla desde `DEV.READY` (`devtools run request-area-approval <run> --skip-qa --reason "..."`)
para acumular varias US o fixes; entonces se ejecuta como QA de lote sobre el run que las reúna.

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
- `qa.approved_frameworks` (capa → framework) en `.devkit/project.yaml`.

**Contexto opcional:**
- Journeys `qa/journeys/*.xml`; perfil de dispositivo fijo.

## Steps

1. **PLAN:** `devtools qa plan <run> --acceptance ac.json --build-sha $(devtools qa tree-hash <run>) --cards plan.json [--ui] --evidence` (gate `qa_plan`). Las fichas pasan a ser casos; los AC sin ficha se derivan.
2. **GENERATE:** escribir los casos con el framework aprobado; `devtools qa cases <run> --acceptance ac.json --evidence` (gate `qa_cases`).
3. **EXECUTE:** `devtools qa device provision <run> --platform android|ios --profile <p>` (en fichas `physical`, usa el dispositivo conectado; en `any`, el emulador o el dispositivo que se indique). En Android: `devtools qa run-cards <run> --cards plan.json --device <id> --app-id <pkg> --build-sha <hash> --os "Android 14"` ejecuta las fichas con el CLI `android` + adb, captura logcat, capturas, layout y trazas Perfetto, y escribe `qa/raw-report.json` y `qa/report.md`. Las fichas `assisted` (p. ej. acercar una tarjeta NFC) solo se ejecutan con `--assisted`: **antes** de lanzarlo, dile a la persona en el chat qué debe hacer y confirma que está lista; el comando espera la señal (logcat/layout) hasta el timeout de la ficha. Los casos unit/integración se ejecutan con su framework y se fusionan con `--merge`. `devtools qa execute <run> --report qa/raw-report.json --evidence` clasifica fallos, genera defectos y deja el informe final (gate `qa_execution`). `devtools qa device teardown <run>` al terminar.
4. **REGRESSION:** `devtools qa regression propose <run> --evidence`; una persona aprueba `promote_regression` con `devtools qa regression params-hash` **en el chat** (registra con `devtools run grant <run> <ap-id> --user-message "<cita literal>"`, sin pedir abrir un terminal); después `devtools qa regression promote`.
5. Journeys: `devtools qa journey parse|report|replay`; el replay se propone solo tras N ejecuciones consecutivas verdes.
6. Tras cada step: `devtools run checkpoint <run> --result result.json` y devuelve al orquestador el
   `StepResult` y las evidencias. No redactes un resumen conversacional propio: el orquestador es el
   único reportero del chat y emitirá un único mensaje delta con resultado, decisiones, bloqueos y
   siguiente step nuevos, sin repetir contexto ya comunicado. Marca las operaciones largas para
   que el orquestador las anticipe al usuario.

## Expected outputs

- `qa/test-plan.json`, `traceability-matrix.json`, `execution-report.json`, `report.md`, `evidence/<ficha>/`, `defects/*.md`, `regression-proposal.json`.
- Las fichas con `regression_candidate` verdes alimentan la propuesta de regresión: se reutilizan tal cual, sin reescribirlas.
- Run en `QA.READY` o bloqueado con causa.

- La traza Perfetto y la evidencia opcional del CLI `android` son informativas: si fallan, quedan en el informe como «Evidencia no capturada» y no bloquean la ficha ni la salida de QA.

- Regresión del proyecto: `devtools qa run-cards ... --regression` añade las fichas del catálogo (`.devkit/testcards/cards/`). Promover una ficha del plan (`devtools qa catalog promote --plan plan.json --card TC4 --as REG-reserva`) requiere el sí de la persona en el chat (`promote_regression`).

## Validation

- [ ] Todo AC trazado a casos y resultados; ningún fallo sin clasificar.
- [ ] Sin framework de test no aprobado; sin promoción a regresión sin aprobación.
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
