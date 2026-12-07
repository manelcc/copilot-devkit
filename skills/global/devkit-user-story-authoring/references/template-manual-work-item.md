# Manual Work Item Export

Use this output mode when the user story lives outside GitLab (Taiga, Jira, Azure Boards, or
another tracker) and the agentic runtime must resolve it with
`devtools workitem resolve --manual-file <file>`. It wraps one validated story
(functional, technical, or integration template) with a YAML front matter. It is an output
mode, not a fourth story template.

```markdown
---
id: US-[ID]
title: [Same title as the story heading]
source: [taiga | jira | azure-boards | other tracker name]
validated_by: [Person who confirmed the story is current]
url: [Optional link to the story in the tracker]
state: [Optional tracker state]
updated_at: [Optional ISO date of the last tracker update]
labels: [Optional list]
---
# US-[ID] - [Title]

...story body from the selected template...

## Criterios de aceptación

1. Dado ..., cuando ..., entonces ...
```

## Rules

- `id`, `title`, `source`, and `validated_by` are mandatory; the runtime rejects the file when any is missing.
- `id` is the story identifier in the tracker. Keep it equal to the `US-[ID]` in the heading.
- `validated_by` must be given by the user. Never infer it, never fill it with the agent name, and do not mark the story as validated on the user's behalf.
- Keep the `## Criterios de aceptación` heading and numbered items exactly as in the templates; the runtime parses acceptance criteria from that section. A story without criteria fails the gate.
- Save the file where the user asks (suggested: `docs/user-stories/US-[ID].md` in the consumer project).
- Do not include secrets or tracker tokens.
- After saving, hand off to `devkit-initialization-specialist`, which runs `devtools workitem resolve --manual-file <file> --evidence`.
