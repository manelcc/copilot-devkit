# Learning Angular, Chapter 4: Enriching Applications Using Pipes and Directives

## Core Idea
Pipes transform values for presentation; directives add reusable behavior to elements or templates. Both extend templates, but should have distinct, understandable responsibilities.

## Practical Guidance
- Use built-in pipes for common display transformations and custom pipes for deterministic, reusable presentation logic.
- Understand purity and change detection before writing an impure pipe; repeated reevaluation can be costly.
- Use attribute directives to enhance an existing element and structural/template mechanisms when controlling rendered content.
- Keep directives focused and let inputs configure behavior.

## Worked Example
Format a timestamp for display through an appropriate date pipe. If a visual rule must be reused across unrelated components, express it as a focused directive rather than repeating event and style wiring.

## Watch For
Sorting or filtering large collections repeatedly inside a template can obscure cost and behavior. Move substantial computation to an explicit state/data transformation and profile it.

## Connects To
Effective Angular ch03 covers reuse, composition, performance considerations, and animations for these template extensions.