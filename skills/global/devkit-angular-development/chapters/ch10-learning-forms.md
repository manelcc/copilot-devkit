# Learning Angular, Chapter 10: Collecting User Data with Forms

## Core Idea
Angular offers template-driven and reactive form models for capturing and validating user input. Form state includes values, validity, and interaction status, not merely DOM fields.

## Practical Guidance
- Prefer template-driven forms for straightforward forms with limited dynamic structure.
- Prefer reactive forms when controls, validation, dynamic composition, or programmatic state transitions are substantial.
- Keep validation rules close to the form model and present actionable errors at the right time.
- Treat client validation as usability support; validate again on the server.

## Worked Example
For a multi-field registration form, define controls and validators explicitly, group related fields, and disable submission until the form is valid and a request is not already pending. Display field errors after interaction or submit according to the product's UX.

## Watch For
Duplicating validation logic in templates and component code makes behavior inconsistent. Dynamic forms should be driven by a well-defined schema rather than ad hoc mutation.

## Connects To
Effective Angular ch04 compares template-driven, reactive, and dynamic approaches in a reusable form scenario.