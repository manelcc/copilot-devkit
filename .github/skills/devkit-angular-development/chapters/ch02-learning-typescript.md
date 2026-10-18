# Learning Angular, Chapter 2: Introduction to TypeScript

## Core Idea
Angular code relies on JavaScript runtime behavior plus TypeScript's static modeling. Types, functions, classes, modules, interfaces, generics, and utility types make contracts more visible before runtime.

## Practical Guidance
- Model the shape of data at boundaries; avoid letting `any` erase useful checks.
- Use interfaces or type aliases for clear contracts, and generics when an operation genuinely preserves a relationship between input and output types.
- Use strict null handling and modern JavaScript constructs only when supported by the project's compiler target.

## Worked Example
For an API response, define a typed DTO, convert it at the boundary if the UI needs a different shape, and expose the view model to components. This keeps transport assumptions from spreading through templates.

## Watch For
TypeScript types are erased at runtime. Validate untrusted network or storage data instead of treating a compile-time annotation as runtime validation.

## Connects To
See Effective Angular ch06 for a typed HTTP service and model-adapter motivation.