# Troubleshooting — plataforma agéntica devkit

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| `run start` se niega | Rama protegida (`develop`, `main`, `master`, `release/*`) o `agent.enabled: false` | Usa `--pre-branch` y deja que INIT cree la rama con `run branch` (árbol limpio), o pasa a una rama feature; revisa `.devkit/project.yaml` |
| «falta la variable de entorno …» | `token_ref` apunta a una variable no exportada | `export NOMBRE=…` en tu shell; el nombre debe estar en MAYÚSCULAS |
| «GitLab/GitHub rechazó el token (HTTP 401/403)» | Token sin alcance o caducado | Genera uno con alcance `api` (GitLab) o permisos de PR y Actions (GitHub) |
| «limitó las peticiones» (429) | Rate limit | Espera y repite; no insistas en bucle |
| `dev.yaml` rechazado por «posible secreto» | Hay un valor de token en el fichero | Sustitúyelo por `token_ref: NOMBRE_VARIABLE` y revoca ese token |
| `stack detect` sale con 1 o sin perfiles | Ruta equivocada, stack no soportado o módulo ambiguo | Revisa `--project-dir`; usa `--resolve MÓDULO=PERFIL` si es ambiguo. Para un repositorio sin módulos cuyo objetivo explícito es generar un bootstrap, declara el perfil para el run con `--target-profile web-angular` (sustituye el perfil según el proyecto); no requiere editar `.devkit/project.yaml` |
| Un gate falla | Hallazgos HIGH/MEDIUM, cobertura, secretos o relajación | `devtools run next` indica qué gate; corrige la causa, no el gate |
| Run en `blocked` | Gate sin resolver o aprobación pendiente | `devtools run status` y `devtools run approvals`; después `run resume` |
| Aprobación «ya usada» o inválida | Las aprobaciones son de un solo uso y ligadas al hash del plan | Si el plan cambió, vuelve a solicitarla |
| Estado distinto de git | Cambios manuales o corte a mitad de acción | `devtools run reconcile`; no repitas a mano un commit o push ya registrado |
| CI falla tras el push | Se clasifica como transitorio, código, flaky, infraestructura, seguridad o ámbito protegido | Solo transitorio y código permiten actuar; el resto se bloquea y exige diagnóstico manual |
| `repo audit` falla en copilot-devkit | Copia en `.github/` distinta del origen o artefacto sin prefijo | Vuelve a copiar desde `agents/` o `skills/` al espejo de `.github/` |
| Disco lleno de trazas | `.devkit/runs/` crece sin límite | `devtools run prune` (dry-run) y luego `--apply` |
| El ciclo se comporta raro en `runtime` | Fallo del runtime o del skill | `devtools config set-mode legacy` y anota el caso en el informe del piloto |

## Qué adjuntar al reportar un problema
`devtools run status ID --json`, `devtools run events ID` y el comando exacto. Los eventos ya vienen redactados; aun así, revísalos antes de compartirlos.
