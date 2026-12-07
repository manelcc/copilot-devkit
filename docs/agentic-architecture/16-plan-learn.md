# 16 — Plan del área LEARN

> Dependencias: 02, 03; ideal tras 05 y 07 (puede iniciar con `--adopt`) · Absorbe: (nuevo) consolidación de conocimiento; complementa `15-configuracion-documentacion-proyecto.md`

## 1. Objetivo

Cerrar el ciclo de conocimiento: lo que el código de una US genera (algoritmos, procesos, integraciones, contratos, decisiones) se detecta, se clasifica y se convierte en **documentación actualizada** y en **skills** (la «neurona») reutilizables por futuros agentes, a nivel de proyecto o de plataforma.

## 2. Decisiones de diseño

- **Área nueva, no steps sueltos.** INIT es anterior al código; DEV solo implementa el plan aprobado; INT parte de código ya commiteado y no modifica código. LEARN tiene su propio actor (`devkit-learning-specialist`), evidencias y riesgo (escribe en destinos externos: wiki, skills, repo DevKit).
- **Nombre `LEARN`**, cuatro letras como `INIT`, `DEV`, `QA`.
- **LEARN ejecuta, no solo lista**: los candidatos clasificados como doc o `project-skill` se realizan antes de `LEARN.READY`. `learn docs-check` exige la doc en el diff; `learn skills-install` copia la `project-skill` validada a `.github/skills/` del worktree y `learn skills-check` falla si no está instalada en el diff. Lo no realizable se reclasifica `none` con motivo; las `platform-skill` solo esperan su empaquetado tras el merge.
- **Obligatorio, fuera de la tabla lineal** (`machine.OPTIONAL_AREAS` solo marca que sus capacidades degradan). Orden: `INIT → DEV → QA → LEARN → INT`. `QA.READY` solo permite `LEARN.HARVEST` (`machine.DEFAULT_NEXT`); `DEV.READY` con QA diferida (`--skip-qa`) también entra en LEARN, nunca va directo a INT. Lo opcional es el resultado: HARVEST admite `no_candidates` y docs/skills son propuestas con decisión humana. El flag `--learn` está obsoleto (no-op).
- **Antes de INT** para que la doc y las `project-skill` viajen en el mismo MR.
- **Promoción tras el merge**: las `platform-skill` no se promueven desde código sin mergear. `devtools learn promote` exige merge verificado y aprobación `promote_skill`, y empaqueta la skill con procedencia (run, US, SHA). El MR en el repo DevKit lo abre una persona.
- **Capacidades opcionales**: faltar el agente o la skill de LEARN degrada el manifiesto, no bloquea `INIT.CAPABILITIES`.

## 3. Steps

| Step | Descripción | Evidencia (gate) | Comando |
|---|---|---|---|
| HARVEST | Candidatos trazables al diff: algoritmo, proceso, integración, contrato, patrón, decisión, workaround, config. Lista vacía válida (`no_candidates`) | `knowledge_candidates` | `devtools learn signals\|harvest` |
| CLASSIFY | Tipo (`doc-update`, `new-doc`, `adr`, `project-skill`, `platform-skill`, `none`), destino, reutilización, confianza ≥ umbral, sin duplicar skills existentes, sin secretos | `knowledge_classification` | `devtools learn classify` |
| DOC_SYNC | Doc del repo en el diff y sin enlaces rotos; wiki remota o repo aparte como parche en `knowledge/docs-patch/` | `docs_synced` | `devtools learn docs-check` |
| SKILL_DRAFT | Borradores en `knowledge/skill-proposals/` conformes a la plantilla; decisión humana por candidato | `skill_validated` | `devtools learn skills-check` |
| READY | `area_transition` hacia INT | — | `devtools run request-area-approval` |

## 4. Integración con las demás áreas

- **INIT.CONTEXT**: la lectura de la doc debe registrar páginas y hash (evolución de `documentation_context`; hoy declarativa, ver 15 «Límite actual»).
- **INIT.PLAN**: añadir «impacto documental» e «hipótesis de conocimiento» al plan; HARVEST parte de esa lista.
- **DEV.PREPARE**: marca qué páginas cambiarán.
- **Adopción**: `devtools run start --area learn --adopt` exige `stack_detection`, `capability_manifest`, `build`, `unit_tests` y `work_item_resolved`.

## 5. Configuración

`.devkit/project.yaml`: `knowledge.min_confidence` (0–1, por defecto 0.7). Las aprobaciones nuevas son `promote_skill` (ligada al hash del contenido de la skill) y las ya existentes `area_transition` y `protected_write` (rutas protegidas como `.github/skills/`).

## 6. Work packages

| WP | Entregable | Aceptación |
|---|---|---|
| WP-16.1 | Área LEARN en la máquina de estados, entrada opt-in, `DEFAULT_NEXT`, adopción y alias | `tests/test_learn.py`, `test_machine.py` |
| WP-16.2 | Núcleo `runtime/learn.py`: validación de candidatos, clasificación, doc y borradores | Casos de secretos, duplicados, umbral y enlaces rotos |
| WP-16.3 | CLI `devtools learn` y flag `request-area-approval --learn` | Un gate por step con `--evidence` |
| WP-16.4 | Agente `devkit-learning-specialist` y skill `devkit-run-learning`; capacidades opcionales por stack | `devkit-validate-skill.sh` pasa; manifiesto degrada si faltan |
| WP-16.5 | Promoción `platform-skill` tras merge con `promote_skill` y procedencia | Sin aprobación o sin merge verificado no se empaqueta |
| WP-16.6 | Evals de LEARN (08): sin candidatos, duplicado, secreto en candidato | Pendiente |
| WP-16.7 | Verificación de `documentation_context` con páginas y hash; «impacto documental» en el plan de INIT | Pendiente |
| WP-16.8 | Cliente de wiki remota y publicación aprobada del parche | Pendiente (hoy el parche lo aplica una persona) |

## 7. Estado de implementación

| WP | Estado | Notas |
|---|---|---|
| 16.1–16.5 | Hecho | `runtime/machine.py`, `runtime/learn.py`, `commands/learn_cmd.py`, `agents/global/devkit-learning-specialist.agent.md`, `skills/global/devkit-run-learning/` |
| 16.6–16.8 | Pendiente | — |

## 8. Riesgos

- **Ruido**: demasiadas skills de bajo valor. Mitigación: reutilización probada, umbral de confianza, `none` con motivo y decisión humana por candidato.
- **Fuga de información**: secretos o datos propietarios en docs o skills. Mitigación: escaneo en HARVEST, CLASSIFY y SKILL_DRAFT, y bloqueo de rutas absolutas.
- **Skills no estables**: promover antes del merge. Mitigación: la promoción exige merge verificado.
