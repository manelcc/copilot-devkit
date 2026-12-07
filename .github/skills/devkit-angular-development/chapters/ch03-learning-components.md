# Learning Angular, Chapter 3: Structuring User Interfaces with Components

## Core Idea
Components connect a class, template, styles, and metadata into a reusable UI unit. Inputs and outputs make data flow explicit; lifecycle hooks and change detection govern interaction with Angular's rendering process.

## Practical Guidance
- Keep component responsibilities cohesive and communicate across boundaries through declared inputs and outputs.
- Use template bindings to express state; isolate formatting and reusable behavior instead of embedding complex logic in markup.
- Choose change-detection behavior based on update semantics and measure before optimizing.
- Clean up resources whose lifetime can outlast the component; prefer framework-supported lifecycle-aware patterns where available in the project's version.

## Worked Example
Represent a product row as a presentational component that receives a product and emits a selection event. The parent owns loading and selection policy; the row owns only its display and user event.

## Watch For
Directly querying child components or doing substantial work in lifecycle hooks can couple rendering to implementation details. Use those mechanisms only when the relationship is genuinely lifecycle-dependent.

## Connects To
Effective Angular ch02 revisits standalone components, communication, routing, and DI; ch05 develops dynamic composition.