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

## Steps

0. **SELECCIÓN DE US (interactiva aunque el agente sea autónomo):**
   a. *Config guiada:* si falta `.devkit/project.yaml`, no pedir al usuario que ejecute comandos. Detectar repositorios Git hijos, mostrar la propuesta (`lifecycle.mode: runtime`, `repository.role: coordinator`, `repository.repos` y `backlog`) y pedir aprobación para escribirla. Después guiar, una pregunta por turno, la creación de `.devkit/environments/default.yaml`: pedir URL/proyecto GitLab, el fichero que contiene el token (`token_env_file`, por ejemplo `.env.dev`) y el nombre de la variable (`token_ref`). Nunca pedir el token. Escribir y validar ambos ficheros solo tras aprobación; cargar esa variable automáticamente en cada llamada.
   b. *Candidatas:* si el usuario no ha indicado la US, `devtools backlog candidates --json` y **mostrar 4 candidatas** (las IN-PROGRESS primero, luego BACKLOG por prioridad) con id, título, repo, prioridad y enlace. El usuario elige; el agente nunca elige solo.
   c. *Mover:* con la elección confirmada, `devtools backlog start <id>` (BACKLOG → IN-PROGRESS en el proveedor, verificado; idempotente). Si falla, informar del estado real y no seguir.
   d. *Resolver repo:* usar el campo `target_path` de la candidata y exigir que exista y sea un Git repo. Si falta el mapeo, bloquear y pedir añadir `repository.repos.<repo>`; no asumir ni cambiar de repositorio silenciosamente.
   e. *Abrir run:* cambiar el contexto de trabajo al `target_path` resuelto y ejecutar allí `devtools run start --us <id> --pre-branch` (en una rama protegida el run abre en solo lectura).
1. **DISCOVER:** en el `target_path` resuelto, `devtools project inventory --evidence` → gate `project_inventory`.
2. **STACK_DETECT:** `devtools stack detect --evidence` (usa el stack guardado en `project.yaml`; `--save` guarda decisiones nuevas); si hay ambigüedad (exit 1), pedir al usuario `--resolve`.
3. **CONFIG:** `devtools config validate --evidence` → `config_valid`.
4. **CAPABILITIES:** `devtools capabilities resolve --evidence` → `capability_manifest`.
5. **WORK_ITEM:** `devtools workitem resolve --evidence`. Sin entorno o token → `BLOCKED`, sin inventar la US.
6. **BASELINE:** `devtools baseline run --evidence`; separa fallos preexistentes de regresiones.
7. **CONTEXT:** `devtools context build --evidence`; respeta reglas de acceso y redacta secretos.
7b. **BRANCH (tras CONTEXT, antes de redactar el plan):** ya con US, stack y contexto conocidos, proponer `feature/us-<id>-<título>` y, con aprobación explícita, `devtools run branch <run_id> --slug <título> [--base <rama>]`. Crea la rama desde la base local (sin push, árbol limpio), la asocia al run y la deshace si falla. `INIT.PLAN` no se cierra en una rama protegida.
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
