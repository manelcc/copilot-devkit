---
name: "devkit-run-integration"
description: "Recorre los steps de INT de un run agéntico: commits agrupados, push con guarda, MR en borrador, seguimiento de CI correlado por SHA y reparación acotada con diario."
triggers:
  - "integra el run"
  - "abre la MR del run"
  - "repara la CI del run"
non_triggers:
  - "implementa el run"
  - "fusiona la MR"
  - "proyecto en modo legacy"
---

# Devkit Run Integration

## Purpose

Ejecuta el área INT del runtime sobre un run con `DEV.READY`. Cada gate produce evidencia con `--evidence`
que `devtools run checkpoint` valida. No fusiona ni modifica la CI.

## When to use

- El run está en `INT` o se adopta una rama/MR existente (`run start --area INT --adopt ...`).
- Se reanuda tras un corte o un timeout de CI: las acciones ya hechas no se repiten.

**Trigger phrases:**
- "integra el run"
- "abre la MR del run"
- "repara la CI del run"

## When NOT to use

- Implementar o planificar → `devkit-run-development` y `devkit-run-initialization`.
- Merge → decisión humana.

## Inputs

**Contexto requerido:**
- `run_id` en `INT`, unidades en `units.json` y entorno `.devkit/environments/<env>.yaml` (`provider: gitlab`).
- Variable de entorno con el token indicado en `gitlab.token_ref`.

**Contexto opcional:**
- `--protection warn|block|off` para la protección de la rama destino.

## Steps

1. **COMMIT:** `devtools integration commit plan <run>`; `devtools integration commit run <run> --evidence`.
2. **PUSH:** `devtools integration push <run> --branch <rama> [--expected-remote-head <sha>] --evidence`.
3. **MR:** `devtools integration render-mr <run> --branch <rama> > mr.md`; `devtools integration mr <run> --branch <rama> --title ... --description-file mr.md --evidence` (borrador; reutiliza la MR existente).
4. **CI_MONITOR:** `devtools integration ci status --branch <rama> --sha <sha> --wait 900 --evidence`.
5. **CI_REPAIR:** `devtools integration ci failures ...` clasifica cada job. `transient`: un único `ci retry`. `product_code`: hipótesis, cambio, gates locales, commit atómico, push y `repair record`. Resto de categorías: BLOCKED y escalar.
6. **Verificación:** `devtools integration repair status <run> --check-no-relaxation --base <sha> --evidence`.
7. Tras cada step: `devtools run checkpoint <run> --result result.json`.

## Expected outputs

- Commits, push y MR registrados en `external-actions.jsonl`; `repair-journal.json` si hubo reparación.
- Run en `INT.READY` o bloqueado con causa.

## Validation

- [ ] Ningún commit, push ni MR duplicado al reanudar.
- [ ] Ninguna modificación de CI, umbrales o tests para obtener verde.
- [ ] Ningún secreto ni token en salida, MR o trazas.

## Examples

### Ejemplo: CI falla por un test

**Prompt del usuario:**
> "repara la CI del run us-12"

**Acción del agente:**
1. Obtiene los jobs fallidos y los clasifica como `product_code`.
2. Corrige, pasa los gates locales, hace commit atómico y push, y registra el ciclo.
3. Si la misma causa falla dos veces, escala a una persona.
