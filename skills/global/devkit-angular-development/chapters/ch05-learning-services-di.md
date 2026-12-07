# Learning Angular, Chapter 5: Managing Complex Tasks with Services

## Core Idea
Dependency injection supplies shared or scoped collaborators without hard-coding construction into consumers. Services provide a natural home for behavior that should not belong to one component instance.

## Practical Guidance
- Inject dependencies rather than constructing infrastructure inside components.
- Choose provider scope deliberately: root scope for application-wide shared instances, component scope for isolated state or lifetimes.
- Use interfaces or tokens when consumers should depend on a stable contract rather than one implementation.
- Keep providers and service responsibilities understandable; DI is a composition mechanism, not a reason to make every function a service.

## Worked Example
Provide a data service at application scope when multiple routes share the same stateless API client. Provide a stateful editor service at a narrower component boundary when two editor instances must not share drafts.

## Watch For
Accidentally shadowing a provider in a child injector can create a second instance and unexpected state divergence. Test scope-sensitive behavior explicitly.

## Connects To
Effective Angular ch02 examines injector hierarchy and `inject`; ch21 discusses facade and adapter boundaries.