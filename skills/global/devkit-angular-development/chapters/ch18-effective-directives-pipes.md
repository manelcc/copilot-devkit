# Effective Angular, Chapter 3: Directives, Pipes, and Animations

## Core Idea
Directives, pipes, and animations can improve reuse when they encode focused behavior or presentation. Their value depends on keeping template behavior predictable and avoiding unnecessary work.

## Practical Guidance
- Prefer built-in template features when they express the behavior clearly.
- Create a custom directive or pipe when it removes meaningful duplication and has a stable, narrow contract.
- Keep transformations deterministic and consider evaluation frequency for expensive operations.
- Treat animations as interaction feedback and respect user preference and accessibility requirements.

## Worked Example
If multiple controls require identical focus/interaction behavior, encapsulate that behavior once and test it. If a transformation is used only once and is trivial, keep it close to the view rather than building a general-purpose abstraction.

## Watch For
Impure transformations and broad directives can make rendering cost or side effects difficult to reason about. The source edition's animation APIs may be version-sensitive.

## Connects To
Learning Angular ch04 covers pipes and directives; ch24 discusses performance consequences.