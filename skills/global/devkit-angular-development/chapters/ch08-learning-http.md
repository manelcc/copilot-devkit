# Learning Angular, Chapter 8: Communicating with Data Services over HTTP

## Core Idea
An HTTP client connects application behavior to remote APIs. CRUD operations, request configuration, authentication, authorization, and error handling should be expressed at clear boundaries.

## Practical Guidance
- Centralize API communication in services instead of scattering request construction across templates and components.
- Model loading, success, empty, and failure states; HTTP is asynchronous and can fail independently of UI rendering.
- Keep authentication credentials out of logs and avoid assuming that client-side authorization replaces server enforcement.
- Use request interception for genuinely cross-cutting concerns, and verify current APIs and security practices.

## Worked Example
Expose a typed `loadProducts` operation from a data service. The page coordinates its result with view state, while the service owns endpoint details and maps transport data to the application's model.

## Watch For
Treating a successful client-side route or hidden control as access control is not authorization. The backend must validate every protected operation.

## Connects To
Effective Angular ch06 covers a generic HTTP service and adapter; ch09 adds security concerns.