# Effective Angular, Chapter 10: Localization and Accessibility

## Core Idea
Internationalization, localization, and accessibility are product requirements that affect templates, formats, interaction, and content. The book demonstrates Transloco and covers accessible Angular interfaces.

## Practical Guidance
- Separate translatable copy from code and support locale-specific date, number, and currency formatting.
- Plan language changes and translation loading as part of application behavior, not a final string replacement task.
- Use semantic HTML first; add ARIA only when native semantics do not express the needed role or state.
- Ensure keyboard operation, visible focus, meaningful labels, and appropriate focus management.

## Worked Example
For a localized form, translate labels and errors, format values for the selected locale, and verify the flow with keyboard-only interaction and a screen reader.

## Watch For
Adding `tabindex` or ARIA attributes does not automatically make a control accessible. Avoid hard-coded formats and verify the current translation library's APIs.

## Connects To
Learning Angular ch12 covers UI components; ch19 discusses forms and validation.