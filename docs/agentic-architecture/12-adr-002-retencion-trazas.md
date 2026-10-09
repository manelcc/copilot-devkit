# ADR-002 — Retención de trazas (WP-08.7)

**Estado:** aceptada (cierre de Ola 7).

## Contexto
`.devkit/runs/<run_id>/` guarda estado, `events.jsonl`, acciones y artefactos. Todo se redacta al escribir (WP-03.7), pero crece sin límite y puede contener rutas y nombres internos.

## Decisión
- Las trazas **permanecen locales** en `.devkit/runs/` (ignorado por git). No hay exportación automática.
- Cualquier exportación futura debe pasar por el redactor y ser opt-in.
- `devtools run prune [--older-than-days N] [--apply] [--json]` elimina directorios de runs **terminados** (`completed`/`aborted`) cuya última actualización supera la ventana. Por defecto es **dry-run**.
- Los runs `active`, `paused` y `blocked`, y los que no se pueden leer, **nunca** son candidatos.
- Ventana por defecto: **30 días**; configurable con `retention.days` (entero ≥ 1) en `.devkit/project.yaml`.
- El borrado solo afecta a subdirectorios directos de `.devkit/runs/` (comprobación de ruta).

## Consecuencias
- Las métricas históricas (`run metrics`) dejan de estar disponibles tras el prune; quien las necesite debe guardarlas antes (`run metrics --json`).
- No hay prune automático: lo ejecuta una persona o un job explícito.

## Pendiente
- Exportación OTel y retención en servidor: fuera de alcance.
