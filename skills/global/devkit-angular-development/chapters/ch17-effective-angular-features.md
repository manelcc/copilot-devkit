# Effective Angular, Chapter 2: Powerful Angular Features

## Core Idea
Modern Angular's standalone components, Signals, control flow, routing, component communication, and DI support flexible composition without requiring every concern to be organized around legacy module patterns.

## Practical Guidance
- Select features by their role: standalone composition for explicit dependencies, DI for supplying collaborators, routing for URL-driven view selection, and Signals for synchronous reactive values.
- Keep input/output contracts visible when components communicate directly; use shared services only when the relationship is not naturally parent-child.
- Understand injector hierarchy before selecting provider scope.
- Treat the chapter's feature names and examples as Angular 17-era material and check current APIs before implementation.

## Worked Example
For a page composed of a parent and a reusable child, pass the child's required value through an input and emit user intent through an output. Introduce a shared state service only when multiple non-adjacent consumers need the same state.

## Watch For
Using a global service for every interaction hides component contracts and can create accidental shared state. Avoid mixing old and new APIs without a migration reason.

## Connects To
Learning Angular ch03 and ch05 provide foundational treatment of components and DI; Learning Angular ch07 covers Signals.