# Functional User Story Template

Use this template for a capability experienced by a customer, employee, partner, or other
business-facing consumer.

```markdown
# US-[ID] - [Outcome-oriented title]

**Como** [persona or business consumer],
**quiero** [goal or capability],
**para** [value or outcome].

---

## Requerimientos de inicio

| ID | Requerimiento | Estado | Tipo | Evidencia/Nota |
|---|---|---|---|---|
| RQ-001 | [Prerequisite] | [Necesario/Opcional] | [Funcional/Técnico] | [Evidence] |

## Criterios de aceptación

1. Dado [initial condition], cuando [action or event], entonces [observable result].
2. Dado [error or edge condition], cuando [action or event], entonces [safe and observable result].

## Notas funcionales y restricciones

- [Business rule, privacy, accessibility, compatibility, or non-functional constraint]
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

## Casos de prueba

- **Funcionales**:
  - [Scenario and expected result]
- **Errores y bordes**:
  - [Scenario and expected result]

## Definition of Ready

- [ ] [Required decision, dependency, or evidence]
- [ ] Criterios de aceptación revisados con el equipo
- [ ] Casos de prueba identificados
```