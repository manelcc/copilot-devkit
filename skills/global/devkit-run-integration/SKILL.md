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

Ejecuta el área INT del runtime sobre un run con `QA.READY` (QA superada con informe) o con `DEV.READY` y QA diferida con aprobación. Cada gate produce evidencia con `--evidence`
que `devtools run checkpoint` valida. Fusiona la MR/PR únicamente tras aprobación explícita por chat y no modifica la CI.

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
- El `work-item.json` resuelto en INIT, o el bloque de trazabilidad equivalente, con el Work Item IID y URL.

**Contexto opcional:**
- `--protection warn|block|off` para la protección de la rama destino.

## Steps

**Run multirrepositorio:** usa exclusivamente `devtools multirepo commit|push|mr|ci --repo <id>`
para cada repositorio y `multirepo aggregate` para las evidencias de cada checkpoint. Verifica
proveedor, remoto y SHA del repositorio. La fusión exige `multirepo request-merge`, un sí humano
individual y `multirepo merge --approval-id <id>` por repo; agrega `merge_verified` solo después
de verificar todos. Tras los merges, mueve la US GitLab a TESTING. En CI fallida, pausa y escala:
el bucle monorrepo de reparación y sus excepciones no se aplica. Reanuda operaciones pendientes
con los mismos parámetros; no elimines ni recrees worktrees. Guía:
`docs/agentic-architecture/13-guia-piloto-mycardiochef.md`, sección 7.

1. **COMMIT:** `devtools integration commit plan <run>`; `devtools integration commit run <run> --evidence`.
2. **PUSH:** `devtools integration push <run> --branch <rama> [--expected-remote-head <sha>] --evidence`.
3. **MR:** invoca `devkit-mr-description-generator` con la rama, los commits, la documentación de la US, el proveedor del entorno y la trazabilidad del Work Item. Usa exactamente el fichero que genera la skill como `--description-file` en `devtools integration mr <run> --branch <rama> --title ... --description-file <fichero-generado> --evidence` (borrador; reutiliza la MR/PR existente). No redactes la descripción manualmente ni uses `devtools integration render-mr` en el flujo normal de INT.
4. **CI_MONITOR:** `devtools integration ci status --branch <rama> --sha <sha> --wait 900 --evidence`. CI verde lleva a `INT.MERGE`, nunca directamente a `INT.READY`; CI fallida lleva a `INT.CI_REPAIR`.
5. **CI_REPAIR:** `devtools integration ci failures ...` clasifica cada job. `transient`: un único retry y volver a monitorizar el mismo SHA. `product_code`: hipótesis, cambio, gates locales, commit atómico, push, `repair record` y verificación de reparación; después se vuelve a `CI_MONITOR` contra el SHA nuevo. El presupuesto predeterminado es de cuatro ciclos de reparación. Resto de categorías: BLOCKED y escalar.
6. **Verificación de reparación:** `devtools integration repair status <run> --check-no-relaxation --base <sha> --evidence`. Solo tras pasarla se vuelve a CI; arreglar código sin un nuevo commit/push y un CI verde no completa INT.
7. **MERGE:** tras confirmar CI verde, pregunta por chat si autoriza fusionar la MR/PR, indicando número, destino y SHA exacto. Si responde que no, no ejecutes el merge y deja el run esperando en `INT.MERGE`. Si responde que sí, ejecuta `devtools integration merge <run> --branch <rama> --target <destino> --approved-sha <sha> --user-approved --evidence`. El comando reconsulta la MR/PR y CI del mismo SHA, fusiona y vuelve a leer el estado remoto; no des por integrado solo por HTTP exitoso. El mismo comando mueve la US de `IN-PROGRESS` a `TESTING` en GitLab y lo registra en el run; si GitLab falla, el merge sigue válido y `INT.MERGE` no se cierra hasta ejecutar `devtools backlog testing <US> --run-id <run>`.
8. Tras cada step: `devtools run checkpoint <run> --result result.json` y devuelve al orquestador el
   `StepResult` y las evidencias. No redactes un resumen conversacional propio: el orquestador es el
   único reportero del chat y emitirá un único mensaje delta con resultado, decisiones, bloqueos y
   siguiente step nuevos, sin repetir contexto ya comunicado. Marca las operaciones largas para
   que el orquestador las anticipe al usuario.

## Expected outputs

- Commits, push y MR registrados en `external-actions.jsonl`; `repair-journal.json` si hubo reparación.
- Run en `INT.READY` solo tras CI verde para el SHA fusionado y confirmación remota de MR/PR integrada; o bloqueado/esperando en `INT.MERGE` con causa.
- Al llegar a `INT.READY`, resume commits, push, MR/PR, CI del SHA y resultado de merge y el run queda completado. Si la QA se difirió, recuerda a la persona que queda deuda de QA pendiente para el lote. Autopilot no sustituye ninguna autorización.

## Validation

- [ ] Ningún commit, push ni MR duplicado al reanudar.
- [ ] Si hubo QA, el código integrado es el probado: `devtools integration commit run` falla con informe obsoleto si el código cambió tras la QA.
- [ ] Cada reparación de producto produce commit y push, y vuelve a monitorizar CI para el SHA actualizado.
- [ ] La descripción de la MR la genera `devkit-mr-description-generator`; si el proveedor es GitLab y hay trazabilidad, incluye `Work item: [<proyecto>#<IID>](<URL>)` y `Related to #<IID>`.
- [ ] La MR/PR solo se fusiona tras el sí explícito del usuario y CI verde para el SHA aprobado.
- [ ] INT solo se da por listo tras comprobar por API que la MR/PR figura como fusionada.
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
