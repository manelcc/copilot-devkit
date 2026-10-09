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
- `run_id`: run activo (`devtools run start`).
- Rama de feature con la US en su nombre, o `--work-item`. Si estás en una rama protegida, INIT la crea (paso 0).

**Contexto opcional:**
- `--resolve módulo=perfil` para stacks ambiguos; `--env` para el entorno GitLab.

## Steps

0. **BRANCH (solo si la rama actual es protegida):** proponer al usuario el nombre `feature/us-<id>[-<slug>]` y la base (`develop` por defecto); con su aprobación explícita ejecutar `devtools run start --us <id> --create-branch [--slug <texto>] [--base <rama>]`. Crea la rama desde la base local, sin push, y exige árbol limpio; si falla tras crearla, la deshace. Nunca se crean runs ni se actúa sobre ramas protegidas.
1. **DISCOVER:** `devtools project inventory --evidence` → gate `project_inventory`.
2. **STACK_DETECT:** `devtools stack detect --evidence`; si hay ambigüedad (exit 1), pedir al usuario `--resolve`.
3. **CONFIG:** `devtools config validate --evidence` → `config_valid`.
4. **CAPABILITIES:** `devtools capabilities resolve --evidence` → `capability_manifest`.
5. **WORK_ITEM:** `devtools workitem resolve --evidence`. Sin entorno o token → `BLOCKED`, sin inventar la US.
6. **BASELINE:** `devtools baseline run --evidence`; separa fallos preexistentes de regresiones.
7. **CONTEXT:** `devtools context build --evidence`; respeta reglas de acceso y redacta secretos.
8. **PLAN:** redactar el plan JSON v2 y ejecutar `devtools plan validate --evidence`; luego
   `devtools plan request-approval <run_id>`. La aprobación la da una persona con `devtools run approve`.
9. **Skills remotas (opcional):** `devtools skills resolve <run_id> --origin <origen>`; exit 2 = scripts nuevos a revisar.

Tras cada step: `devtools run checkpoint <run_id> --result result.json`.

## Expected outputs

- Evidencias por gate y artefactos en `.devkit/runs/<run_id>/artifacts/`.
- Plan validado con su hash y solicitud de aprobación registrada.
- Éxito: el run llega a `INIT.READY` tras la aprobación; fallo: step `BLOCKED` con causa.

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
