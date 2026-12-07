# Effective Angular, Chapter 8: Handling Application State

## Core Idea
State management should match state scope and coordination complexity. The book compares custom RxJS state, Signals, and NgRx, with a facade separating view consumers from implementation.

## Decision Guidance
- Keep ephemeral view state local.
- Use Signals or RxJS for shared state when the number of consumers and transitions remain understandable.
- Consider NgRx when global state, asynchronous effects, explicit transitions, tooling, and team coordination justify its conventions and setup.
- A facade can stabilize the UI-facing API while allowing state implementation to evolve.

## Worked Example
Start a feature with local state and a service. If multiple routes need coordinated updates and side effects become difficult to trace, centralize transitions behind a facade, then evaluate whether a store adds enough value.

## Watch For
Globalizing every value creates indirection and unnecessary coupling. The book's NgRx examples are version-specific; verify current package APIs before copying patterns.

## Connects To
Learning Angular ch07 introduces Signals; Effective Angular ch06 covers facades and ch22 covers reactive trade-offs.