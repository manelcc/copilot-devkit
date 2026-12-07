# Learning Angular, Chapter 6: Reactive Patterns in Angular

## Core Idea
Asynchronous values need explicit composition and lifecycle management. RxJS Observables represent streams over time and operators transform or combine them; subscriptions create a resource that must have a clear owner.

## Practical Guidance
- Choose Observable composition when values are asynchronous, repeated, cancellable, or combined from multiple sources.
- Prefer declarative operators over nested subscriptions so errors, cancellation, and sequencing remain visible.
- Use template integration or lifecycle-aware subscription patterns where possible; unsubscribe when the consumer's lifetime ends.
- Select flattening behavior according to whether new work cancels, queues, overlaps, or is ignored while previous work runs.

## Worked Example
For a search box, debounce input, avoid issuing obsolete requests, and render loading/data/error states from one composed stream. Pick a flattening operator based on whether the latest query should supersede in-flight work.

## Watch For
Nested subscriptions and unmanaged subscriptions hide ordering and leak work beyond a view's lifetime.

## Connects To
Learning Angular ch07 and Effective Angular ch07 compare stream reactivity with Signals and interoperability.