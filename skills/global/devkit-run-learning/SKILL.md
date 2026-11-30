---
name: "devkit-run-learning"
description: "Recorre los steps de LEARN de un run agéntico: detecta conocimiento reutilizable en el cambio, lo clasifica (doc, ADR, skill de proyecto o de plataforma), sincroniza la documentación y propone skills con aprobación humana."
triggers:
  - "consolida el conocimiento del run"
  - "actualiza la documentación del run"
  - "propón una skill a partir del cambio"
non_triggers:
  - "implementa el run"
  - "abre la MR del run"
  - "proyecto en modo legacy"
---

# Devkit Run Learning

## Purpose

Ejecuta el área LEARN del runtime, obligatoria (siempre se atraviesa) y situada entre QA e INT; lo opcional es el producto (docs, skills). Convierte lo que el código de la US ha
generado (algoritmos, procesos, integraciones, contratos, decisiones, workarounds) en conocimiento persistente:
documentación actualizada y skills propuestas (la «neurona» que futuros agentes reutilizan), a nivel de proyecto o de
plataforma. No cambia código productivo. Cada gate produce evidencia con `--evidence` que `devtools run checkpoint` valida.

## When to use

- `QA.READY` (o `DEV.READY` con QA diferida) y el cambio introduce lógica, contratos o decisiones con valor más allá de la US.
- Se pide actualizar la documentación derivada del código o valorar una skill.
- Entrada: `devtools run request-area-approval <run>` en `QA.READY` (o con `--skip-qa` en `DEV.READY`) lleva siempre a `LEARN.HARVEST`. Sin candidatos: `no_candidates` y se continúa a INT. `--learn` está obsoleto (no-op).

**Trigger phrases:**
- "consolida el conocimiento del run"
- "actualiza la documentación del run"
- "propón una skill a partir del cambio"

## When NOT to use

- Cambios triviales sin conocimiento nuevo: atraviesa LEARN con listas vacías; no saltes directamente a INT.
- Implementar o integrar → `devkit-run-development` y `devkit-run-integration`.
- En proyectos con `lifecycle.mode: legacy`.

## Inputs

**Contexto requerido:**
- `run_id`, worktree del run con el diff final y el plan aprobado (sección de impacto documental).
- Fuente documental de `documentation` en `.devkit/project.yaml`.

**Contexto opcional:**
- `knowledge.min_confidence` en `.devkit/project.yaml` (por defecto 0.7).
- Informe de QA y hallazgos de calidad del run.

## Steps

**Run multirrepositorio:** si el estado contiene `repositories`, trabaja desde el coordinador y sigue esta vía en vez de los comandos `devtools learn` monorrepo:

1. En `LEARN.HARVEST`, consulta `devtools multirepo signals <run> --repo <id> --project-dir <coordinador>` y redacta una lista JSON de candidatos para cada repo, usando únicamente archivos cambiados de ese repo. Ejecuta `devtools multirepo gate <run> knowledge_candidates --repo <id> --input <candidatos.json> --project-dir <coordinador>` para cada uno; `[]` es válido.
2. En `LEARN.CLASSIFY`, genera una clasificación JSON por repo con el formato del paso monorrepo y ejecuta el gate `knowledge_classification` con `--repo` y `--input`.
3. En `LEARN.DOC_SYNC`, ejecuta `docs_synced` por repo. Las docs locales deben estar ya incluidas en el plan y en el diff validado por DEV/QA; los parches de wiki van en `.devkit/runs/<run>/repositories/<id>/knowledge/docs-patch/`.
4. En `LEARN.SKILL_DRAFT`, crea cada borrador en `.devkit/runs/<run>/repositories/<id>/knowledge/skill-proposals/<nombre>/` y ejecuta `skill_validated` por repo. Una `project-skill` debe estar ya en el diff planificado y coincidir con el borrador. La instalación automática y la promoción de `platform-skill` no están soportadas en multirrepo: conserva el borrador y escala la promoción tras el merge.
5. Tras cada uno de los cuatro gates, adjunta al checkpoint el JSON de `devtools multirepo aggregate <run> <gate> --project-dir <coordinador>`. Solo avanza si todos los repositorios superan el gate. Después solicita la aprobación de `LEARN.READY` para entrar en INT.

Los resultados y los borradores/parches se comprueban de nuevo antes de avanzar. Si debe cambiar un archivo ya planificado después de QA, usa `devtools run --project-dir <coordinador> rework <run> --reason <motivo>` para volver a DEV.IMPLEMENT y repetir unidades, gates y QA; el runtime conserva una copia identificada por hash de las evidencias QA anteriores. No edites los archivos de estado. Planifica y realiza los cambios documentales durante DEV. Si aparece un archivo no previsto, no modifiques el plan congelado: consulta cómo proceder sin migrar ni perder el trabajo.

