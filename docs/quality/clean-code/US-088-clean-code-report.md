# Clean Code Review - US-088

| Campo | Valor |
|---|---|
| Rama | `feature/runtime-safe-branch-rebind` |
| Scope | `working-tree` del run frente a `ffc85355ce05dcd60c129ab9d3f4c56a9169051e` |
| Fecha | `2026-12-07` |
| Lenguaje | `Python` |
| Ficheros analizados | `80` |
| Hallazgos abiertos | `51` |

## Politica de clasificacion aplicada (obligatoria)

- `NEW`: problema creado en lineas nuevas/modificadas en esta rama.
- `TOUCHED`: problema preexistente en simbolo tocado por la rama.
- `LEGACY`: problema heredado fuera del cambio efectivo.
- Los 51 hallazgos de este informe ya existían en el baseline del run y su métrica no ha empeorado.
- Este informe cubre el diff del run, no certifica el historial previo completo de la rama.

## Resumen por origen (obligatorio)

| Origin | Count | HIGH | MEDIUM | LOW |
|---|---:|---:|---:|---:|
| NEW | 0 | 0 | 0 | 0 |
| TOUCHED | 51 | 20 | 31 | 0 |
| LEGACY | 0 | 0 | 0 | 0 |
| TOTAL | 51 | 20 | 31 | 0 |

## Resumen ejecutivo

| Severidad | Count | Simbolos / areas afectadas |
|---|---:|---|
| HIGH | 20 | Longitud de funciones previamente existentes |
| MEDIUM | 31 | Parámetros, anidamiento y valores literales existentes |
| LOW | 0 | n/a |

El gate del run pasa sin bloqueantes ni decisiones pendientes. Se compararon AST y diff: 33 archivos
sin cambio de AST, 16 con cambios solo en imports y 31 con otros cambios. La base `origin/develop`
incluye trabajo anterior al run: el análisis automático de esa comparación detectó 743 alertas en
125 archivos Python; ese historial no ha recibido una auditoría semántica completa en este informe.

## Hallazgos NEW (obligatorio)

- Ninguno en el diff del run.

## Hallazgos TOUCHED (obligatorio)

