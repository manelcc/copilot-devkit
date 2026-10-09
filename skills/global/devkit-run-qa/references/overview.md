# Run QA Overview

```mermaid
flowchart TD
  P[PLAN: riesgo + matriz AC-caso] --> G[GENERATE: casos con framework aprobado]
  G --> E[EXECUTE: dispositivo efimero, seed fija]
  E --> T{Triage}
  T -->|product_defect / invalid_test| B[BLOCKED: defecto reproducible]
  T -->|flaky / environment| R[REGRESSION]
  E --> R
  R --> H[Aprobacion humana promote_regression]
  H --> D[READY]
```
