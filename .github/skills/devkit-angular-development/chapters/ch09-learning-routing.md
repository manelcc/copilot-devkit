# Learning Angular, Chapter 9: Navigating through Applications with Routing

## Core Idea
The router maps URLs to application views and supports parameters, child routes, guards, resolvers, and lazy loading. Route structure is part of the application's navigation and loading design.

## Practical Guidance
- Use route configuration to express page hierarchy and stable URL semantics.
- Distinguish path parameters identifying a resource from query parameters refining a view.
- Lazy-load substantial route areas when it improves initial loading and ownership boundaries.
- Guards can control client navigation, but they do not secure backend data or operations.
- Use resolvers when pre-activation data loading materially simplifies the view; otherwise keep loading states in the page flow.

## Worked Example
Model `/orders/:orderId` as a detail route and `?status=open` as a filter. The detail page handles not-found and load failure explicitly; the API independently authorizes access.

## Watch For
Overly nested routes and eager preloading can increase complexity or download work the user never needs.

## Connects To
Effective Angular ch02 covers router features; ch09 applies guards in a broader security context.