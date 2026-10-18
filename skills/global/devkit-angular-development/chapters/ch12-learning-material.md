# Learning Angular, Chapter 12: Introduction to Angular Material

## Core Idea
Angular Material supplies reusable UI components aligned with Material Design. It can accelerate consistent interfaces, but component choice and theming still need to fit the product.

## Practical Guidance
- Add only the components and styling conventions the product needs; avoid adopting a design system by default.
- Apply a coherent theme and ensure interactive components retain accessible names, focus behavior, and keyboard support.
- Use established components for controls, navigation, layout, tables, overlays, and notifications when they match requirements.
- Check library compatibility and theming APIs for the project's Angular version.

## Worked Example
For a confirmation flow, use an accessible dialog with a clear title, consequence, cancel path, and explicit confirm action. Return the decision to the caller rather than letting the dialog mutate unrelated page state.

## Watch For
Visual consistency does not guarantee accessibility or usability. Avoid using a modal for information that can be presented inline.

## Connects To
Effective Angular ch10 adds localization and accessibility considerations to UI composition.