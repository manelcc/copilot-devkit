---
name: "devkit-run-development"
description: "Recorre los steps de DEV de un run agéntico: worktree aislado, unidades de cambio, gates de calidad con evidencia, hallazgos con decisiones D.5 y bucle de corrección acotado."
triggers:
  - "implementa el run"
  - "ejecuta el área de desarrollo del run"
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

**Trigger phrases:**
- "implementa el run"
- "ejecuta el área de desarrollo del run"

## When NOT to use

- Para planificar o resolver la US → `devkit-run-initialization`.
- En proyectos con `lifecycle.mode: legacy`.

## Inputs

**Contexto requerido:**
- `run_id` y plan JSON v2 aprobado.
- Comandos de gates en `.devkit/project.yaml` (`gates.<gate>`) si el perfil no tiene valores por defecto (iOS, Spring).

**Contexto opcional:**
- `mobile.device_smoke.steps` para el smoke en dispositivo.

## Steps

1. **PREPARE:** `devtools gate plan-current <run> --plan plan.json --work-item wi.json --evidence`; `devtools workspace create <run>`; `devtools unit init <run> --plan plan.json`.
2. **IMPLEMENT:** por cada unidad, implementar en el worktree, `devtools unit set <run> <id> --status done`; después `devtools gate scope <run> --plan plan.json --evidence` y `devtools gate relaxation <run> --evidence`.
3. **GATES:** `devtools gate run <run> build|static_analysis|unit_tests|coverage --evidence`; `devtools secrets scan --evidence`; si el cambio toca UI, `devtools gate smoke <run> --evidence` (exit 3 = degradado, requiere `--accept-degraded` explícito).
4. **Hallazgos:** `devtools findings check <run> <informe> --source clean_code|architecture --evidence`; cada LOW/smell se decide con `devtools decision record` (fix, accept_debt, ignore con justificación).
5. **Corrección:** `devtools correction record ...` por intento. Exit 2 = escalar a una persona.
6. Tras cada step: `devtools run checkpoint <run> --result result.json`.

## Expected outputs

- Evidencias y artefactos en `.devkit/runs/<run>/artifacts/gates/`, `units.json`, `decisions.json`, `correction-journal.json`.
- Run en `DEV.READY` o bloqueado con causa.

## Validation

- [ ] Ningún gate se da por superado sin evidencia `passed`.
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
