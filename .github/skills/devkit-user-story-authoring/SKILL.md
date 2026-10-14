---
name: "devkit-user-story-authoring"
description: "Create or refine implementation-ready Agile user stories using functional, technical, or integration templates with testable acceptance criteria, INVEST, and Definition of Ready. Do not use for implementation, epics, or standalone test plans."
triggers:
  - "crea una US"
  - "redacta una historia de usuario"
  - "refina esta US"
  - "genera criterios de aceptación"
  - "prepara una US para planificación"
non_triggers:
  - "implementa esta historia de usuario"
  - "crea una épica completa"
  - "genera únicamente casos de prueba"
---

# Devkit User Story Authoring

## Purpose

Create focused, implementation-ready user stories that preserve the user or system value,
make acceptance criteria verifiable, and expose dependencies and risks before development.
Select one of three reusable templates instead of modifying this skill when the work type varies.

## When to use

- A team needs a new user story from an outcome, problem, or backlog item.
- An existing user story needs clearer scope, acceptance criteria, dependencies, or readiness.
- A functional, technical, or integration work item must be prepared for refinement or planning.

**Trigger phrases:**
- "Crea una US para permitir la sincronización de artefactos."
- "Refina esta historia de usuario antes del sprint."
- "Genera criterios de aceptación para esta integración."

## When NOT to use

- Do not use to implement an approved story; use the relevant stack implementation workflow.
- Do not use to define an epic, roadmap, or product requirements document; split that work into candidate stories first.
- Do not use for a test plan with no user-story scope; use the QA testcase workflow.

## Inputs

**Required context:**
- `objective`: problem to solve or outcome to enable.
- `beneficiary`: user persona, internal consumer, team, or system that receives the value.
- `value`: measurable or observable benefit expected after delivery.

**Optional context:**
- `epic`: related epic or initiative.
- `constraints`: business, regulatory, technical, security, or compatibility constraints.
- `dependencies`: work, teams, systems, decisions, or environments required beforehand.
- `repository_conventions`: existing user-story examples and destination path.
- `template`: `functional`, `technical`, or `integration`. Infer it only when the work type is unambiguous; otherwise ask.
- `tracker`: where the story lives when it is not GitLab (`taiga`, `jira`, …). When set, also export it as a manual work item.
- `validated_by`: person who validates the story; required only for the manual work item export.

## Steps

1. **Gather and clarify the outcome:**
   - Ask only for missing information needed to identify the beneficiary, need, value, scope boundaries, dependencies, and constraints.
   - Do not invent business facts, estimates, identifiers, or external contracts. List unknown decisions as pending validation.

2. **Select the template:**
   - Use [functional template](references/template-functional.md) for a capability experienced by a user or business consumer.
   - Use [technical template](references/template-technical.md) for an enabling concern such as infrastructure, security, migration, quality, or developer tooling.
   - Use [integration template](references/template-integration.md) for APIs, events, synchronization, or an external provider contract.
   - Read [user-story conventions](references/user-story-conventions.md) before drafting.

3. **Draft the user story:**
   - Write the title and the `Como / quiero / para` statement in outcome-oriented language.
   - Specify independently testable acceptance criteria using observable behavior, conditions, and expected results.
   - Add only solution detail necessary to establish the contract, constraints, or non-functional behavior. Keep implementation choices negotiable where possible.
   - Complete dependencies, risks, tests, INVEST, and Definition of Ready from known evidence. Mark unknown items explicitly.

4. **Review readiness:**
   - Verify that the story delivers a coherent, sprint-sized outcome and does not duplicate unrelated work.
   - Challenge acceptance criteria that are subjective, cannot be tested, or conceal multiple independent outcomes.
   - Split the story or document a blocker when it is not estimable or cannot be completed independently.

5. **Deliver the artifact:**
   - Present the completed Markdown and the selected template.
   - Save it only at the user-requested backlog location; preserve the repository naming and numbering convention.
   - Summarize assumptions, open decisions, and blockers separately from committed requirements.
   - If the story lives outside GitLab, export it with [manual work item](references/template-manual-work-item.md): add the front matter, ask the user for `validated_by` (never invent it), and hand off to `devkit-initialization-specialist` for `devtools workitem resolve --manual-file`.

## Expected outputs

- One Markdown user story based on the selected template.
- Optionally, the same story with the manual work item front matter for non-GitLab trackers.
- Testable, numbered acceptance criteria and focused test scenarios.
- An INVEST assessment, Definition of Ready, dependencies, risks, and unresolved decisions.
- A concise readiness verdict: `ready`, `ready with pending decisions`, or `not ready`.

## Validation

- [ ] The title, beneficiary, goal, and expected value are explicit.
- [ ] Every acceptance criterion is observable and independently verifiable.
- [ ] The scope matches exactly one selected template and can be completed within a sprint, or it is explicitly split.
- [ ] Dependencies, constraints, risks, and unknown decisions are distinguished.
- [ ] INVEST and Definition of Ready use evidence rather than assumed approval.
- [ ] The Markdown follows the target repository's local convention.

## Examples

### Example: integration user story for artifact synchronization

**Prompt from the user:**
> Crea una US para que un proyecto consumidor sincronice skills desde un repositorio DevKit mediante un manifest local. Debe detectar cambios, ofrecer dry-run y proteger cambios locales.

**Agent action:**
1. Selects the integration template because the outcome depends on a manifest, source repository, lock file, and consumer destination.
2. Drafts acceptance criteria for manifest parsing, artifact copying, dry-run, local-change confirmation, error behavior, and idempotent synchronization.
3. Documents the CLI-base dependency, the unresolved lock-file versioning decision, functional test cases, INVEST assessment, and Definition of Ready.
4. Returns the Markdown story with a `ready with pending decisions` verdict until the lock-file policy is agreed.