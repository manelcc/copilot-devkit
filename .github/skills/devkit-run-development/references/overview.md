# Run Development Overview

```mermaid
flowchart TD
  P[PREPARE: plan_current + workspace + units] --> I[IMPLEMENT: unidad a unidad]
  I --> S[scope + no_quality_relaxation]
  S --> G[GATES: build, static_analysis, unit_tests, coverage, secrets_scan]
  G -->|fallo| C[Bucle de corrección con diario]
  C -->|límite o misma causa| E[Escalar a persona]
  C --> I
  G -->|ok| Q[Hallazgos + decisiones D.5]
  Q --> R[READY]
```
