# Run Initialization Overview

```mermaid
flowchart TD
  A[DISCOVER] --> B[STACK_DETECT]
  B --> C[CONFIG]
  C --> D[CAPABILITIES]
  D --> E[WORK_ITEM]
  E --> F[BASELINE]
  F --> G[CONTEXT]
  G --> H[PLAN]
  H -->|aprobación humana| I[READY]
```
