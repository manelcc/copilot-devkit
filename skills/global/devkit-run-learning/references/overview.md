# Overview — devkit-run-learning

```mermaid
flowchart LR
    QA[QA.READY] -->|--learn| H[HARVEST]
    DEV[DEV.READY + --skip-qa] -->|--learn| H
    H -->|knowledge_candidates| C[CLASSIFY]
    C -->|knowledge_classification| D[DOC_SYNC]
    D -->|docs_synced| S[SKILL_DRAFT]
    S -->|skill_validated| R[READY]
    R --> INT[INT.COMMIT]
    INT -.->|tras merge + promote_skill| P[Paquete platform-skill]
```

Docs y `project-skill` viajan en el MR del run; las `platform-skill` se empaquetan solo tras el merge verificado.
