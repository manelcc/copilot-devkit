# Verificación contra documentación oficial (WP-01.2)

> Fecha de consulta: 2026-10-09 · Fuentes: solo documentación oficial del proveedor.
> Convención: **Verificado** = visto en la página citada. **No verificado** = no apareció en lo consultado; no debe asumirse.

## 1. GitLab (REST API v4)

Fuentes: docs.gitlab.com/api/merge_requests, /api/pipelines, /api/jobs, /user/project/integrations/webhook_events.

| Capacidad | Estado | Detalle | Impacto en planes |
|---|---|---|---|
| Crear MR | Verificado | `POST /projects/:id/merge_requests` con `source_branch`, `target_branch`, `title`, `description`, `remove_source_branch`, `squash` | 06 WP-06.3 |
| Crear MR en borrador con parámetro propio | No verificado | La tabla de creación no lista `draft`; `draft` aparece solo como campo de respuesta y filtro. `wip` figura como deprecado en GitLab 19.0 | Definir el borrador en el adaptador (p. ej. prefijo de título) tras probarlo en la instancia corporativa |
| Reconciliar MR existente | Verificado | `GET /projects/:id/merge_requests` filtra por `source_branch`, `target_branch`, `state`, `draft` | Base de idempotencia de MR (06 §5) |
| Pipelines de una MR | Verificado | `GET .../merge_requests/:iid/pipelines`; la MR expone `sha`, `head_pipeline` y `detailed_merge_status` | CI_MONITOR correlaciona por MR + SHA |
| Merge protegido por SHA | Verificado | `PUT .../merge` acepta `sha` y devuelve 409 si no coincide con HEAD; sigue fuera del agente (R4) | Documentar como control del humano |
| Jobs fallidos de un pipeline | Verificado | `GET .../pipelines/:pipeline_id/jobs` con `scope[]=failed` (el scope acepta estados de job); por defecto excluye reintentos | WP-06.4 |
| Log de job | Verificado | `GET .../jobs/:job_id/trace` (200 o 404) | Debe pasar por el redactor de secretos |
| Reintento de job / pipeline | Verificado | `POST .../jobs/:id/retry` y `POST .../pipelines/:id/retry`; ambos pueden devolver 429 con `Retry-After`; el de pipeline devuelve 409 si ya hay un reintento en curso | Retry acotado con backoff y manejo de 429/409 |
| Informe de tests del pipeline | Verificado | `GET .../pipelines/:id/test_report` y `test_report_summary` | Útil para evidencia estructurada de CI |
| Webhooks | Verificado | Eventos de Merge request, Pipeline y Job con cabeceras `X-Gitlab-Event`; el evento de MR incluye `oldrev` solo con cambios de código; el de Job incluye `build_failure_reason` y `retries_count` | Webhook en fase B |
| Entrega única de webhooks | No verificado | `event_id` para deduplicar solo se documenta en eventos de GitLab Duo flow | Asumir "al menos una vez" y deduplicar por (objeto, estado, SHA) |
| Scopes mínimos del token | No verificado | No aparecen en estas páginas | Revisar la página de tokens antes de WP-03.7 |
| Protecciones de rama / CODEOWNERS | Parcial | Fuente citada en la propuesta original; no se volvió a consultar | Re-verificar en WP-03.7 |

## 2. GitHub (REST API)

Fuentes: docs.github.com/en/rest/pulls/pulls, /checks/runs, /actions/workflow-runs.

