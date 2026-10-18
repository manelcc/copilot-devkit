# Effective Angular, Chapter 9: Performance and Security

## Core Idea
Rendering strategy, change detection, list identity, workers, route behavior, and browser attack surfaces all affect production quality. Performance and security require measurement and threat-aware boundaries.

## Practical Guidance
- Measure user-visible performance before optimizing change detection or moving work to a worker.
- Use stable identity when rendering collections and reduce avoidable recomputation or DOM work.
- Treat route guards as navigation UX, not authorization; protect data and operations at the server.
- Review browser attack surfaces and use framework-safe rendering practices; do not bypass sanitization casually.

## Worked Example
For a slow large list, profile rendering first, use stable item identity and pagination/virtualization if appropriate, then compare. For a protected route, guard navigation and independently enforce permissions at the API.

## Watch For
A guard is not a security boundary. Performance changes that increase complexity without measured improvement are not wins. Check current Angular security guidance and APIs.

## Connects To
Learning Angular ch09 covers routing; ch15 discusses SSR and loading; ch26 suggests tests for protected workflows.