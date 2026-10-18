# Angular Development Knowledge Map

```mermaid
flowchart TD
    A[Project goal and constraints] --> B[Workspace and architecture]
    B --> C[Components, templates, DI]
    C --> D[Data and interaction]
    D --> E[Reactivity and state]
    E --> F[Forms, routing, HTTP, errors]
    F --> G[Quality: tests, security, accessibility]
    G --> H[Performance and production]
    I[Learning Angular: framework foundations] -. informs .-> C
    I -. informs .-> D
    J[Effective Angular: scale and practices] -. deepens .-> B
    J -. deepens .-> E
    J -. deepens .-> G
    K[Verify version-sensitive guidance] --> C
    K --> E
    K --> H
```

## Navigation

- Start with the project's Angular and TypeScript versions; the books are 2024 editions and their examples target Angular 17 or 19.
- Use `chapters/README.md` to map a question to the source book and chapter.
- Use `cheatsheet.md` for decisions such as local state versus NgRx, monorepo versus polyrepo, and test scope.
- Use `patterns.md` for facades, adapters, component composition, reactive operators, and state patterns.
- Check official Angular and library documentation before relying on version-sensitive APIs, commands, or security advice.