# Clean Architecture Kotlin — Overview

```mermaid
flowchart LR
  E[entrypoint] --> A[application]
  A --> D[domain]
  I[infrastructure] --> A
  I --> D
```

Las dependencias apuntan hacia dentro: `domain` no conoce a nadie; `infrastructure` implementa los puertos de `application`.
