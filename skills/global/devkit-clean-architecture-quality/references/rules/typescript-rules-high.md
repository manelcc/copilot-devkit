# Clean Architecture Quality Guidelines: TypeScript — HIGH

## TS_CA_101 — Keep dependencies directed toward application policy

- **Severity:** HIGH
- **Rule:** Domain and application policy must not depend directly on Angular UI, browser APIs, generated clients, or concrete transport and persistence implementations.
- **Evidence:** Cite the import or constructor dependency and map the source and target layers using file paths and symbols.
- **Recommendation:** Define a stable application-facing port and implement it in the outer adapter layer; keep Angular composition at the application boundary.
- **Reference:** Clean Architecture — Robert C. Martin, Chapter 22, “The Clean Architecture”.

## TS_CA_102 — Avoid circular feature dependencies

- **Severity:** HIGH
- **Rule:** Feature or domain modules must not form import cycles that couple independent application areas.
- **Evidence:** Provide the shortest verified cycle as a sequence of file imports.
- **Recommendation:** Move shared contracts to a lower-level module or invert the dependency through an explicit interface.
- **Reference:** [TypeScript module reference](https://www.typescriptlang.org/docs/handbook/modules/reference.html)

## TS_CA_103 — Keep transport and framework types out of policy contracts

- **Severity:** HIGH
- **Rule:** Application use cases and domain contracts must not expose `HttpRequest`, `HttpResponse`, Angular component types, DOM nodes, or generated transport DTOs as core policy models.
- **Evidence:** Cite the contract declaration and its consumers.
- **Recommendation:** Map external transport and framework models to stable application-owned input/output types at the adapter boundary.
- **Reference:** Clean Architecture — Robert C. Martin, Chapter 22, “The Clean Architecture”.