**Run monorrepo:**

1. **HARVEST:** `devtools learn signals <run>` lista ficheros y pistas (dependencias, contratos, migraciones, config, CI). Redacta `candidates.json` (`{id, kind, title, summary, files}`; `kind`: algorithm, process, integration, contract, pattern, decision, workaround, config) y ejecuta `devtools learn harvest <run> --candidates candidates.json --evidence` (gate `knowledge_candidates`). Una lista vacía es válida.
2. **CLASSIFY:** una entrada por candidato en `classification.json`: `type` (`doc-update`, `new-doc`, `adr`, `project-skill`, `platform-skill`, `none`), `target` (ruta relativa, `wiki:<página>` o nombre de skill), y para skills `reuse_evidence` y `confidence`. Busca antes duplicados entre skills existentes (usa `action: extend` si amplías una). `none` exige `reason`. `devtools learn classify <run> --classification classification.json --evidence` (gate `knowledge_classification`).
3. **DOC_SYNC:** **ejecuta** cada `doc-update`/`new-doc`/`adr`: edita o crea el fichero en el worktree (entra en el mismo MR); no basta con listarlo. Para wiki remota o repo documental aparte escribe el parche en `knowledge/docs-patch/<página>.md`; la wiki no se edita sin autorización expresa. `devtools learn docs-check <run> --evidence` (gate `docs_synced`) falla si un destino comprometido no está en el diff.
4. **SKILL_DRAFT:** **ejecuta** cada skill clasificada: redáctala en `.devkit/runs/<run>/knowledge/skill-proposals/<nombre>/` con la plantilla de skills y `references/overview.md` con Mermaid (apóyate en `skill-generator`). Las `project-skill` se instalan sin pedir permiso con `devtools learn skills-install <run> --skill <n>` (copia a `.github/skills/` del worktree; la revisión humana es el MR). `devtools learn skills-check <run> --evidence` (gate `skill_validated`) valida los borradores y falla si una `project-skill` no está instalada en el diff. Las `platform-skill` quedan validadas y se empaquetan tras el merge (paso 6). Si un candidato no merece realizarse, reclasifícalo como `none` con `reason`; nunca lo dejes como «candidato pendiente».
5. **READY:** solo con todo candidato realizado o descartado (`none`). `devtools run request-area-approval <run>` y checkpoint; el siguiente área es INT.
6. **Tras el merge (platform-skill):** `devtools learn promote-hash <run> --skill <n>`, aprobación `promote_skill` por el chat y `devtools learn promote <run> --skill <n>` empaqueta la skill con su procedencia (run, US, SHA del merge). Abrir el MR en el repo DevKit lo hace una persona.
7. Tras cada step: `devtools run checkpoint <run> --result result.json` y devuelve al orquestador el `StepResult` y las evidencias; el orquestador es el único reportero del chat.

## Expected outputs

- `knowledge/knowledge-candidates.json`, `knowledge-classification.json`, `docs-patch/`, `skill-proposals/`.
- Cambios de documentación y `project-skill` en el diff del run; paquete de promoción para `platform-skill` tras el merge.
- Run en `LEARN.READY` o bloqueado con causa.

## Validation

- [ ] Todo candidato clasificado una sola vez; ninguno con secretos ni datos propietarios.
- [ ] Skills solo con reutilización probada, confianza sobre el umbral y sin duplicar una existente.
- [ ] Doc del repo en el diff y sin enlaces rotos; wiki remota solo como parche aprobado.
- [ ] Borradores conformes a la plantilla (8 secciones, triggers, non_triggers, overview con Mermaid).
- [ ] Ninguna skill de plataforma se promueve antes del merge verificado ni sin `promote_skill`.

## Examples

### Ejemplo: algoritmo de reintento reutilizable

**Prompt del usuario:**
> "consolida el conocimiento del run us-21"

**Acción del agente:**
1. Detecta en el diff un backoff con jitter y un contrato nuevo; los registra como candidatos `algorithm` y `contract`.
2. Clasifica el contrato como `doc-update` (`docs/api/pagos.md`) y el backoff como `platform-skill` (`devkit-retry-backoff`) con evidencia de reutilización en otro módulo.
3. Actualiza la doc en el worktree, redacta el borrador de skill y valida ambos; tras el merge empaqueta la skill con aprobación.
