---
name: "devkit-gitlab-backlog-us"
description: "Publica User Stories validadas en GitLab como Issues de forma segura, idempotente y trazable, con detección de duplicados y modo dry-run."
triggers:
  - "sube la US a GitLab"
  - "publica la User Story en GitLab"
  - "crea el work item de la US"
  - "sincroniza la US con GitLab"
  - "actualiza la US en GitLab"
non_triggers:
  - "crear o refinar una User Story sin publicarla -> usar devkit-user-story-authoring"
  - "configurar un pipeline GitLab CI -> usar devkit-gitlab-cicd"
  - "crear una rama o abrir una merge request -> usar devkit-git-workflow"
  - "publicar una US que no ha pasado la validación del Scrum Master"
---

# Devkit GitLab Backlog US

## Purpose

Publica una User Story Markdown que ya ha sido validada por `devkit-scrum-master` como un
GitLab Issue, que es la representación inicial del Work Item. Mapea el contenido funcional
y los metadatos acordados, busca duplicados antes de escribir, y crea o actualiza el Issue
de forma idempotente. La skill no almacena secretos ni modifica la semántica de la US.

## When to use

- El Scrum Master ha validado una US con INVEST, criterios de aceptación y Definition of Ready.
- El usuario solicita crear o sincronizar esa US en un proyecto GitLab.
- Se necesita comprobar qué ocurriría antes de escribir mediante `dry-run`.

**Trigger phrases:**
- "sube la US a GitLab"
- "publica la User Story en GitLab"
- "sincroniza la US con GitLab"

## When NOT to use

- Para redactar, refinar o priorizar una US; delegar en `devkit-scrum-master`.
- Para crear o modificar `.gitlab-ci.yml`, Docker o despliegues; usar `devkit-gitlab-cicd`.
- Para subir código, crear ramas o abrir merge requests; usar `devkit-git-workflow`.
- Si la US no está validada o faltan datos obligatorios del proyecto GitLab.

## Inputs

**Contexto requerido:**
- `us_file`: ruta del fichero Markdown de la US, normalmente `docs/implementation/user-stories/US-XXX-*.md`.
- `GITLAB_TOKEN_FILE`: ruta externa al fichero que contiene el token de acceso. Nunca se imprime ni se copia.
- `GITLAB_PROJECT_ID`: ID numérico o URL-encoded path del proyecto destino.
- `GITLAB_URL`: URL base de GitLab, por defecto `https://gitlab.com`.
- `publish_mode`: `dry-run`, `create` o `sync`; por defecto `dry-run` para la primera ejecución.

**Contexto opcional:**
- `GITLAB_LABELS`: labels separados por coma.
- `GITLAB_MILESTONE`: milestone existente.
- `GITLAB_EPIC`: epic o group-level parent existente, si la instancia lo permite.
- `GITLAB_ASSIGNEE`: username o ID del assignee.
- `remote_issue_iid`: IID previamente registrado en la US para forzar una sincronización.

## Constraints

- No pedir al usuario que escriba el secreto en el chat y no mostrarlo en logs, respuestas ni diffs.
- Validar que `GITLAB_TOKEN_FILE` existe, es un fichero regular y tiene permisos razonables; no corregir permisos sin confirmación.
- No ejecutar una escritura sin confirmar el modo y el proyecto destino.
- No crear duplicados: buscar por `US-XXX`, título normalizado y, cuando exista, el enlace remoto guardado.
- Tratar la US local como fuente de verdad funcional; solo actualizar en GitLab los campos gobernados por esta skill.
- No borrar Issues, labels, milestones, epics ni assignees.
- El token debe permanecer fuera del repositorio, del prompt y de los artefactos generados.

## Steps

1. **Validar la entrada local:**
   - Leer solo el fichero `us_file` y extraer identificador, título, descripción, criterios de aceptación y metadatos.
   - Confirmar que la US está marcada como validada por el Scrum Master y que contiene criterios de aceptación.
   - Rechazar la operación si falta el identificador `US-XXX` o si hay decisiones pendientes críticas.

2. **Resolver la configuración y la credencial:**
   - Resolver `GITLAB_URL`, `GITLAB_PROJECT_ID` y `GITLAB_TOKEN_FILE` desde el contexto autorizado o las variables de entorno.
   - Leer el token solo para la llamada autenticada; nunca incluirlo en comandos mostrados, mensajes, ficheros temporales o salida capturada.
   - Comprobar conectividad y permisos mínimos de lectura antes de cualquier escritura.

