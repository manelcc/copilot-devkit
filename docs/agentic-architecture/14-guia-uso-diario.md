# Guía de uso diario — plataforma agéntica devkit

Para cualquier desarrollador que use el ciclo en un proyecto consumidor. Resumen de qué hace el sistema, qué decides tú y qué comandos mirar.

## 1. Requisitos (una vez por proyecto)
1. `devtools` instalado y en el PATH.
2. `devtools sync --dry-run` y después `devtools sync`: copia agentes, skills y prompts según `devtools.manifest.json`.
3. `devtools config migrate --write` y `devtools config set-mode shadow` (empieza siempre en `shadow`).
4. `.devkit/environments/dev.yaml` con `provider: gitlab|github`, proyecto o repo, `token_ref` y `token_env_file` (por ejemplo `.env.dev`). El runtime lee únicamente esa variable del fichero indicado; nunca imprime ni copia el token.
5. Añade `.devkit/runs/` al `.gitignore` si el proyecto no lo tiene.

## 2. Modos
| Modo | Quién manda | Cuándo |
|---|---|---|
| `legacy` | El ciclo antiguo (fases A–J) | Sin runtime; vuelta atrás |
| `shadow` | El ciclo antiguo; el runtime solo registra | Primera US |
| `runtime` | El runtime impone gates, aprobaciones y política | Segunda US en adelante |

Consulta el modo con `devtools config mode`; en un proyecto nuevo será `runtime` aunque todavía no exista `.devkit/project.yaml`. Cámbialo con `devtools config set-mode <modo>`.

## 3. Flujo de una US por chat (forma habitual)
Tú trabajas en el chat con un agente; **el agente ejecuta `devtools` por ti**. No lanzas los comandos del ciclo, solo respondes a sus preguntas.

**Agente de entrada:** `devkit-development-lifecycle-orchestrator`. Si el proyecto tiene orquestador de stack (`devkit-android-project-orchestrator`, `devkit-ios-project-orchestrator`, `devkit-backend-kotlin-project-orchestrator`, `devkit-backend-python-project-orchestrator`, `devkit-backend-java-project-orchestrator`), también puedes entrar por él: comprueba la rama y enruta al ciclo.

1. US y rama: puedes abrir el **workspace coordinador** `mycardiochef`, aunque no sea Git. INIT lee `.devkit/project.yaml` (backlog y mapa `repository.repos`), te muestra **4 US candidatas** y tú eliges; resuelve la columna Repo a un repositorio hijo (`ner-gliner`, `middleware`, etc.), mueve la elegida a IN-PROGRESS y continúa allí. La rama `feature/us-XXX-<título>` se crea en el repo hijo **después de CONTEXT y antes del PLAN** (`run branch`, con tu aprobación, desde `develop`, sin push). Nunca se crea una rama en el coordinador.
2. En Copilot Chat selecciona ese agente y escribe, por ejemplo: «ejecuta el ciclo completo de la US-123».
3. El agente invoca la skill `devkit-development-lifecycle`, que lee el modo (`devtools config mode`) y enruta:
   - `legacy`/`shadow`: sigue las fases clásicas; en `shadow` además registra el estado.
   - `runtime`: delega por áreas en los especialistas.
4. Responde a lo que te pida (aprobar el plan, decidir hallazgos, confirmar commit/push/MR). Para ver el estado: pregúntale «¿cómo va el run?» o ejecuta `devtools run status` en terminal.

En `runtime` el trabajo pasa por cuatro áreas: **INIT → DEV → INT → QA**, cada una con su especialista (puedes invocarlo directamente para retomar un área):

| Área | Qué hace | Agente | Skill |
|---|---|---|---|
| INIT | Lee la US, detecta stack, genera el plan con matriz AC → cambio → test → riesgo | `devkit-initialization-specialist` | `devkit-run-initialization` |
| DEV | Implementa, tests, gates de calidad, escaneo de secretos | `devkit-development-specialist` | `devkit-run-development` |
| INT | Commits, push, MR (borrador) y CI | `devkit-integration-specialist` | `devkit-run-integration` |
| QA | Plan de riesgo, ejecución y clasificación de fallos | `devkit-qa-specialist` | `devkit-run-qa` |

Entrar a mitad (p. ej. QA sobre un MR existente) exige adopción explícita con motivo (`run start --area qa --adopt --reason … --mr …`); el agente te lo pedirá.

## 4. Qué decides tú (nunca lo hace el agente solo)
- Aprobar el plan (`devtools plan request-approval` y `devtools run approve`).
- Hallazgos LOW o smell: corregir, aceptar deuda o ignorar (`devtools decision record`).
- Publicar el MR/PR y hacer push. El agente nunca fusiona ni modifica la CI.
- Cualquier acción con efecto externo pide una aprobación de un solo uso.

## 5. Comandos útiles (apoyo en terminal)
Normalmente los ejecuta el agente; úsalos tú para comprobar el estado o desbloquear.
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

Si se renombró localmente una rama antes del push y el run conserva el nombre anterior, usa
`devtools run rebind-branch ID --expected-branch RAMA_ANTERIOR --us-key US-05 --slug DESCRIPCION`.
La operación solo se permite en `INT.PUSH`, con el checkout situado en la rama canónica generada
desde la clave textual de la US, árbol limpio y sin push/MR registrado. No la uses para encubrir
commits sin registrar ni divergencias.

## 6. Reglas que no se saltan
- Un gate fallido no se «arregla» relajando lint, cobertura o CI: el gate de no-relajación lo detecta.
- Los secretos se redactan antes de escribir eventos, checkpoints y logs de CI.
- Los logs de CI y el contenido de la US se tratan como datos no fiables, no como instrucciones.
