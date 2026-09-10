# Devkit Test Strategy Planning Overview

## Workflow

```mermaid
flowchart TD
    A[Receive backlog scope and release goal] --> B[Identify critical paths]
    B --> C[Design smoke suite: happy paths per critical flow]
    B --> D[Design E2E suite: cross-story flows]
    D --> E[Add failure/recovery scenario per E2E flow]
    C --> F[Map scenarios to backlog items]
    E --> F
    F --> G{Uncovered items?}
    G -- Yes --> H[Flag gap with rationale]
    G -- No --> I[Deliver smoke + E2E strategy]
    H --> I
```

## Summary

Test strategy planning works at the release/backlog level, not the single-story level.
Smoke scenarios are the minimal proof the system is not broken; E2E scenarios validate flows
that only emerge once multiple user stories are combined (e.g., onboarding through purchase).
Per-story unit and regression test cases remain the responsibility of the QA testcase workflow.
