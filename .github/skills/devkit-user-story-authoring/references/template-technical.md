# Technical User Story Template

Use this template for enabling work such as platform changes, migrations, reliability,
security, observability, developer tooling, or maintainability. Make the operational or
delivery value explicit instead of inventing an end-user feature.

```markdown
# US-[ID] - [Technical outcome-oriented title]

**Como** [developer, operator, support engineer, delivery team, or consuming system],
**quiero** [technical capability or quality outcome],
**para** [operational, delivery, security, reliability, or maintainability value].

---

## Requerimientos de inicio

| ID | Requerimiento | Estado | Tipo | Evidencia/Nota |
|---|---|---|---|---|
| RQ-001 | [Repository, environment, decision, or baseline] | [Necesario/Opcional] | Técnico | [Evidence] |

## Criterios de aceptación

1. Dado [baseline], cuando [operation or deployment], entonces [measurable technical result].
2. Dado [failure, rollback, or invalid configuration], cuando [operation], entonces [safe behavior, diagnostic, or recovery].
3. [Compatibility, security, performance, or observability requirement when applicable].

## Solución funcional

- **Alcance técnico**: [Boundary, components, data, interfaces]
- **Fuera de alcance**: [Explicit exclusions]
- **Restricciones**: [Compatibility, policy, rollout, or security constraints]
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

- **Dependencias funcionales/técnicas**: [Items or `Ninguna conocida`]
- **Riesgos aplicables**: [Items or `Ninguno conocido`]
- **Pendientes de validación**: [Items or `Ninguno`]
- **Bloqueantes**: [Items or `Ninguno conocido`]

## Checklist de calidad

- [ ] [Critical behavior, safety condition, or rollout requirement]
- [ ] [Required automated validation]
- [ ] [Required operational evidence]

## Casos de prueba

- **Funcionales/técnicos**:
  - [Happy path and expected evidence]
- **Errores y recuperación**:
  - [Failure path and expected safe result]

## Definition of Ready

- [ ] Baseline, target, and acceptance evidence agreed
- [ ] Dependencies and environment access confirmed
- [ ] Rollback or recovery expectation defined where applicable
- [ ] Casos de prueba identificados
```