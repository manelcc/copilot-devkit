# Learning Angular, Chapter 7: Tracking Application State with Signals

## Core Idea
Signals represent readable reactive values; writes notify dependents, and computed signals derive values from other state. They suit synchronous state with explicit dependencies.

## Practical Guidance
- Use writable signals for local state changes and computed signals for derivations rather than maintaining duplicated values.
- Keep derivations pure; reserve effects for synchronizing with an external side effect, not for copying one piece of state into another.
- Treat Signals and RxJS as complementary: use the abstraction that matches the value's temporal and composition needs.
- Verify exact APIs against the application's Angular version.

## Worked Example
Store a selected category and derive visible items from the category and item collection. Updating either input recomputes the view without separately mutating a second `visibleItems` variable.

## Watch For
Mirroring the same state in a signal and an Observable without a clear source of truth creates synchronization bugs.

## Connects To
Effective Angular ch07 and ch08 discuss interop and state-management boundaries at greater scale.