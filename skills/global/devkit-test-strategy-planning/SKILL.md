---
name: "devkit-test-strategy-planning"
description: "Propose smoke-test and end-to-end test suites from the full scope of a backlog, identifying critical paths and cross-story flows that span multiple user stories. Do not use for unit or regression test cases of a single story, or for implementation."
triggers:
  - "genera el smoke test del backlog"
  - "propone tests e2e para el release"
  - "qué flujos críticos deberíamos cubrir en e2e"
  - "diseña la estrategia de pruebas del backlog"
non_triggers:
  - "genera casos de prueba unitarios de esta US"
  - "crea un plan de regresión para una historia"
  - "implementa los tests"
---

# Devkit Test Strategy Planning

## Purpose

Analyze the full scope of a planned or prioritized backlog to propose a smoke-test suite
(critical happy paths that must pass before any release) and an end-to-end test suite
(flows that cross multiple user stories or components). This complements per-story test
case generation, which stays scoped to a single US.

## When to use

- A backlog has been planned or prioritized and the team needs release-level test coverage.
- Multiple user stories combine into a user-facing flow that no single story's test cases cover.
- A team needs to decide what must run on every build (smoke) versus what runs before a release (E2E).

**Trigger phrases:**
- "Con este backlog de 10 US, ¿qué smoke tests deberíamos automatizar?"
- "Propón los escenarios E2E que cubran el flujo completo de onboarding."
- "¿Qué pruebas de extremo a extremo faltan para este release?"

## When NOT to use

- Do not use to generate unit or regression test cases scoped to one user story; use the QA testcase workflow.
- Do not use to implement test automation code; hand off to the relevant stack expert or orchestrator.
- Do not use when only a single, standalone story is in scope; a per-story test plan is enough.

## Inputs

**Required context:**
- `backlog_scope`: the full set of user stories or epics in scope (planned or prioritized).
- `release_goal`: what the release or milestone is meant to deliver.

**Optional context:**
- `existing_smoke_suite`: current smoke tests, to avoid duplication and detect gaps.
- `critical_flows`: known business-critical flows the team already recognizes.
- `environments`: target environments (staging, production) if it affects scenario design.

## Steps

1. **Identify critical paths:**
   - From the backlog scope, extract the flows a user or system must be able to complete without failure.
   - Prioritize flows tied to revenue, compliance, authentication, or data integrity.

2. **Design the smoke suite:**
   - Select the minimum set of happy-path scenarios that prove the system is not fundamentally broken.
   - Keep smoke scenarios fast and independent from edge cases; one scenario per critical path.

3. **Design the E2E suite:**
   - Identify flows that span two or more user stories (e.g., signup story + purchase story).
   - Write scenarios in terms of user-observable behavior across the whole flow, not per-component checks.
   - Include at least one negative or failure-recovery scenario per critical cross-story flow.

4. **Map coverage to the backlog:**
   - Show which user stories are covered by which smoke or E2E scenario.
   - Flag user stories in scope that have no smoke or E2E coverage and justify whether that gap is acceptable.

5. **Deliver the strategy:**
   - Present the smoke suite and E2E suite as separate, labeled lists with linked user stories.
   - Summarize coverage gaps and open decisions (e.g., environments, data setup needs).

## Expected outputs

- A smoke-test suite: minimal, fast, happy-path scenarios covering critical paths.
- An E2E-test suite: cross-story flows with at least one failure scenario per flow.
- A coverage map linking each proposed scenario to the user stories it exercises.
- A list of backlog items without smoke or E2E coverage, with a rationale for the gap.

## Validation

- [ ] Every smoke scenario maps to a critical path (revenue, auth, compliance, or data integrity).
- [ ] Every E2E scenario spans two or more user stories or components; single-story flows stay out of this suite.
- [ ] Each E2E flow includes at least one negative or failure-recovery scenario.
- [ ] Coverage gaps are explicit, not implied.

## Examples

### Example: release-level test strategy for an onboarding + payments backlog

**Prompt from the user:**
> Tenemos un backlog priorizado con 6 US: registro, verificación de email, KYC, alta de método de pago, primera compra y notificaciones. Propón el smoke test y los E2E del release.

**Agent action:**
1. Identifies "registro → verificación → KYC → alta de pago → primera compra" as the critical cross-story flow.
2. Proposes a smoke suite: registration succeeds, login succeeds, payment method can be added, a purchase completes.
3. Proposes an E2E suite: full onboarding-to-purchase happy path, plus a failure scenario where KYC is rejected and the user cannot proceed to payment.
4. Maps each scenario to the 6 user stories and flags that "notificaciones" has no dedicated E2E coverage, recommending it be added to the purchase-completion scenario.
