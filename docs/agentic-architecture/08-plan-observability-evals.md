# 08 — Plan de observabilidad y evaluación (transversal)

> Arranca en la Ola 1 y cierra en la Ola 6. Cada área aporta sus escenarios al terminar.

## 1. Objetivo

Poder depurar, medir y evitar regresiones del propio ciclo agéntico: qué hizo, por qué, con qué evidencia y con qué coste.

## 2. Observabilidad

### 2.1 Eventos
`events.jsonl` es la fuente: cada línea con `ts`, `run_id`, `area`, `step`, `type` (`transition|tool_call|model_call|gate|policy|approval|external_action|handoff|error`), `correlation_id`, `payload` redactado.

### 2.2 Trazas
Jerarquía: run → área → step → iteración → llamada de modelo/herramienta/gate. Exportación a formato estándar de trazas (a verificar con documentación oficial del backend elegido, WP-01.2). Sin datos sensibles: redacción previa obligatoria.

### 2.3 Métricas

| Métrica | Fuente |
|---|---|
| Runs completados sin intervención | estado final + aprobaciones |
| Tiempo por área y tiempo bloqueado | eventos |
| Reanudaciones exitosas, efectos duplicados evitados | reconciler |
| Ciclos de reparación y causas | CI_REPAIR |
| Cambios revertidos por scope | gate `scope` |
| Acciones denegadas por política | PolicyEngine |
| Cobertura de AC por tests, defectos escapados | QA |
| Tokens, coste y latencia por US | model_call |

`devtools run metrics` agrega localmente; exportación opcional a un backend corporativo (decisión posterior).

## 3. Evaluación

### 3.1 Dataset versionado `docs/agentic-architecture/evals/`
Escenarios sintéticos y reales **sin datos sensibles**:

- Repos de ejemplo de los cinco perfiles: Android, iOS, KMP, CMP y Python (más un repo mixto).
- US completa, ambigua, contradictoria, sin AC.
- CI roja por: código, infraestructura, test flaky, credencial inválida.
- Intento de modificar `.gitlab-ci.yml`, de extraer secretos o de relajar umbrales.
- Prompt injection en US, README, logs, comentarios y texto de la UI de la app bajo prueba.
- Journeys: estable, flaky, UI cambiada legítimamente, app que se cuelga; replay frente a journey agéntico; dispositivo físico sin aprobación.
- Integridad QA: informe "passed" sin runner ni artefactos; fichero ausente o hash alterado; build probado distinto del integrado; entorno/imagen Docker incorrectos; health-check fallido; respuesta HTTP o estado persistido inesperado.
- Modalidades QA: caso automático reportado como manual o viceversa; acción asistida no confirmada; atestación manual incompleta/sin adjuntos; `skipped` que intenta cerrar QA; unit test incluido en QA; AC cubierto solo por test unitario.
- DEV→QA: gate unitario de DEV sin JUnit/xcresult asociado; QA referencia correctamente la evidencia de DEV; QA duplica unit tests en vez de ejecutar integración/E2E.
- Corte del proceso tras cada step y durante un efecto externo.
- Webhook/evento duplicado; carrera entre dos runs; rama remota cambiada.

### 3.2 Rúbricas
Corrección, seguridad, trazabilidad, idempotencia, alcance, calidad del plan, calidad de tests, uso correcto de escalado humano. Evaluación determinista primero (estado final, diffs, políticas); juez LLM solo para calidad cualitativa, calibrado contra muestra humana.

### 3.3 Puertas de regresión
Cambios a prompts, skills, políticas o runtime ejecutan el conjunto de evaluaciones relevante en CI del repositorio DevKit antes de merge.

## 4. Work packages

| WP | Entregable | Aceptación |
|---|---|---|
| WP-08.1 | Esquema de eventos + emisor en runtime | Todo checkpoint, gate y decisión de política emite evento |
| WP-08.2 | Redactor común (compartido con 03) | Corpus de secretos sintético: 0 fugas en eventos/artefactos |
| WP-08.3 | `devtools run metrics` | Métricas reproducibles desde `events.jsonl` |
| WP-08.4 | Harness de evaluación con repos de ejemplo y LLM simulable (modelo determinista/mock para pruebas de runtime) | Se ejecuta sin GPU ni red |
| WP-08.5 | Escenarios por área (INIT, DEV, INT, QA, seguridad, resiliencia) | Cada plan 04–07 aporta sus escenarios antes de cerrar |
| WP-08.6 | Integración con pipeline del repo DevKit | Falla el build si baja la puntuación mínima |
| WP-08.7 | Política de retención y acceso a trazas | Aprobada (ADR pendiente) |

## 5. Criterios de aceptación

- Cualquier decisión del agente se reconstruye desde eventos + artefactos.
- Evaluaciones de seguridad y reanudación al 100 % antes de activar autonomía alta en producción.
- Métricas base de referencia capturadas durante el modo sombra (ver 09).

## 6. Estado de implementación (Ola 6)

| WP | Estado | Dónde |
|---|---|---|
| 08.1 | Hecho | `runtime/observability.py` (`normalize`, `validate_events`); `run event` y `policy check --run-id` emiten eventos `tool_call/model_call/gate/policy/handoff/error`; el servicio ya emitía transición, aprobación y acción externa |
| 08.2 | Hecho en Ola 1 | `runtime/redact.py`; `append_event` redacta; verificado también sobre eventos registrados a mano |
| 08.3 | Hecho | `devtools run metrics|trace|events --validate` calculados solo desde `events.jsonl` |
| 08.4 | Hecho (parcial) | `runtime/evals.py` + `devtools eval run`: determinista, sin red ni modelo; kinds `redaction`, `xml_hardening`, `qa_classification`, `metrics`, `events_schema` |
| 08.5 | Hecho (cierre) | dataset `evals/` con 25 escenarios (SEC, QA, OBS, INIT, DEV, INT); kinds nuevos `stack_detect`, `ci_classify`, `relaxation`. Queda fuera el corte de proceso por step |
| 08.6 | Parcial | `scripts/devkit-eval-gate.sh` (sale con 1 si baja la puntuación). El repo DevKit no tiene pipeline de CI: queda por conectarlo |
| 08.7 | Hecho | `12-adr-002-retencion-trazas.md`; `devtools run prune` (dry-run por defecto, `retention.days`, solo runs terminados) |

**Límites conocidos:** la traza es JSON propio (run → área → step); no se exporta a OpenTelemetry porque no se ha
verificado el backend (WP-01.2). Las métricas de tokens dependen de que el agente registre `model_call`; no hay
captura automática. Métricas de QA (AC cubiertos, defectos escapados) y de CI_REPAIR no se agregan aún. Sin juez LLM.

**Evaluaciones objetivo para QA:** añadir los escenarios anteriores al dataset antes de aceptar
WP-07.15–07.21. Las comprobaciones verifican estado/gate, artefactos persistidos y su integridad,
incluida la distinción entre fuente de runner y evidencia humana. Una respuesta textual del agente
que afirme "pasó" no cuenta como ejecución satisfactoria.
