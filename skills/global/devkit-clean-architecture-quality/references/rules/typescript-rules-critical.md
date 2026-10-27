# Clean Architecture Quality Guidelines: TypeScript — CRITICAL

## TS_CA_001 — No secrets in client-side bundles

- **Severity:** CRITICAL
- **Rule:** Credentials, private keys, and server-only secrets must never be embedded in browser-delivered TypeScript or build-time client configuration.
- **Evidence:** Identify the secret-bearing symbol, its source, and the import/build path that makes it reachable from a browser entry point. Do not reproduce secret values.
- **Recommendation:** Move privileged operations to a trusted server and rotate any credential already exposed.
- **Reference:** [Angular security best practices](https://angular.dev/best-practices/security)

## TS_CA_002 — Do not trust client-side authorization

- **Severity:** CRITICAL
- **Rule:** Client-side route guards or UI checks must not be the sole enforcement of authentication or authorization for protected data or operations.
- **Evidence:** Trace the protected operation to its authoritative server-side enforcement; report only when the server check is absent or demonstrably bypassable.
- **Recommendation:** Enforce authorization at the server boundary and treat client checks as UX only.
- **Reference:** [Angular route guards](https://angular.dev/guide/routing/route-guards)
