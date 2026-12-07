# Learning Angular, Chapter 15: Optimizing Application Performance

## Core Idea
Performance includes rendering, resource loading, JavaScript payload, and user-perceived web vitals. SSR, hydration, image optimization, and deferred views address different parts of that cost.

## Practical Guidance
- Measure representative user journeys and identify whether the bottleneck is startup, rendering, network, or interaction.
- Use SSR or prerendering when initial content, discoverability, or perceived loading justifies operational complexity.
- Optimize images and defer non-critical UI where the interaction model permits it.
- Validate hydration behavior and avoid duplicate work between server and browser.

## Worked Example
For a content-heavy landing route, compare client-only rendering with prerendering using real startup and indexing requirements. For an authenticated dashboard, first measure bundle and data-loading costs before adding SSR.

## Watch For
SSR is not a universal speed switch: it adds server/runtime constraints and can duplicate data work. Confirm current support and APIs for the exact Angular version.

## Connects To
Effective Angular ch09 focuses on change detection and runtime cost; ch12 covers build output.