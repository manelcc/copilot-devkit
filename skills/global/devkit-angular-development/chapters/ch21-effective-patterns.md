# Effective Angular, Chapter 6: Code Conventions and Design Patterns

## Core Idea
Conventions and patterns reduce local decision overhead when they clarify responsibilities. The book discusses creational, structural, and behavioral patterns, including facade, decorator, factory, and a typed HTTP service with a model adapter.

## Practical Guidance
- Use a facade to provide a focused interface between UI consumers and complex state or application behavior.
- Use an adapter at a boundary to translate transport models and application/view models.
- Apply factories or decorators only when they simplify variation or composition that already exists.
- Establish naming and folder conventions that help teams find code; avoid imposing ceremony without a scaling need.

## Worked Example
Keep endpoint serialization in a data adapter and expose application-friendly operations through a service/facade. This allows a UI model to evolve without forcing every component to understand the API DTO.

## Watch For
Facades can become oversized god services; adapters can duplicate trivial mappings. Keep boundaries cohesive and test transformation behavior.

## Connects To
Effective Angular ch01 discusses architectural boundaries; ch23 applies facades to state management.