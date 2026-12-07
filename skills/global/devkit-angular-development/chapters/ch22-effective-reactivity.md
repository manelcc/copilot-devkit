# Effective Angular, Chapter 7: Mastering Reactive Programming

## Core Idea
RxJS is suited to asynchronous streams and operator composition; Signals are suited to synchronous state and derived values. Interop lets applications bridge these models where boundaries require it.

## Practical Guidance
- Use stream operators for time-based events, async requests, cancellation, and combining independent streams.
- Use Signals for current values and synchronous derived state consumed by reactive UI.
- Flatten streams intentionally: choose cancellation, queuing, concurrency, or ignoring based on the domain behavior.
- Convert between Signals and Observables at explicit edges rather than maintaining duplicate sources of truth.

## Worked Example
Keep a text field's current value in local state, convert its changes into a request stream when debouncing and cancellation are required, then expose the latest result to the view without duplicating request state.

## Watch For
No operator is universally right; incorrect flattening can drop, overlap, or reorder user actions. Verify interop APIs for the repository's Angular/RxJS versions.

## Connects To
Learning Angular ch06 and ch07 cover the two models individually; ch23 focuses on application-wide state.