| Capacidad | Estado | Detalle | Impacto |
|---|---|---|---|
| Versión de API | Verificado | Cabecera `X-GitHub-Api-Version: 2026-03-10` en los ejemplos | Fijar versión en el adaptador |
| Crear PR en borrador | Verificado | `POST /repos/{owner}/{repo}/pulls` con `title`, `head`, `base`, `body`, `draft` (borradores según plan del repositorio) | WP-06.9 |
| Reconciliar PR existente | Verificado | `GET .../pulls` filtra por `head` (`usuario:rama`), `base` y `state` | Idempotencia |
| Escribir check runs | Verificado | Crear/actualizar check runs exige una GitHub App; OAuth apps y PAT clásicos no pueden; leer sí | El agente no debe depender de escribir checks |
| Runs de workflow por SHA/rama | Verificado | `GET .../actions/runs` con `head_sha`, `branch`, `status` (hasta 1000 resultados por búsqueda filtrada) | CI_MONITOR |
| Reintentar solo jobs fallidos | Verificado | `POST .../actions/runs/{run_id}/rerun-failed-jobs` | CI_REPAIR transitorio |
| Logs de un run | Verificado | `GET .../runs/{id}/logs` devuelve redirección que caduca en 1 minuto | Descargar de inmediato y redactar |
| Merge | Verificado | Existe `merge-async`; la documentación recomienda esa variante y es la requerida para PR apilados | Fuera del agente (R4) |

## 3. Azure DevOps

| Capacidad | Estado | Detalle |
|---|---|---|
| Operaciones de PR (create, get, list, update) en API 7.1 | Verificado | Solo se vio el índice de operaciones |
| Crear en borrador, filtros, scopes de PAT, logs de build | No verificado | Requiere consultar las páginas de cada operación antes de WP-06.9 |

## 4. Runtimes de agentes

| Tema | Estado | Detalle | Impacto en ADR-001 |
|---|---|---|---|
| LangGraph: persistencia | Verificado | Checkpointer guarda estado por `thread_id`; `InMemorySaver` pierde el estado al reiniciar; `SqliteSaver` figura como almacenamiento local "para desarrollo" y `PostgresSaver` para producción; los checkpoints crecen sin límite si no se podan | Un runtime propio con ficheros evita acoplar una CLI local a esos backends; si se usa LangGraph, definir poda |
| LangGraph: tareas idempotentes para efectos laterales | No verificado | La página consultada era "Persistence", no "Durable execution" | Mantener la idempotencia en nuestro Reconciler |
| OpenAI Agents SDK | Verificado | Paquete Python (`openai-agents`, v0.23.1 en la página), con sesiones persistentes, human-in-the-loop, guardrails, tracing, MCP y sandbox agents con sesiones reanudables | Candidato para fase B; no sustituye el estado de workflow ni las políticas |
| Licencias y coste de ambos | No verificado | No consultado | Pendiente antes de aprobar ADR-001 |

## 4.1 Android: CLI y skills oficiales

Fuentes (consultadas 2026-10-09): developer.android.com/tools/agents (`android-cli`, `android-skills`, `android-skills/browse`, `android-cli/journeys`) y github.com/android/skills.

| Capacidad | Estado | Detalle |
|---|---|---|
| Repositorio oficial de skills | Verificado | `github.com/android/skills`, licencia Apache-2.0, estándar abierto de agent skills; última release v1.0.13 (25 releases); no acepta contribuciones públicas |
| Catálogo | Verificado | agp-9-upgrade, android-cli, android-intent-security, appfunctions, camerax, adaptive, migrate-xml-views-to-jetpack-compose, styles, edge-to-edge, play engage, leanback-to-compose-tv, media3-cast, ml-kit genai prompt, navigation-3, navigation-event, android-profiler, play-billing-library-version-upgrade, play-policy-insights, r8-analyzer, restore-credentials, **testing-setup** (estrategia de tests: unidad, UI y capturas), verified-email, wear-compose-m3 y XR glimmer |
| Instalar y actualizar | Verificado | `android skills list`; `android skills add <nombre> [--project] [--agent] [--all]` (sin `--all` solo instala `android-cli`; si ya está instalada, la actualiza); `android skills update --all\|<nombre>`; `android init` instala el skill `android-cli`. Sin agentes detectados instala en `~/.gemini/antigravity/skills`. Un skill personalizado debe renombrarse o se sobrescribe |
| CLI | Verificado | Instalación por script de descarga y `android update`; `.androidrc` aplica flags por defecto; puede conectarse a un Android Studio en ejecución para análisis semántico, previews de Compose y búsqueda de versiones de dependencias |
| Journeys | Verificado | Instrucciones en lenguaje natural que el agente convierte en interacciones; usables desde terminal y en CI/CD |
| Telemetría | Verificado | Envía nombres de comandos y opciones, valores de conjuntos predefinidos y trazas anonimizadas; se desactiva con `--no-metrics` |
| Limitaciones | Verificado | `android emulator` está deshabilitado en Windows; la descarga no se admite desde PowerShell |
| Referencia oficial de comandos | No verificado | No se consultó; se usó `android help` del skill local |
| Licencia del binario, instalación en CI | No verificado | — |

