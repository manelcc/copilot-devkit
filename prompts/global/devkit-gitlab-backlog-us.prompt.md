---
name: "devkit-gitlab-backlog-us"
description: "Publica o sincroniza una User Story validada en GitLab como Issue, con detección de duplicados y control explícito de escritura."
agent: "devkit-scrum-master"
---

# Publicar User Story en GitLab

Usa la skill `devkit-gitlab-backlog-us` cuando el usuario solicite publicar o sincronizar una
User Story validada en GitLab.

## Flujo obligatorio

1. Confirma la ruta del fichero Markdown de la US y valida que contiene `US-XXX`, título,
   descripción y criterios de aceptación.
2. Confirma que la US ha sido validada por `devkit-scrum-master` conforme a INVEST y DoR.
3. Obtén `GITLAB_TOKEN_FILE`, `GITLAB_URL` y `GITLAB_PROJECT_ID` del contexto autorizado.
4. Nunca muestres el token, su contenido, un header autenticado ni comandos que lo impriman.
5. Ejecuta detección de duplicados por IID/enlace, identificador y título antes de escribir.
6. Usa `dry-run` por defecto si el usuario no ha confirmado `create` o `sync`.
7. Devuelve estado, IID, URL, duplicados, campos modificados y siguiente acción.
8. Solo actualiza la trazabilidad local después de una escritura confirmada.

## Límites

- No redactes ni refines la US: devuelve el control a `devkit-user-story-authoring` o al Scrum Master.
- No generes `.gitlab-ci.yml`: deriva a `devkit-gitlab-cicd`.
- No guardes tokens, URLs con credenciales ni ficheros de configuración sensibles en el repositorio.