### F-151e71e8ff - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/build/lib/devtools/commands/list_cmd.py` |
| Linea | `64` |
| Simbolo | `_scan_skills` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_skills excede 20 líneas (32) |
| Evidencia tecnica ampliada | Baseline `32` → actual `32`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-d8587a53a3 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/build/lib/devtools/commands/list_cmd.py` |
| Linea | `64` |
| Simbolo | `_scan_skills` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_skills usa números mágicos: 70 |
| Evidencia tecnica ampliada | Baseline `1` → actual `1`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-119e5d0213 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/build/lib/devtools/commands/list_cmd.py` |
| Linea | `98` |
| Simbolo | `_scan_agents` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_agents usa números mágicos: 70 |
| Evidencia tecnica ampliada | Baseline `1` → actual `1`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-819877b851 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/build/lib/devtools/commands/list_cmd.py` |
| Linea | `98` |
| Simbolo | `_scan_agents` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_agents excede 20 líneas (32) |
| Evidencia tecnica ampliada | Baseline `32` → actual `32`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-0363def53f - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/build/lib/devtools/commands/list_cmd.py` |
| Linea | `132` |
| Simbolo | `_scan_instructions` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_instructions excede 20 líneas (32) |
| Evidencia tecnica ampliada | Baseline `32` → actual `32`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-78486d61bc - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/build/lib/devtools/commands/list_cmd.py` |
| Linea | `132` |
| Simbolo | `_scan_instructions` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_instructions usa números mágicos: 70 |
| Evidencia tecnica ampliada | Baseline `1` → actual `1`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-326b2261d1 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/build/lib/devtools/commands/scaffold.py` |
| Linea | `40` |
| Simbolo | `_scaffold_artifact` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scaffold_artifact excede 20 líneas (84) |
| Evidencia tecnica ampliada | Baseline `90` → actual `84`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-9b8cc63f24 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-095` |
| Fichero | `cli-tools/build/lib/devtools/commands/scaffold.py` |
| Linea | `40` |
| Simbolo | `_scaffold_artifact` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scaffold_artifact anida 4 niveles (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | El anidamiento dificulta seguir las condiciones. |
| Recomendacion | Evaluar guard clauses o extracción de lógica en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-6884677ebd - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/commands/init_cmd.py` |
| Linea | `280` |
| Simbolo | `plan_validate` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función plan_validate usa números mágicos: 5 |
| Evidencia tecnica ampliada | Baseline `1` → actual `1`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-83c8e4175a - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-007` |
| Fichero | `cli-tools/devtools/commands/init_cmd.py` |
| Linea | `280` |
| Simbolo | `plan_validate` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función plan_validate tiene 4 parámetros (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | La cantidad de parámetros incrementa el esfuerzo de comprensión. |
| Recomendacion | Evaluar un objeto de parámetros sin alterar el contrato público. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-b497cd9e72 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-007` |
| Fichero | `cli-tools/devtools/commands/init_cmd.py` |
| Linea | `316` |
| Simbolo | `plan_render` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función plan_render tiene 6 parámetros (máximo 3) |
| Evidencia tecnica ampliada | Baseline `6` → actual `6`; sin agravamiento. |
| Impacto | La cantidad de parámetros incrementa el esfuerzo de comprensión. |
| Recomendacion | Evaluar un objeto de parámetros sin alterar el contrato público. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-b94936c133 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/commands/init_cmd.py` |
| Linea | `316` |
| Simbolo | `plan_render` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función plan_render excede 20 líneas (67) |
| Evidencia tecnica ampliada | Baseline `74` → actual `67`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-22c4a24e3d - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/commands/list_cmd.py` |
| Linea | `64` |
| Simbolo | `_scan_skills` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_skills excede 20 líneas (32) |
| Evidencia tecnica ampliada | Baseline `32` → actual `32`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-9e24de3a71 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/commands/list_cmd.py` |
| Linea | `64` |
| Simbolo | `_scan_skills` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_skills usa números mágicos: 70 |
| Evidencia tecnica ampliada | Baseline `1` → actual `1`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-797f050e16 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/commands/list_cmd.py` |
| Linea | `98` |
| Simbolo | `_scan_agents` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_agents usa números mágicos: 70 |
| Evidencia tecnica ampliada | Baseline `1` → actual `1`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-e5e214f7ed - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/commands/list_cmd.py` |
| Linea | `98` |
| Simbolo | `_scan_agents` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_agents excede 20 líneas (32) |
| Evidencia tecnica ampliada | Baseline `32` → actual `32`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-1af61d4141 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/commands/list_cmd.py` |
| Linea | `132` |
| Simbolo | `_scan_instructions` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_instructions usa números mágicos: 70 |
| Evidencia tecnica ampliada | Baseline `1` → actual `1`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-35a1c6449c - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/commands/list_cmd.py` |
| Linea | `132` |
| Simbolo | `_scan_instructions` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scan_instructions excede 20 líneas (32) |
| Evidencia tecnica ampliada | Baseline `32` → actual `32`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-6a8051e5d3 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/commands/scaffold.py` |
| Linea | `40` |
| Simbolo | `_scaffold_artifact` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scaffold_artifact excede 20 líneas (84) |
| Evidencia tecnica ampliada | Baseline `90` → actual `84`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-afaf81b374 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-095` |
| Fichero | `cli-tools/devtools/commands/scaffold.py` |
| Linea | `40` |
| Simbolo | `_scaffold_artifact` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _scaffold_artifact anida 4 niveles (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | El anidamiento dificulta seguir las condiciones. |
| Recomendacion | Evaluar guard clauses o extracción de lógica en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-8675f10bf6 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/cardexec.py` |
| Linea | `234` |
| Simbolo | `run` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función run excede 20 líneas (39) |
| Evidencia tecnica ampliada | Baseline `39` → actual `39`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-e8980340de - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-095` |
| Fichero | `cli-tools/devtools/runtime/cardexec.py` |
| Linea | `234` |
| Simbolo | `run` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función run anida 5 niveles (máximo 3) |
| Evidencia tecnica ampliada | Baseline `5` → actual `5`; sin agravamiento. |
| Impacto | El anidamiento dificulta seguir las condiciones. |
| Recomendacion | Evaluar guard clauses o extracción de lógica en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-cb3c66a7f1 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/cardexec.py` |
| Linea | `448` |
| Simbolo | `render_markdown` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función render_markdown excede 20 líneas (30) |
| Evidencia tecnica ampliada | Baseline `30` → actual `30`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-bbe9a0cfc7 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/runtime/devicerunner.py` |
| Linea | `27` |
| Simbolo | `subprocess_exec` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función subprocess_exec usa números mágicos: 124, 127 |
| Evidencia tecnica ampliada | Baseline `2` → actual `2`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-a14be66e87 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-007` |
| Fichero | `cli-tools/devtools/runtime/github_api.py` |
| Linea | `83` |
| Simbolo | `redirect_request` |
| Origin | `TOUCHED` |
| InChangedLines | `yes` |
| InChangedSymbol | `yes` |
| Evidencia | función redirect_request tiene 6 parámetros (máximo 3) |
| Evidencia tecnica ampliada | Baseline `6` → actual `6`; sin agravamiento. |
| Impacto | La cantidad de parámetros incrementa el esfuerzo de comprensión. |
| Recomendacion | Evaluar un objeto de parámetros sin alterar el contrato público. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-5eaaf3c591 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-007` |
| Fichero | `cli-tools/devtools/runtime/github_api.py` |
| Linea | `90` |
| Simbolo | `urllib_http` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función urllib_http tiene 4 parámetros (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | La cantidad de parámetros incrementa el esfuerzo de comprensión. |
| Recomendacion | Evaluar un objeto de parámetros sin alterar el contrato público. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-c93aa848d6 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/runtime/github_api.py` |
| Linea | `90` |
| Simbolo | `urllib_http` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función urllib_http usa números mágicos: 20, 2000000 |
| Evidencia tecnica ampliada | Baseline `2` → actual `2`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-68a94860c2 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-007` |
| Fichero | `cli-tools/devtools/runtime/gitlab_api.py` |
| Linea | `29` |
| Simbolo | `urllib_http` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función urllib_http tiene 4 parámetros (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | La cantidad de parámetros incrementa el esfuerzo de comprensión. |
| Recomendacion | Evaluar un objeto de parámetros sin alterar el contrato público. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-57323307d1 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/runtime/gitlab_api.py` |
| Linea | `165` |
| Simbolo | `protection` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función protection usa números mágicos: 200, 404 |
| Evidencia tecnica ampliada | Baseline `2` → actual `2`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-67d8b841d6 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/models.py` |
| Linea | `115` |
| Simbolo | `parse` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función parse excede 20 líneas (59) |
| Evidencia tecnica ampliada | Baseline `59` → actual `59`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-929ad495a2 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/runtime/observability.py` |
| Linea | `63` |
| Simbolo | `compute_metrics` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función compute_metrics usa números mágicos: 0.0, 3 |
| Evidencia tecnica ampliada | Baseline `2` → actual `2`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-94c1f62091 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/observability.py` |
| Linea | `63` |
| Simbolo | `compute_metrics` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función compute_metrics excede 20 líneas (46) |
| Evidencia tecnica ampliada | Baseline `46` → actual `46`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-00c186866f - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/plan.py` |
| Linea | `99` |
| Simbolo | `validate_plan` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función validate_plan excede 20 líneas (109) |
| Evidencia tecnica ampliada | Baseline `110` → actual `109`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-4f0e2f9187 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-007` |
| Fichero | `cli-tools/devtools/runtime/plan.py` |
| Linea | `99` |
| Simbolo | `validate_plan` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función validate_plan tiene 4 parámetros (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | La cantidad de parámetros incrementa el esfuerzo de comprensión. |
| Recomendacion | Evaluar un objeto de parámetros sin alterar el contrato público. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-d422c40405 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-095` |
| Fichero | `cli-tools/devtools/runtime/plan.py` |
| Linea | `99` |
| Simbolo | `validate_plan` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función validate_plan anida 4 niveles (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | El anidamiento dificulta seguir las condiciones. |
| Recomendacion | Evaluar guard clauses o extracción de lógica en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-d776ff8a31 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/qa.py` |
| Linea | `538` |
| Simbolo | `pending_cases` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función pending_cases excede 20 líneas (33) |
| Evidencia tecnica ampliada | Baseline `33` → actual `33`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-e9d737d2ae - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-095` |
| Fichero | `cli-tools/devtools/runtime/qa.py` |
| Linea | `538` |
| Simbolo | `pending_cases` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función pending_cases anida 5 niveles (máximo 3) |
| Evidencia tecnica ampliada | Baseline `5` → actual `5`; sin agravamiento. |
| Impacto | El anidamiento dificulta seguir las condiciones. |
| Recomendacion | Evaluar guard clauses o extracción de lógica en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-88edf550f1 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/qualityhistory.py` |
| Linea | `150` |
| Simbolo | `_markdown` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _markdown excede 20 líneas (35) |
| Evidencia tecnica ampliada | Baseline `35` → actual `35`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-3708f00b10 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-095` |
| Fichero | `cli-tools/devtools/runtime/service.py` |
| Linea | `440` |
| Simbolo | `checkpoint` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función checkpoint anida 4 niveles (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | El anidamiento dificulta seguir las condiciones. |
| Recomendacion | Evaluar guard clauses o extracción de lógica en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-9f60f89d33 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/service.py` |
| Linea | `440` |
| Simbolo | `checkpoint` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función checkpoint excede 20 líneas (59) |
| Evidencia tecnica ampliada | Baseline `59` → actual `59`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-74348550c9 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/runtime/skillsource.py` |
| Linea | `76` |
| Simbolo | `_http_json` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _http_json usa números mágicos: 403, 429, 8000000 |
| Evidencia tecnica ampliada | Baseline `3` → actual `3`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-1b8d64a979 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/staticcheck.py` |
| Linea | `152` |
| Simbolo | `_python_clean_code` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _python_clean_code excede 20 líneas (29) |
| Evidencia tecnica ampliada | Baseline `29` → actual `29`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-567b8ceec4 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/runtime/staticcheck.py` |
| Linea | `152` |
| Simbolo | `_python_clean_code` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _python_clean_code usa números mágicos: 5 |
| Evidencia tecnica ampliada | Baseline `1` → actual `1`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-74ca283569 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-007` |
| Fichero | `cli-tools/devtools/runtime/staticcheck.py` |
| Linea | `152` |
| Simbolo | `_python_clean_code` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _python_clean_code tiene 4 parámetros (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | La cantidad de parámetros incrementa el esfuerzo de comprensión. |
| Recomendacion | Evaluar un objeto de parámetros sin alterar el contrato público. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-6dbb144521 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-007` |
| Fichero | `cli-tools/devtools/runtime/staticcheck.py` |
| Linea | `433` |
| Simbolo | `analyze_base_report` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función analyze_base_report tiene 4 parámetros (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | La cantidad de parámetros incrementa el esfuerzo de comprensión. |
| Recomendacion | Evaluar un objeto de parámetros sin alterar el contrato público. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-900724d619 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/store.py` |
| Linea | `115` |
| Simbolo | `lock` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función lock excede 20 líneas (22) |
| Evidencia tecnica ampliada | Baseline `25` → actual `22`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-9dea488a50 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-095` |
| Fichero | `cli-tools/devtools/runtime/store.py` |
| Linea | `115` |
| Simbolo | `lock` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función lock anida 4 niveles (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | El anidamiento dificulta seguir las condiciones. |
| Recomendacion | Evaluar guard clauses o extracción de lógica en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-a313083a48 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-010` |
| Fichero | `cli-tools/devtools/runtime/store.py` |
| Linea | `115` |
| Simbolo | `lock` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función lock usa números mágicos: 0.05 |
| Evidencia tecnica ampliada | Baseline `1` → actual `1`; sin agravamiento. |
| Impacto | Los valores literales pueden ocultar su intención. |
| Recomendacion | Valorar constantes con nombre para los valores específicos del dominio. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-00ffa46f14 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-007` |
| Fichero | `cli-tools/devtools/runtime/testcards.py` |
| Linea | `131` |
| Simbolo | `_check_card` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _check_card tiene 5 parámetros (máximo 3) |
| Evidencia tecnica ampliada | Baseline `5` → actual `5`; sin agravamiento. |
| Impacto | La cantidad de parámetros incrementa el esfuerzo de comprensión. |
| Recomendacion | Evaluar un objeto de parámetros sin alterar el contrato público. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-365c8d1929 - MEDIUM

| Campo | Valor |
|---|---|
| Severity | `MEDIUM` |
| Rule | `CC-PY-095` |
| Fichero | `cli-tools/devtools/runtime/testcards.py` |
| Linea | `131` |
| Simbolo | `_check_card` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _check_card anida 4 niveles (máximo 3) |
| Evidencia tecnica ampliada | Baseline `4` → actual `4`; sin agravamiento. |
| Impacto | El anidamiento dificulta seguir las condiciones. |
| Recomendacion | Evaluar guard clauses o extracción de lógica en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

### F-7135f927c8 - HIGH

| Campo | Valor |
|---|---|
| Severity | `HIGH` |
| Rule | `CC-PY-002` |
| Fichero | `cli-tools/devtools/runtime/testcards.py` |
| Linea | `131` |
| Simbolo | `_check_card` |
| Origin | `TOUCHED` |
| InChangedLines | `no` |
| InChangedSymbol | `yes` |
| Evidencia | función _check_card excede 20 líneas (65) |
| Evidencia tecnica ampliada | Baseline `66` → actual `65`; sin agravamiento. |
| Impacto | La longitud dificulta comprender y modificar el símbolo. |
| Recomendacion | Evaluar una extracción de responsabilidades en una tarea de deuda. |
| Referencias | Catálogo Python de `devkit-clean-code-guardian`. |

## Hallazgos LEGACY (obligatorio)

- Ninguno adicional fuera de los símbolos tocados en el alcance del run.

## Quality Gate separado (obligatorio)

### Merge Gate (solo NEW + TOUCHED)

| Gate | Estado | Detalle |
|---|---|---|
| NEW HIGH | PASS | 0 |
| NEW MEDIUM | PASS | 0 |
| TOUCHED HIGH | PASS | 20 previos sin agravamiento |
| TOUCHED LOW/MEDIUM | PASS | 31 previos sin agravamiento |

**Veredicto Merge Gate:** PASS para el diff del run, no para el historial previo sin revisar.

### Legacy Gate (solo LEGACY)

| Gate | Estado | Detalle |
|---|---|---|
| LEGACY HIGH | PASS | Sin hallazgos adicionales en el alcance definido. |

**Veredicto Legacy Gate:** no bloquea por si solo.

## Baseline legacy y excepciones aprobadas (obligatorio en runs)

Los 51 identificadores y sus métricas de baseline están detallados arriba. No hay excepciones
de calidad aprobadas para estos hallazgos; permanecen abiertos como deuda no agravada.

## Plan de remediacion priorizado (obligatorio)

| Prioridad | Hallazgo | Fichero | Esfuerzo estimado |
|---|---|---|---|
| P2 | 51 hallazgos preexistentes sin agravamiento | Ver detalle | n/a |

## Decision final recomendada

- Estado de rama: `NO MERGE` hasta completar QA/INT y la revisión del historial previo de la rama.
- Condiciones de cierre: gates del run vigentes y revisión de la comparación contra `origin/develop`.
- Deuda LEGACY: tratar los hallazgos sin agravamiento en una tarea independiente.

## Trazabilidad

- Base del run: `ffc85355ce05dcd60c129ab9d3f4c56a9169051e`; historial append-only: `.devkit/runs/us-088-20261207-fca4ec/artifacts/quality/clean_code-iterations.md`.
- Gate y datos: `.devkit/runs/us-088-20261207-fca4ec/artifacts/gates/clean_code-findings.json`.