## 4.2 iOS: equivalentes oficiales

Fuentes (consultadas 2026-10-09): developer.apple.com/documentation (`xcode/giving-external-agents-access-to-xcode`, `xcode/extending-and-customizing-agents`, `xcode/interacting-with-devices-using-the-command-line`, `xcode/interacting-with-your-app-in-device-hub`, `xcode/capturing-screenshots-and-videos-from-devices`, `xcuiautomation`, `xcuiautomation/recording-ui-automation-for-testing`).

| Capacidad | Estado | Detalle |
|---|---|---|
| Servidor MCP de Xcode para agentes externos | Verificado | `xcrun mcpbridge`; hay que activar "Allow external agents to use Xcode tools" en Intelligence y abrir el proyecto en Xcode (p. ej. `claude mcp add --transport stdio xcode -- xcrun mcpbridge`). Xcode avisa cuando un agente se conecta. La lista de herramientas MCP no se verificó |
| Skills y plug-ins dentro de Xcode | Verificado | Skills integrados, configuración por agente en `~/Library/Developer/Xcode/Coding Assistant/...` y plug-ins con subagentes, MCP y skills; solo afectan a agentes lanzados desde Xcode |
| Repositorio de skills oficial tipo `android/skills` | No encontrado en lo consultado | — |
| CLI de dispositivos | Verificado | `xcrun simctl` arranca simuladores; `devicectl` empareja, informa, instala apps, lanza procesos y copia ficheros; con `--json-output` el JSON es versionado y compatible (no parsear el texto) |
| Captura de pantalla y vídeo | Parcial | Device Hub (interfaz gráfica) guarda en el Escritorio; comando de captura por CLI no verificado; `XCUIScreenshot` en tests sí |
| UI automation | Verificado | XCUIAutomation: `XCUIApplication`, `XCUIElementQuery`, `XCUIElement`, snapshots de jerarquía, `XCUIScreenshot`, `XCUIDevice`; la grabación de Xcode genera las queries; aserciones con XCTest; no disponible para apps visionOS |
| Equivalente a `android layout` o a journeys | No encontrado | Sin volcado de UI por CLI ni journeys oficiales |
| `xcodebuild` y `xcresulttool` | No verificado | La página consultada devolvió 404 |

## 5. Decisiones que se derivan

1. **ADR-001**: se mantiene la recomendación de runtime propio mínimo en fase A (ficheros + CLI). Evidencia: los checkpointers de LangGraph orientan SQLite a desarrollo y Postgres a producción; el SDK de OpenAI no aporta máquina de estados de workflow con efectos externos.
2. **06**: el adaptador GitLab debe tratar 409 y 429 en reintentos, descargar y redactar el log de inmediato, y probar cómo crear MR en borrador en la instancia corporativa.
3. **06**: en GitHub el agente solo puede leer checks; el estado de CI se infiere de runs/PR, no de escribir checks.
4. **06/09**: webhooks con semántica "al menos una vez": deduplicar por (objeto, estado, SHA).
5. **03 WP-03.7** queda abierto: scopes de token, branch protection y CODEOWNERS por proveedor.

## 6. Pendiente para cerrar WP-01.2

- Scopes mínimos de token GitLab y Azure DevOps.
- Crear PR en borrador en Azure DevOps.
- Página "Durable execution" de LangGraph y licencias de runtimes.
- Prueba práctica del borrador de MR en la instancia GitLab corporativa.
