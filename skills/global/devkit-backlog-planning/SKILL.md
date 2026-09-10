---
name: "devkit-backlog-planning"
description: "Plan and prioritize a backlog of user stories from an epic, roadmap item, or set of candidate stories, producing sequencing, dependency mapping, and prioritization rationale. Do not use to draft a single user story, implement code, or generate test cases."
triggers:
  - "planifica el backlog"
  - "prioriza estas US"
  - "ordena el backlog por prioridad"
  - "qué US debería ir primero"
  - "organiza el roadmap en sprints"
non_triggers:
  - "crea una única US"
  - "implementa esta historia de usuario"
  - "genera casos de prueba"
---

# Devkit Backlog Planning

## Purpose

Turn a set of candidate user stories or an epic into a prioritized, sequenced backlog with
explicit dependencies, risk flags, and a documented prioritization rationale. Complements
`devkit-user-story-authoring`, which drafts individual stories, by operating at the
whole-backlog level.

## When to use

- A team has multiple candidate user stories (drafted or raw ideas) and needs an execution order.
- An epic must be decomposed and its resulting stories sequenced across sprints or releases.
- Stakeholders need a prioritization rationale (value, effort, risk, dependency) before committing capacity.

**Trigger phrases:**
- "Prioriza este backlog de 12 US para el próximo trimestre."
- "¿En qué orden deberíamos implementar estas historias?"
- "Organiza estas US en sprints teniendo en cuenta dependencias."

## When NOT to use

- Do not use to draft or refine a single user story; use `devkit-user-story-authoring`.
- Do not use to generate unit, smoke, or regression test cases for one story; use the QA testcase workflow.
- Do not use to propose smoke or E2E coverage across the whole backlog; use `devkit-test-strategy-planning`.

## Inputs

**Required context:**
- `backlog_items`: list of user stories or candidate items (drafted or summarized).
- `objective`: the release, sprint, or business goal driving the prioritization.

**Optional context:**
- `capacity`: team capacity or sprint length, if a sequencing across sprints is requested.
- `prioritization_method`: `value-effort`, `WSJF`, `MoSCoW`, or team default. Ask if not specified and more than one method could apply.
- `known_dependencies`: technical or business dependencies already identified.
- `constraints`: deadlines, compliance dates, or external commitments.

## Steps

1. **Normalize the backlog:**
   - For each item, extract title, beneficiary, value statement, and any existing acceptance criteria.
   - Flag items that are not yet INVEST-ready and note what is missing (do not block planning on this; document it).

2. **Map dependencies:**
   - Identify blocking relationships between items (technical sequencing, shared components, external systems).
   - Represent the dependency graph as a Mermaid `flowchart TD` when it materially affects sequencing.

3. **Score and prioritize:**
   - Apply the selected or inferred prioritization method consistently across all items.
   - Make the scoring criteria explicit (e.g., business value 1-5, effort T-shirt size, risk level).
   - Surface items that score high value but are blocked, and call out the trade-off.

4. **Sequence the backlog:**
   - Order items respecting dependencies first, then priority score.
   - If `capacity` is provided, group items into sprints/releases; otherwise, produce a single ordered list.

5. **Deliver the plan:**
   - Present the ordered backlog with score, dependencies, and rationale per item.
   - List assumptions, unresolved dependencies, and items needing further refinement before commitment.

## Expected outputs

- A prioritized, sequenced list of backlog items with explicit rationale per item.
- A dependency map (table or Mermaid diagram) when dependencies affect ordering.
- Open risks, unresolved dependencies, and items flagged as not INVEST-ready.

## Validation

- [ ] Every item has a documented priority score and the scoring criteria are stated.
- [ ] Dependencies are explicit and the sequence respects them (no item is scheduled before a blocker).
- [ ] Items that are not ready for planning are flagged, not silently reordered.
- [ ] The prioritization method used is named and applied consistently.

## Examples

### Example: prioritizing a payments-epic backlog

**Prompt from the user:**
> Tenemos 8 US candidatas para el nuevo módulo de pagos. Prioriza el backlog para el próximo trimestre, sabiendo que el equipo tiene capacidad para 3 US por sprint.

**Agent action:**
1. Normalizes the 8 items, flagging 2 that lack testable acceptance criteria.
2. Builds a dependency map showing the "payment gateway integration" story blocks 3 others.
3. Scores items using value-effort, since no method was specified.
4. Sequences items into sprints respecting the 3-per-sprint capacity and the dependency blocker.
5. Returns the plan with rationale, flags the 2 stories needing refinement before they can be scheduled with confidence.
