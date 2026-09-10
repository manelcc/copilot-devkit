# Devkit Backlog Planning Overview

## Workflow

```mermaid
flowchart TD
    A[Receive backlog items and objective] --> B[Normalize items: title, value, ACs]
    B --> C[Map dependencies between items]
    C --> D{Dependencies affect ordering?}
    D -- Yes --> E[Render dependency graph]
    D -- No --> F[Score items with prioritization method]
    E --> F
    F --> G{Capacity provided?}
    G -- Yes --> H[Sequence into sprints/releases]
    G -- No --> I[Produce single ordered list]
    H --> J[Deliver plan with rationale and open risks]
    I --> J
```

## Summary

Backlog planning operates above the single-story level: it normalizes a set of candidate
stories, maps blocking dependencies, applies a consistent prioritization method, and produces
an ordered, sequenced backlog with an explicit rationale. It never rewrites the stories
themselves — that responsibility belongs to `devkit-user-story-authoring`.

Items that are not INVEST-ready are flagged rather than silently reordered ahead of ready
items, so a low-quality but "urgent-sounding" story does not jump the queue without visibility.
