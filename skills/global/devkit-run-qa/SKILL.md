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

Ejecuta el área QA del runtime sobre un build/SHA concreto, tras la integración. Cada gate produce evidencia con
`--evidence` que `devtools run checkpoint` valida. No cambia código productivo.

## When to use

- El run está en `QA` o se adopta una MR (`run start --area QA --adopt --mr <id>`).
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
- `run_id`, criterios de aceptación (`ac.json`: lista de `{id, text}`) y SHA del build.
- `qa.approved_frameworks` (capa → framework) en `.devkit/project.yaml`.

**Contexto opcional:**
- Journeys `qa/journeys/*.xml`; perfil de dispositivo fijo.

## Steps

1. **PLAN:** `devtools qa plan <run> --acceptance ac.json --build-sha <sha> [--ui] --evidence` (gate `qa_plan`).
2. **GENERATE:** escribir los casos con el framework aprobado; `devtools qa cases <run> --acceptance ac.json --evidence` (gate `qa_cases`).
3. **EXECUTE:** `devtools qa device provision <run> --platform android|ios --profile <p>`; ejecutar solo `devtools qa pending`; `devtools qa execute <run> --report raw.json --evidence` clasifica fallos y genera defectos (gate `qa_execution`). `devtools qa device teardown <run>` al terminar.
4. **REGRESSION:** `devtools qa regression propose <run> --evidence`; una persona aprueba `promote_regression` con `devtools qa regression params-hash` **en el chat** (registra con `devtools run grant <run> <ap-id> --user-message "<cita literal>"`, sin pedir abrir un terminal); después `devtools qa regression promote`.
5. Journeys: `devtools qa journey parse|report|replay`; el replay se propone solo tras N ejecuciones consecutivas verdes.
6. Tras cada step: `devtools run checkpoint <run> --result result.json` y devuelve al orquestador el
   `StepResult` y las evidencias. No redactes un resumen conversacional propio: el orquestador es el
   único reportero del chat y emitirá un único mensaje delta con resultado, decisiones, bloqueos y
   siguiente step nuevos, sin repetir contexto ya comunicado. Marca las operaciones largas para
   que el orquestador las anticipe al usuario.

## Expected outputs

- `qa/test-plan.json`, `traceability-matrix.json`, `execution-report.json`, `defects/*.md`, `regression-proposal.json`.
- Run en `QA.READY` o bloqueado con causa.

## Validation

- [ ] Todo AC trazado a casos y resultados; ningún fallo sin clasificar.
- [ ] Sin framework de test no aprobado; sin promoción a regresión sin aprobación.
- [ ] Emulador/simulador eliminado al terminar o abortar.

## Examples

### Ejemplo: fallo de producto en QA

**Prompt del usuario:**
> "ejecuta QA del run us-12"

**Acción del agente:**
1. Planifica, ejecuta y clasifica: un caso falla de forma consistente (`product_defect`).
2. Deja el defecto con pasos reproducibles, SHA y entorno; el run queda bloqueado en EXECUTE.
3. No toca código productivo: devuelve el control a un ciclo de defecto autorizado.
