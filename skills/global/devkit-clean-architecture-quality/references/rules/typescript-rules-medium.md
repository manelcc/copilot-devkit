# Clean Architecture Quality Guidelines: TypeScript — MEDIUM

## TS_CA_201 — Keep UI components out of data-access responsibilities

- **Severity:** MEDIUM
- **Rule:** Angular components should not own reusable HTTP, persistence, or cross-screen application workflows.
- **Evidence:** Identify the component method and the external effects or reuse that make the responsibility broader than view coordination.
- **Recommendation:** Move data access or reusable orchestration into an injectable adapter or application service with a focused contract.
- **Reference:** [Angular style guide](https://angular.dev/style-guide)

## TS_CA_202 — Keep framework initialization at the composition boundary

- **Severity:** MEDIUM
- **Rule:** Application policy modules should not initialize the Angular platform, global providers, router, or browser runtime.
- **Evidence:** Cite framework initialization calls and the policy module importing them.
- **Recommendation:** Keep provider wiring and bootstrap in the application composition root.
- **Reference:** [Angular application configuration](https://angular.dev/guide/di/dependency-injection)

## TS_CA_203 — Validate external data before treating it as domain data

- **Severity:** MEDIUM
- **Rule:** Values from HTTP, browser storage, URL parameters, or JavaScript interop must be validated or narrowed before entering application policy.
- **Evidence:** Trace an external value to a policy operation and show the missing validation or narrowing step.
- **Recommendation:** Validate at the adapter boundary and map the result to an application-owned type.
- **Reference:** [TypeScript narrowing](https://www.typescriptlang.org/docs/handbook/2/narrowing.html)
