# Effective Angular, Chapter 5: Creating Dynamic Angular Components

## Core Idea
Content projection, template references, and dynamic component rendering support configurable composition. They are useful when a reusable container must host caller-defined content or components selected at runtime.

## Practical Guidance
- Use content projection for caller-owned markup and slots; keep the receiving component responsible for layout and stable behavior.
- Use template references for reusable chunks whose context and lifetime are clear.
- Render a component dynamically when the component type is genuinely selected at runtime, not merely to avoid ordinary template composition.
- Lazy-load dynamic content when its cost and usage pattern justify the complexity.

## Worked Example
A dashboard widget host can map a validated widget kind to an allowed component and provide typed inputs. Avoid loading arbitrary component classes from untrusted data.

## Watch For
Dynamic rendering makes ownership, inputs, destruction, and dependency scope less obvious. Test lifecycle and cleanup, and check APIs such as `ngComponentOutlet` against the active Angular version.

## Connects To
Learning Angular ch03 establishes component boundaries; ch12 covers dialog and overlay compositions.