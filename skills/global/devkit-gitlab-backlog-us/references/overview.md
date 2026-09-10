# Devkit GitLab Backlog US

```mermaid
flowchart TD
    U[User or Scrum Master] --> F[Read validated US Markdown]
    F --> C{Required context complete?}
    C -->|No| B[Block and request missing project or US data]
    C -->|Yes| A[Resolve GitLab URL, project and token file]
    A --> R[Read token without exposing it]
    R --> D[Search by remote IID, US identifier and title]
    D --> X{Duplicate status}
    X -->|Ambiguous| Q[Ask user to select the Issue]
    X -->|Not found| M{Mode}
    X -->|Single match| M
    M -->|dry-run| P[Return plan without mutation]
    M -->|create| I[Create Issue only when not found]
    M -->|sync| S[Update identified Issue idempotently]
    I --> V[Re-read and validate remote state]
    S --> V
    V --> T[Return IID, URL and changed fields]
    T --> L[Optionally write local traceability]
```

## Workflow summary

1. `devkit-scrum-master` authors or refines the User Story and validates INVEST, acceptance criteria and Definition of Ready.
2. `devkit-gitlab-backlog-us` receives the validated Markdown path and GitLab project context.
3. The skill resolves `GITLAB_TOKEN_FILE` without displaying or persisting its contents.
4. It performs duplicate detection before any write.
5. It uses `dry-run`, `create` or `sync` as an explicit mutation boundary.
6. It returns the remote IID, URL, status and changed fields, then optionally records local traceability.

The skill does not configure GitLab CI/CD pipelines. Pipeline requests are handled by `devkit-gitlab-cicd` through `devkit-devops-orchestrator`.
