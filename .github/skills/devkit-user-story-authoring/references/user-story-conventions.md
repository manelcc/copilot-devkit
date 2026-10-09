# User Story Conventions

## Repository-aligned structure

Follow the local shape exemplified by the user stories under
`docs/implementation/user-stories/` when a destination repository provides one.

1. A title with the story identifier and an outcome-oriented summary.
2. The `Como / quiero / para` statement.
3. Start requirements, when the work needs explicit prerequisites.
4. Numbered acceptance criteria written as externally observable results.
5. Technical notes or functional solution details only to clarify contracts and constraints.
6. An INVEST assessment with evidence for each dimension.
7. Related epic and priority, if known.
8. Dependencies, restrictions, risks, pending decisions, and blockers.
9. Focused quality checklist and test cases.
10. A Mermaid flow or sequence diagram when a flow, lifecycle, or integration needs clarification.
11. Definition of Ready prerequisites.

## Writing rules

- Keep the story outcome-focused: `Como [beneficiario], quiero [objetivo], para [valor]`.
- A technical story may name a developer, operator, support engineer, consuming system, or delivery team as beneficiary. Do not fabricate an end-user persona.
- Use an acceptance criterion for one behavior. Prefer `Given / When / Then` wording where it makes conditions clearer.
- State measurable thresholds only when the source provides them. Otherwise request or record the decision.
- Do not turn implementation tasks into criteria unless they are externally required constraints.
- Distinguish a dependency or open decision from an acceptance criterion. The former may block readiness; it is not proof of completed behavior.
- Do not claim that DoR checks are complete without the required evidence or decision.

## Reference quality checks

Use INVEST as a review aid:

| Dimension | Evidence to seek |
|---|---|
| Independent | Dependencies are explicit and can be scheduled or mocked. |
| Negotiable | Outcome and constraints are fixed; incidental implementation remains open. |
| Valuable | The beneficiary and their expected value are clear. |
| Estimable | Scope, risks, constraints, and interfaces are sufficient to estimate. |
| Small | The outcome can fit the team's sprint horizon, or is proposed for splitting. |
| Testable | Each criterion can be confirmed through a test, observation, or agreed review. |