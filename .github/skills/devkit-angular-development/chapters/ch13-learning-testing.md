# Learning Angular, Chapter 13: Unit Testing Angular Applications

## Core Idea
Tests should verify observable behavior of Angular artifacts while controlling their dependencies. Components, services, pipes, directives, forms, and routing each have distinct useful test boundaries.

## Practical Guidance
- Test meaningful behavior and contracts, not framework internals or incidental implementation details.
- Replace external dependencies with focused stubs or spies when the test concerns the consumer.
- Cover asynchronous behavior and errors, not only the happy path.
- Keep test setup proportional; use integration or browser tests where isolated unit tests cannot establish the user-visible flow.

## Worked Example
For a component that submits a form, test invalid submission, successful service invocation, and displayed failure feedback. A service test separately verifies request mapping and error translation.

## Watch For
A test that only asserts a method was called may miss incorrect output or user-visible state. Keep framework and test-runner APIs aligned with the repository.

## Connects To
Effective Angular ch11 expands coverage to component, integration, and Cypress end-to-end tests.