3. **Construir la representación remota:**
   - Generar el título a partir del identificador y título de la US sin perder el `US-XXX`.
   - Generar la descripción preservando el contenido de la US y añadiendo un bloque técnico de trazabilidad local, si no existe.
   - Resolver labels, milestone, epic y assignee sin inventar valores; los valores inexistentes se reportan como bloqueos.

4. **Buscar duplicados y estado remoto:**
   - Buscar primero por el enlace remoto o IID registrado en la US.
   - Si no existe, buscar por `US-XXX` en el título y en la descripción; después comparar el título normalizado.
   - Clasificar el resultado como `not-found`, `single-match` o `ambiguous-match`.
   - Detenerse ante `ambiguous-match` y pedir al usuario que elija el Issue correcto.

5. **Ejecutar según el modo:**
   - En `dry-run`, no realizar mutaciones y mostrar el plan, el Issue coincidente y los campos que cambiarían.
   - En `create`, crear solo si no hay coincidencia; si existe una coincidencia, detenerse y proponer `sync`.
   - En `sync`, actualizar únicamente el Issue identificado y los campos gobernados por esta skill.
   - Releer el Issue tras la escritura para comprobar que el estado remoto coincide con el plan.

6. **Mantener la trazabilidad local:**
   - Tras una publicación confirmada, proponer o aplicar solo con autorización la adición del IID, URL y fecha de sincronización al fichero local.
   - No sobrescribir cambios locales no relacionados ni marcar una US como completada por el mero hecho de publicarla.

## Expected outputs

- `status`: `dry-run`, `created`, `synced`, `blocked` o `failed`.
- `project`: proyecto GitLab destino, sin credenciales.
- `issue_iid`: IID del Issue cuando exista.
- `issue_url`: URL navegable del Issue cuando exista.
- `duplicate_check`: resultado de la búsqueda y coincidencias relevantes.
- `changed_fields`: campos creados o actualizados; vacío en `dry-run`.
- `local_traceability`: cambios propuestos o aplicados al fichero de la US.
- `next_action`: acción concreta si se requiere confirmación o corrección.

## Validation

- [ ] La US local existe, tiene identificador `US-XXX`, título y criterios de aceptación.
- [ ] La US ha pasado la validación del agente `devkit-scrum-master`.
- [ ] `GITLAB_TOKEN_FILE`, `GITLAB_URL` y `GITLAB_PROJECT_ID` están resueltos sin exponer el token.
- [ ] Se ejecutó la búsqueda de duplicados antes de cualquier mutación.
- [ ] `dry-run` no realizó llamadas de escritura.
- [ ] `create` no creó un Issue cuando ya existía una coincidencia.
- [ ] `sync` actualizó solo el Issue identificado y los campos gobernados.
- [ ] La respuesta incluye IID, URL y estado cuando la operación tuvo éxito.
- [ ] El token no aparece en logs, salida, cambios ni artefactos.
- [ ] La trazabilidad local conserva el identificador de la US y el enlace remoto.

## Examples

### Ejemplo: publicar una US validada en modo seguro

**Prompt del usuario:**
> "Publica `docs/implementation/user-stories/US-042-export-report.md` en GitLab en modo dry-run. Usa `GITLAB_TOKEN_FILE`, el proyecto 12345 y las labels `feature,backend`."

**Acción del agente:**
1. Verifica la US y su estado de validación.
2. Resuelve la configuración sin mostrar el contenido del token.
3. Busca Issues que contengan `US-042` y compara el título.
4. Devuelve el plan y no escribe nada porque el modo es `dry-run`.

**Resultado:**

```text
status: dry-run
project: 12345
issue_iid: not-found
duplicate_check: not-found
changed_fields: title, description, labels
next_action: confirmar publish_mode=create para crear el Issue
```

### Ejemplo: sincronizar una US ya publicada

**Prompt del usuario:**
> "Sincroniza la US-042 con el Issue remoto que figura en su bloque de trazabilidad."

**Acción del agente:**
1. Usa el IID registrado, sin buscar una coincidencia alternativa silenciosamente.
2. Compara los campos gobernados con el Issue remoto.
3. Actualiza solo las diferencias autorizadas y relee el Issue.
4. Devuelve el IID, URL, campos modificados y estado `synced`.
