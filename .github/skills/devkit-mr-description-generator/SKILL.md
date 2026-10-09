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
- GitLab traceability only when the provider is GitLab: project URL, Issue IID and Issue URL.
- Optional GitLab relationship mode: `related` (default) or `closes` (explicit confirmation only).

## Steps
1. Ask which repository provider is used: GitLab, GitHub, Azure DevOps or another provider.
2. Detect branch and infer the US identifier if present.
3. Read commit list from `origin/develop..HEAD`.
4. Locate the US implementation document.
5. If the provider is GitLab, read its local GitLab traceability block. If it is missing, ask
  whether to resolve it through `devkit-gitlab-backlog-us`; never invent an IID or URL and
  never publish a new Issue as part of MR generation.
6. If the provider is not GitLab, skip GitLab traceability lookup and preserve the generic
  MR/PR flow used previously.
7. For GitLab only, build `Related to #<IID>` by default. Use `Closes #<IID>` only when the
  user confirms that merging the MR must close the Issue.
8. Build grouped changes and fill `references/mr-template.md`, omitting conditional GitLab
  sections when the provider is not GitLab.
9. Save output under `docs/mr/<branch-slug>-mr.md`.

## Expected outputs
- A markdown MR/PR description with clear, generic review sections.
- Traceability between branch, commits and implementation notes.
- A GitLab Issue reference with IID and URL when remote traceability is available.

## Validation
- Output includes sections: "Que hace", "Por que", "Como probar", "Checklist".
- When the provider is GitLab and an Issue IID is available, output includes a "Referencias GitLab"
  section.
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
