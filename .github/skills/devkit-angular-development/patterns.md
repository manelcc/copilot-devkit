# Patterns and Techniques

## Facade
**When to use**: Multiple UI consumers need a stable interface over state or application workflows.
**How**: Expose cohesive commands and view state; keep orchestration behind the facade.
**Trade-offs**: Reduces UI coupling but can become an oversized service.

## Ports and adapters
**When to use**: Business behavior must remain independent of UI, API, or persistence implementations.
**How**: Define small contracts at boundaries and implement adapters for each external mechanism.
**Trade-offs**: Enables substitution and focused tests, at the cost of interfaces and indirection.

## Layered presentation / application / data boundaries
**When to use**: A growing app needs clear dependency direction and team conventions.
**How**: Keep rendering in presentation, use application services/facades for workflows, and isolate remote data access.
**Trade-offs**: Improves discoverability when layers are real; needless layers slow small features.

## Model adapter
**When to use**: API DTOs and UI/domain models have different contracts.
**How**: Translate at the data boundary in both directions where needed; test mappings.
**Trade-offs**: Isolates change but adds mapping code.

## Component inputs and outputs
**When to use**: Parent and child have a direct ownership relationship.
**How**: Pass required state downward and emit user intent upward.
**Trade-offs**: Explicit contracts; deeply nested propagation may signal a different boundary.

## Content projection
**When to use**: A reusable container owns layout but callers own inner content.
**How**: Define intentional slots and document required projected structure.
**Trade-offs**: Flexible composition, but projected content can complicate styling and accessibility.

## Reactive stream composition
**When to use**: Async events must be transformed, combined, cancelled, or sequenced.
**How**: Compose operators in one stream and choose flattening semantics from the domain behavior.
**Trade-offs**: Powerful temporal control; operator chains can be opaque without clear naming and tests.

## Signals with derived state
**When to use**: Synchronous current state and derived UI values.
**How**: Keep one writable source and derive computed values; use effects only for external synchronization.
**Trade-offs**: Direct state model; not a replacement for stream composition in every async flow.

## Facade-backed global state
**When to use**: Many features coordinate shared state or workflows.
**How**: Hide the store implementation behind a feature-focused API; centralize meaningful transitions.
**Trade-offs**: Enables evolution and testability; avoid adopting a global store for local view state.

## Template-driven forms
**When to use**: Small, mostly static forms with straightforward validation.
**How**: Declare controls and feedback in the template using the framework's form directives.
**Trade-offs**: Low ceremony; less convenient for complex dynamic logic.

## Reactive forms
**When to use**: Dynamic controls, explicit validation, or programmatic orchestration.
**How**: Model controls/groups in code and bind the view to that model.
**Trade-offs**: Explicit and testable; more setup for trivial forms.

## Route-level lazy loading
**When to use**: Feature bundles are large or not needed on initial navigation.
**How**: Split at meaningful route boundaries and measure initial payload and navigation behavior.
**Trade-offs**: Reduces initial transfer; adds loading and deployment considerations.

## Dynamic component registry
**When to use**: Component type is selected at runtime from a known set.
**How**: Map validated identifiers to allowed component types and explicit inputs.
**Trade-offs**: Enables extensibility; lifecycle, type safety, and security need additional care.

## Test pyramid by behavior
**When to use**: A feature crosses logic, component, and browser boundaries.
**How**: Unit-test pure rules, component/integration-test composition, and E2E-test a small set of critical journeys.
**Trade-offs**: Balances speed and confidence; avoid duplicating every assertion at every layer.

## SSR / prerendering
**When to use**: Initial content, discoverability, or perceived loading makes server-produced HTML valuable.
**How**: Select SSR or static prerendering based on data freshness and runtime needs; validate hydration and hosting.
**Trade-offs**: Can improve initial content delivery; adds server/runtime and data-consistency complexity.