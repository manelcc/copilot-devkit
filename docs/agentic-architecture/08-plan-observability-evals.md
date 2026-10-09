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
