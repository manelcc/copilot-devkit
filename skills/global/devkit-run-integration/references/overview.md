# Run Integration Overview

```mermaid
flowchart TD
  C[COMMIT: un commit por unidad] --> P[PUSH: guarda sin force]
  P --> M[MR en borrador, sin duplicados]
  M --> W[CI_MONITOR: pipeline por SHA]
  W -->|success| R[READY]
  W -->|failed| X[CI_REPAIR: clasificar]
  X -->|transient| T[un reintento]
  X -->|product_code| F[fix + gates locales + commit + push]
  X -->|otras| B[BLOCKED: escalar]
  T --> W
  F --> W
```
