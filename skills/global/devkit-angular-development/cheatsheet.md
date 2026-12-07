# Angular Decision Cheatsheet

| Situation | Prefer | Because | Reconsider when |
|---|---|---|---|
| State belongs to one view | Local component state / Signals | Minimal coordination and clear ownership | Other features need coordinated transitions |
| Async events, cancellation, combination | RxJS Observable composition | Temporal behavior is explicit | The value is only a synchronous current value |
| Complex shared state/workflows | Evaluate NgRx behind a facade | Explicit transitions and tooling can help teams | State is small or only local |
| Simple static form | Template-driven form | Less setup | Dynamic controls or programmatic rules emerge |
| Complex/dynamic form | Reactive form | Explicit control tree and validation | Complexity does not justify the extra model |
| Small independent app | Simple workspace | Avoids premature infrastructure | Shared apps/libraries or teams create real coordination needs |
| Multiple related apps/libraries | Evaluate monorepo + Nx | Sharing and coordinated tooling may help | Isolation, release cadence, or ownership favor polyrepos |
| Reusable child interaction | Inputs down, outputs up | Explicit parent-child contract | Consumers are not in a direct ownership tree |
| Protected route | Guard for navigation UX plus server authorization | Browser code is not a security boundary | Never omit API-side authorization |
| Slow UI | Measure, then optimize hot path | Avoids speculative complexity | New measurements show a changed bottleneck |
| Content-heavy initial page | Evaluate SSR/prerender | HTML can arrive before client rendering | Runtime cost or data freshness outweighs benefit |
| Repeated component behavior | Focused directive/pattern | Reuse has demonstrated value | Abstraction is used once or hides too much |

## Fast Rules

- If a new abstraction has no second use or boundary pressure, keep it local until the need is real.
- If an Observable represents one current synchronous value, ask whether a Signal is simpler; if it represents time, cancellation, or composition, keep the stream model.
- If UI code knows endpoint details, move transport concerns to a data service/adapter.
- If a route guard is the only authorization check, the system is insecure; enforce permissions at the backend.
- If client validation is the only validation, input is not protected; validate at the server too.
- If a performance fix has no baseline or post-change measurement, its benefit is unproven.
- If an Angular/Nx/library API comes from these books, check current official docs before using it: the sources target Angular 17.1/19 and Nx 18.