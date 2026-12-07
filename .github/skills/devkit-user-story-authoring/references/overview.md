# Devkit User Story Authoring Overview

## Workflow

```mermaid
flowchart TD
    A[Receive outcome and context] --> B{Enough context?}
    B -- No --> C[Ask focused clarification questions]
    C --> B
    B -- Yes --> D{Work type}
    D -- Functional capability --> E[Functional template]
    D -- Technical enabler --> F[Technical template]
    D -- API or contract --> G[Integration template]
    E --> H[Draft story and acceptance criteria]
    F --> H
    G --> H
    H --> I[Assess dependencies risks INVEST and DoR]
    I --> J{Ready for planning?}
    J -- No --> K[Record decisions blockers or split proposal]
    J -- Yes --> L[Deliver validated Markdown user story]
    K --> L
    L --> M{Tracker is not GitLab?}
    M -- Yes --> N[Export with manual work item front matter]
    M -- No --> O[Publish via GitLab backlog agent]
```

## Summary

The skill first establishes the desired outcome and its beneficiary. It then chooses one
template: functional for user-facing value, technical for enabling work, or integration for
cross-system contracts. The resulting story is reviewed for testability, scope, dependencies,
risks, INVEST, and Definition of Ready before it is delivered.

For trackers other than GitLab (Taiga, Jira…), the story is exported with the front matter in
`template-manual-work-item.md` so the runtime can resolve it with `devtools workitem resolve --manual-file`.

The templates are intentionally separate from `SKILL.md`. Add a new template only when a
repeated work type cannot be expressed by the existing three without losing clarity.