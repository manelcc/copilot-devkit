---
name: devkit-angular-development
description: "Knowledge base combining Learning Angular, Fifth Edition (Angular 19) and Effective Angular (Angular 17, Nx 18). Use when building, structuring, testing, securing, optimizing, or deploying Angular applications, or when comparing the books' approaches."
triggers:
  - "aplica buenas prácticas de Angular"
  - "ayúdame a diseñar una aplicación Angular escalable"
  - "consulta los libros Learning Angular y Effective Angular"
  - "decide entre Signals, RxJS y NgRx en Angular"
non_triggers:
  - "migraciones de Angular que requieran instrucciones oficiales actuales sin verificarlas"
  - "arquitectura backend no relacionada con clientes Angular"
---

# Angular Development

## Purpose

This skill turns two Angular books into an actionable reference for implementation and design decisions. It combines the progressive framework coverage of *Learning Angular*, Fifth Edition, with the architecture, scale, and production practices of *Effective Angular*. It favors the least complex design that meets the application's actual scale and makes version-sensitive guidance explicit.

## When to use

- Implementing Angular components, services, forms, routing, HTTP, or tests.
- Choosing application boundaries, workspace structure, reactive state, or design patterns.
- Reviewing performance, security, accessibility, localization, or production readiness.
- Looking up the source chapters in either book for additional context.

**Trigger phrases:**
- "ayúdame a aplicar Angular de forma escalable"
- "qué patrón recomienda la skill para Angular"
- "compara RxJS, Signals y NgRx para este caso"

## When NOT to use

- For current Angular migration instructions, security advisories, or API details without checking the current official Angular documentation.
- For backend architecture decisions or framework-agnostic TypeScript questions unrelated to Angular.
- For claims that require details not represented in these two books; say what is missing instead of guessing.

## Inputs

**Contexto requerido:**
- `goal`: the behavior, design decision, or code to implement or review.

**Contexto opcional:**
- `angular_version`: the project's Angular version; if absent, first inspect its package manifest.
- `scale_and_constraints`: app/workspace size, team boundaries, delivery, performance, and testing constraints.
- `source_topic`: a book chapter or concept to consult.

## Steps

1. **Establish project facts:** identify Angular, TypeScript, and relevant library versions from the repository; distinguish observed facts from assumptions.
2. **Select the smallest fitting approach:** use the chapter index and decision guides to choose a framework feature or pattern; avoid introducing Nx, NgRx, facades, or extra layers without a concrete need.
3. **Check version sensitivity:** the source books describe Angular 19 and Angular 17.1 respectively, with Nx 18 and older ecosystem versions. Verify current APIs and commands against official documentation before presenting them as current.
4. **Apply the approach:** keep UI, application logic, and data access responsibilities clear; describe alternatives and their trade-offs when the choice depends on scale or constraints.
5. **Validate:** follow the project’s tests, lint, build, accessibility, and security checks. Do not infer that a book example is production-ready without checking its context.
6. **Trace the guidance:** point to the relevant chapter(s) and identify when a recommendation is a synthesis across both books rather than a direct rule from one source.

## Expected outputs

- An implementation or decision recommendation with assumptions, trade-offs, and version caveats.
- Relevant chapter links from `chapters/` and quick decision aids from `cheatsheet.md` or `patterns.md`.
- Verification steps appropriate to the project, including current official documentation checks for version-sensitive guidance.

## Validation

- [ ] Project and source versions are distinguished from current Angular versions.
- [ ] The proposed architecture is proportional to the stated scale and constraints.
- [ ] Important recommendations have a relevant source chapter or are labeled as synthesis.
- [ ] Version-sensitive APIs and security guidance are checked against current official documentation.
- [ ] Relevant project quality checks are identified and run when implementation is requested.

## Examples

### Choose state management for a feature

**Prompt del usuario:**
> "Esta pantalla tiene un filtro local y carga resultados del backend. ¿Necesito NgRx?"

**Acción del agente:**
1. Inspect project version and whether the state is local to one view or shared across features.
2. Prefer component state or Signals for local synchronous state; use RxJS for asynchronous streams and composition.
3. Recommend NgRx only if shared state complexity, workflows, team coordination, or traceability justify its overhead; verify the APIs for the project's Angular version.

## Source map

- [Chapter index](chapters/README.md) — 27 chapters across both books, with source edition and scope.
- [Overview](references/overview.md) — how the knowledge areas relate.
- [Glossary](glossary.md) — terminology and chapter references.
- [Patterns](patterns.md) — practical techniques and trade-offs.
- [Cheatsheet](cheatsheet.md) — decision rules for common Angular choices.

## Scope and limits

Sources: Aristeidis Bampakos, *Learning Angular*, Fifth Edition (2024, Angular 19); Roberto Heckers, *Effective Angular* (2024; its preface describes Angular 17.1, Nx 18.0.7, TypeScript 5.3.3, Cypress 13, and Jest 29.4.1). This skill is a paraphrased study aid, not a substitute for either book or for current official documentation. Its PDF text was extracted with `pdftotext`, not a layout-aware parser, so code and tables may have lost formatting. No long passages are reproduced.