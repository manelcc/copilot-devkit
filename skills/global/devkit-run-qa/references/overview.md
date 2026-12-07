# Run QA Overview

```mermaid
flowchart TD
  P[PLAN: integration/e2e + matriz AC-caso] --> G[CASES: oraculo, entorno y modalidad]
  G --> A{Ejecucion}
  A -->|full| AUTO[Runner aprobado + salida y evidencia]
  A -->|assisted| HUMAN[Persona presente + señal y aserciones]
  A -->|manual| ATTEST[Atestacion + adjuntos y hashes]
  AUTO --> V[Validar SHA, entorno, pasos y artefactos]
  HUMAN --> V
  ATTEST --> V
  V -->|Pendiente, omitido o evidencia invalida| B[BLOCKED: completar o diferir con aprobacion]
  V -->|Informe valido| T{Triage}
  T -->|product_defect / invalid_test| B2[BLOCKED: defecto reproducible]
  T -->|Sin bloqueos| D[QA.READY]
  T -->|Candidato a regresion| R[Proponer caso]
  R --> H[Aprobacion humana solo para promover]
  H --> C[Catalogo de regresion]
```
