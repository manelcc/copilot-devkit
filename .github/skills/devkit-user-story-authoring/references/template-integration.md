# Integration User Story Template

Use this template for a new or changed API, asynchronous event, synchronization process, or
external-provider integration. Define the consumer value and contract behavior, including
failures and compatibility.

```markdown
# US-[ID] - [Integration outcome-oriented title]

**Como** [consumer persona, client application, partner, or downstream system],
**quiero** [exchange, synchronization, or contract capability],
**para** [value delivered through the integration].

---

## Requerimientos de inicio

| ID | Requerimiento | Estado | Tipo | Evidencia/Nota |
|---|---|---|---|---|
| RQ-001 | [Contract, credentials path, environment, or upstream dependency] | [Necesario/Opcional] | Integración | [Evidence] |

## Criterios de aceptación

1. Dado [valid request, event, or source state], cuando [integration action], entonces [consumer-visible response, event, or synchronized state].
2. Dado [invalid payload, authorization failure, unavailable dependency, or timeout], cuando [integration action], entonces [error contract, retry behavior, or safe recovery].
3. Dado [repeated request or event], cuando [integration action], entonces [idempotency or duplicate-handling result].
4. Dado [existing consumer version], cuando [contract changes], entonces [compatibility behavior or migration path].

## Solución funcional

- **Contrato**: [Endpoint/topic, schema version, auth, response/event semantics]
- **Flujo**: [Source, processing, destination, and state ownership]
- **Observabilidad**: [Correlation, logs, metrics, audit requirements]
- **Seguridad y privacidad**: [Authentication, authorization, sensitive data handling]
- **Decisiones abiertas**: [Decision or `Ninguna conocida`]
- **Supuestos**: [Assumption or `Ninguno conocido`]

## Validación INVEST

| Criterio | Estado | Observación |
|---|---|---|
| Independiente | [OK/Pendiente] | [Evidence] |
| Negociable | [OK/Pendiente] | [Evidence] |
| Valiosa | [OK/Pendiente] | [Evidence] |
| Estimable | [OK/Pendiente] | [Evidence] |
| Small | [OK/Pendiente] | [Evidence] |
| Testeable | [OK/Pendiente] | [Evidence] |

## Épica relacionada

[Epic identifier and name, or `No definida`]

## Prioridad

[P0/P1/P2/P3 or `Pendiente de priorización`]

## Dependencias y restricciones

- **Dependencias funcionales/técnicas**: [Providers, consumers, contracts, environments]
- **Riesgos aplicables**: [Availability, data consistency, rate limits, versioning, or privacy]
- **Pendientes de validación**: [Items or `Ninguno`]
- **Bloqueantes**: [Items or `Ninguno conocido`]

## Casos de prueba

- **Contrato e integración**:
  - [Valid request/event and expected contract result]
  - [Compatibility or idempotency scenario]
- **Errores y resiliencia**:
  - [Timeout, invalid payload, authorization, or upstream failure]

## Diagrama de flujo

```mermaid
sequenceDiagram
    participant Consumer
    participant Service
    participant Dependency
    Consumer->>Service: [Request or event]
    Service->>Dependency: [Integration call]
    Dependency-->>Service: [Response or event]
    Service-->>Consumer: [Result or error contract]
```

## Definition of Ready

- [ ] Contract owner and versioning approach identified
- [ ] Authentication and sensitive-data requirements agreed
- [ ] Test environment or dependency mock available
- [ ] Error, retry, timeout, and compatibility behavior agreed
```