# Effective Angular, Chapter 12: Deploying Angular Applications

## Core Idea
Nx can coordinate linting, builds, and deployment for applications and libraries in a monorepo. Delivery should build only the relevant projects while preserving reproducibility and validating the final artifact.

## Practical Guidance
- Use workspace project boundaries and task configuration to make build/lint targets discoverable.
- Analyze output size and dependency contributions rather than relying only on a successful build.
- Keep CI deployment credentials out of source and use the provider's supported secret mechanism.
- Validate hosting paths, routing fallbacks, and environment configuration after deployment.

## Worked Example
Configure a CI job to lint and build the affected app/library, then deploy a production artifact to a test environment and verify a deep route refresh. Add broader workspace checks where shared changes require them.

## Watch For
The book's Nx 18 and GitHub Pages workflow are source-era examples; current Nx, GitHub Actions, and Angular deployment guidance may differ.

## Connects To
Learning Angular ch14 provides the single-app production baseline; Effective Angular ch01 explains why workspace tooling may matter.