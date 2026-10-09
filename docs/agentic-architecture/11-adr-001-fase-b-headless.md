# ADR-001 (revisión, WP-09.7) — Runtime headless / event-driven (fase B)

- **Estado:** Propuesta — la decisión es **no adoptar la fase B todavía**; requiere aprobación del equipo.
- **Fecha de evaluación:** Ola 7.

## Contexto
La fase A (ficheros + CLI `devtools`, conducido por el agente de chat) está implementada de INIT a QA. La fase B
añadiría ejecución sin chat (webhooks de CI, scheduler) sobre el mismo contrato de estado, gates y aprobaciones.

## Evidencia disponible
| Criterio | Evidencia | Valoración |
|---|---|---|
| Coste y latencia | Ninguna medición real: no hay runs en `shadow` con una US de verdad | Sin datos |
| Operación | Habría que operar un servicio con credenciales SCM/CI persistentes; hoy el CLI usa el entorno del usuario | Riesgo nuevo |
| Seguridad | Las aprobaciones exigen terminal interactivo (`decide_approval`); en headless no hay humano | Requiere rediseño |
| Idempotencia/reanudación | Resuelta y probada en el runtime (acciones con clave, reconciler) | Reutilizable |
| Necesidad | Casos event-driven concretos: reintento de CI y avance tras merge; ambos pueden ser un `devtools integration` lanzado por hook | Poca |

## Decisión
Mantener la fase A. Reevaluar cuando se cumplan **todas**:
1. Dos US completas en modo `runtime` con métricas (`devtools run metrics`) que muestren tiempo bloqueado esperando CI relevante.
2. Un modelo de aprobación para headless aprobado por seguridad (p. ej., aprobación por MR/ChatOps, no por terminal).
3. Retención y acceso a trazas definidos (WP-08.7).

## Consecuencias
Sin servicio que operar; el coste es que el avance tras CI/merge depende de que una persona o un hook invoque el CLI.
