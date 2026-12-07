# Learning Angular, Chapter 11: Handling Application Errors

## Core Idea
Errors can arise from runtime code, HTTP calls, or framework usage. Good handling makes failures visible and recoverable without hiding diagnostic context.

## Practical Guidance
- Handle expected failures at the boundary that can respond meaningfully, such as a page handling a failed load.
- Use centralized handling for genuinely cross-cutting reporting, but preserve local recovery choices.
- Distinguish authentication expiry, authorization denial, validation failure, network failure, and unexpected server errors.
- Show users safe, actionable messages; retain technical detail only in appropriately protected diagnostics.

## Worked Example
When a protected API returns an unauthenticated response, coordinate the application’s session-expiry flow once, preserve a safe return destination, and avoid retry loops. A forbidden response should not be treated as permission to re-authenticate repeatedly.

## Watch For
Swallowing errors or returning plausible fallback data can make a broken state look successful. Never log secrets or sensitive response bodies while troubleshooting.

## Connects To
Effective Angular ch09 discusses attack surfaces and security; ch26 covers tests for failure behavior.