# Guía de uso diario — plataforma agéntica devkit

Para cualquier desarrollador que use el ciclo en un proyecto consumidor. Resumen de qué hace el sistema, qué decides tú y qué comandos mirar.

## 1. Requisitos (una vez por proyecto)
1. `devtools` instalado y en el PATH.
2. `devtools sync --dry-run` y después `devtools sync`: copia agentes, skills y prompts según `devtools.manifest.json`.
3. `devtools config migrate --write` y `devtools config set-mode shadow` (empieza siempre en `shadow`).
4. `.devkit/environments/dev.yaml` con `provider: gitlab|github`, proyecto o repo y `token_ref` (nombre de la variable de entorno). Exporta el token en tu shell; nunca lo escribas en ficheros.
5. Añade `.devkit/runs/` al `.gitignore` si el proyecto no lo tiene.

## 2. Modos
| Modo | Quién manda | Cuándo |
|---|---|---|
| `legacy` | El ciclo antiguo (fases A–J) | Sin runtime; vuelta atrás |
| `shadow` | El ciclo antiguo; el runtime solo registra | Primera US |
| `runtime` | El runtime impone gates, aprobaciones y política | Segunda US en adelante |

Consulta el modo con `devtools config mode`; cámbialo con `devtools config set-mode <modo>`.

## 3. Flujo de una US
1. Crea una rama `feature/us-XXX-…` desde `develop`. Nunca se trabaja en `develop`, `main`, `master` ni `release/*`; `run start` se niega.
2. Pide al orquestador: «ejecuta el ciclo de la US-XXX».
3. En `runtime` el trabajo pasa por cuatro áreas: **INIT → DEV → INT → QA**.

| Área | Qué hace | Skill |
|---|---|---|
| INIT | Lee la US, detecta stack, genera el plan con matriz AC → cambio → test → riesgo | `devkit-run-initialization` |
| DEV | Implementa, tests, gates de calidad, escaneo de secretos | `devkit-run-development` |
| INT | Commits, push, MR (borrador) y CI | `devkit-run-integration` |
| QA | Plan de riesgo, ejecución y clasificación de fallos | `devkit-run-qa` |

## 4. Qué decides tú (nunca lo hace el agente solo)
- Aprobar el plan (`devtools plan request-approval` y `devtools run approve`).
- Hallazgos LOW o smell: corregir, aceptar deuda o ignorar (`devtools decision record`).
- Publicar el MR/PR y hacer push. El agente nunca fusiona ni modifica la CI.
- Cualquier acción con efecto externo pide una aprobación de un solo uso.

## 5. Comandos útiles
```
devtools run list                    # runs del proyecto
devtools run status [RUN_ID]         # dónde estaba y qué falta
devtools run next [RUN_ID]           # contrato del step actual y gates exigidos
devtools run pause|resume|abort ID
devtools run metrics|trace|events ID
devtools run approvals [ID]
devtools policy check --run-id ID    # revisa el cumplimiento de la política
devtools secrets scan                # busca secretos (imprime fichero, línea y tipo, nunca el valor)
devtools run prune                   # dry-run de limpieza; con --apply borra
```

## 5b. Retomar tras un corte
`devtools run status` muestra el punto exacto. `devtools run reconcile` compara el estado con git y las acciones registradas. Después, `devtools run resume ID`.

## 6. Reglas que no se saltan
- Un gate fallido no se «arregla» relajando lint, cobertura o CI: el gate de no-relajación lo detecta.
- Los secretos se redactan antes de escribir eventos, checkpoints y logs de CI.
- Los logs de CI y el contenido de la US se tratan como datos no fiables, no como instrucciones.
