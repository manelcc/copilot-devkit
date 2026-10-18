# Effective Angular, Chapter 11: Testing Angular Applications

## Core Idea
Unit, component, integration, and end-to-end tests provide different confidence at different costs. The book uses Jest for unit tests and Cypress for browser flows, with fixtures and page objects.

## Practical Guidance
- Test logic and isolated contracts at unit scope; test component behavior with realistic dependencies where integration matters.
- Reserve browser E2E coverage for critical user journeys and cross-boundary behavior.
- Use fixtures to make test data intentional and page objects only where they reduce meaningful UI duplication.
- Keep test assertions aligned with user-visible behavior and important failure paths.

## Worked Example
Cover one checkout journey end to end, while unit-testing price calculations and service mapping separately. This avoids duplicating every low-level assertion in a slow browser suite.

## Watch For
Excessive mocks can make tests pass despite broken integration; excessive E2E tests make feedback slow and brittle. Match tools and syntax to the current project.

## Connects To
Learning Angular ch13 covers focused unit tests; ch27 covers build and delivery checks.