---
name: devkit-mr-description-generator
description: >
  Generate an MR/PR description from branch commits and user-story context, asking for the
  repository provider and adding GitLab Issue references only when GitLab is selected.
triggers:
  - "generate mr description"
  - "prepare merge request"
  - "open pull request"
  - "close user story"
non_triggers:
  - "merge branch"
  - "create commits"
  - "run architecture audit"
applyTo:
  - "**/*"
---

# MR Description Generator

## Purpose
Create a reusable MR/PR description from branch history and implementation docs, using a project-agnostic template.

## When to use
- Just before opening an MR/PR.
- When the branch has atomic commits ready for review.
- When user asks to prepare closure documentation for a US.

## When NOT to use
- To merge branches automatically.
- To generate commits.
- To run code quality gates.

## Inputs
- Active branch name.
- Commits since `origin/develop`.
- User story implementation document (if available).
- Repository provider: GitLab, GitHub, Azure DevOps or other.
- GitLab traceability only when the provider is GitLab: project URL, Work Item IID and Work Item URL.
- Optional GitLab relationship mode: `related` (default) or `closes` (explicit confirmation only).

## Steps
1. Determine the provider from the active project's environment configuration or the context supplied by
   the caller. Ask which provider is used only when it cannot be determined.
2. Detect branch and infer the US identifier if present.
3. Read commit list from `origin/develop..HEAD`.
4. Locate the US implementation document.
5. If the provider is GitLab, read its local GitLab traceability block or the resolved work-item
   data supplied by the active run. If either the project-scoped IID or Work Item URL is missing,
   ask whether to resolve traceability through `devkit-gitlab-backlog-us`; never infer either value
   from the branch, invent an IID or URL, or publish a new Issue as part of MR generation. Do not
   generate the description until GitLab traceability is available.
6. If the provider is not GitLab, skip GitLab traceability lookup and preserve the generic
  MR/PR flow used previously.
7. For GitLab only, build `Related to #<IID>` by default. Use `Closes #<IID>` only when the
  user confirms that merging the MR must close the Issue.
8. Build grouped changes and fill `references/mr-template.md`, omitting conditional GitLab
  sections when the provider is not GitLab.
9. Save output under `docs/mr/<branch-slug>-mr.md`.

## GitLab reference format

When complete GitLab traceability is available, fill the template with the project slug, Work Item IID
and the exact Work Item URL from the traceability source. Render the link as
`Work item: [<project-slug>#<IID>](<work-item-url>)`, for example
`Work item: [product-backlog#41](https://gitlab.com/mycardiochef/backend-microservices/product-backlog/-/work_items/41)`.
Keep the separate `Related to #<IID>` quick action in the same section. Do not substitute an
Issue IID with an internal database UUID or reconstruct a missing URL.

## Expected outputs
- A markdown MR/PR description with clear, generic review sections.
- Traceability between branch, commits and implementation notes.
- A GitLab Issue reference with IID and URL when remote traceability is available.

## Validation
- Output includes sections: "Que hace", "Por que", "Como probar", "Checklist".
- When the provider is GitLab, output includes a "Referencias GitLab" section with a linked
  `Work item: [project#IID](URL)` reference and the `Related to #IID` quick action.
- If GitLab traceability is missing, generation is blocked until the IID and URL are resolved.
- When the provider is not GitLab, output contains no GitLab-specific section, placeholder or
  quick action.
- The GitLab quick action is `Related to #IID` by default; `Closes #IID` requires explicit confirmation.
- No project-specific paths or fixed platform assumptions.
- File renders correctly in markdown viewers.

## Examples
- "Generate MR description for current branch."
- "Prepare PR summary from commits and US notes."
- "Generate the MR description. This repository uses GitLab and the Issue IID is 123."
- "Generate the PR description. This repository uses GitHub; keep the generic flow."
