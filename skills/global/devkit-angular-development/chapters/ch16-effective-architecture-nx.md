# Effective Angular, Chapter 1: Scalable Front-End Architecture

## Core Idea
Frontend scalability concerns the ability to extend, test, maintain, and deliver a codebase as applications, teams, and shared libraries grow. Architecture should fit context rather than maximize abstraction.

## Frameworks and Decisions
- Compare monorepo and polyrepo by code sharing, dependency coordination, isolation, team ownership, testing, and deployment needs.
- Consider layered, hexagonal, or MVC-like boundaries as ways to separate UI, application logic, and infrastructure; these are alternatives, not mandatory layers to stack together.
- In the book's layered example, presentation communicates through facades to core behavior and data services. In hexagonal design, ports define contracts and adapters implement external interaction.
- Nx is presented as tooling for Angular monorepos, including project organization and coordinated builds.

## Worked Example
Several related apps sharing UI and domain libraries may benefit from a monorepo if ownership and dependency rules are enforced. A small independent app may not justify Nx or a multi-layer design.

## Watch For
The author notes that hexagonal architecture adds setup and boilerplate. Monorepos also need boundaries to prevent unwanted imports. Decide using current team constraints and verify Nx commands against current docs; the book uses Nx 18.

## Connects To
Use ch21 for implementation patterns and ch27 for workspace build/deployment practices.