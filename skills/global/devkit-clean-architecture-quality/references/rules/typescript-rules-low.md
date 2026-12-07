# Clean Architecture Quality Guidelines: TypeScript — LOW

## TS_CA_301 — Keep module boundaries discoverable

- **Severity:** LOW
- **Rule:** Feature, application, and adapter responsibilities should be identifiable from public exports and module organization.
- **Evidence:** Cite ambiguous exports or paths and the concrete consumer confusion or dependency coupling they cause.
- **Recommendation:** Use explicit entry points and keep implementation-only symbols private to their feature.
- **Reference:** [TypeScript modules](https://www.typescriptlang.org/docs/handbook/modules.html)

## TS_CA_302 — Avoid unnecessary abstraction layers

- **Severity:** LOW
- **Rule:** Do not add wrappers, facades, or interfaces that merely forward calls without isolating a real dependency or enabling a required variation.
- **Evidence:** Show the pass-through chain and confirm it adds no policy, boundary, or independent behavior.
- **Recommendation:** Remove redundant indirection or document the specific boundary it protects.
- **Reference:** Clean Architecture — Robert C. Martin, Chapter 22, “The Clean Architecture”.
