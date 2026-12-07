---
name: "devkit-development-lifecycle"
description: >
  Executes the complete guided development lifecycle for a User Story: planning with expert consultation,
  implementation, quality gates with correction loop, interactive user decisions, and MR/PR preparation.
triggers:
  - "ejecuta el ciclo completo"
  - "implementa la US con ciclo guiado"
  - "run full development lifecycle"
  - "orquesta el desarrollo de la US"
non_triggers:
  - "solo genera el plan"
  - "solo ejecuta quality gates"
  - "review architecture only"
---

# Development Lifecycle

## Purpose
Execute the complete development lifecycle for a User Story with planning, expert consultation, quality gates, and interactive decisions to ensure quality, traceability, and adaptation to existing code.

## When to use
- User requests complete implementation of a User Story from scratch to merge-ready
- Team wants guided development with mandatory quality gates
- Need planning with expert consultation before implementation
- Implementation must adapt to existing architecture and patterns

## When NOT to use
- Only need planning without implementation
- Only need quality analysis without implementation
- Single file edits or hotfixes
- Release management tasks

## Inputs
- **User Story identifier**: US-XXX
- **Acceptance criteria**: Clear scope and expected behavior
- **Project context**: Current working directory, stack detection
- **Expert agents available**: Architecture, patterns, code quality agents for the detected stack

## Steps
Esta skill es un **router**. El detalle de las fases antiguas vive en [`references/legacy-phases.md`](references/legacy-phases.md);
esa ruta está **deprecated** y se conserva únicamente por compatibilidad con proyectos existentes.

1. **Rama de feature:** nunca se desarrolla una US en `develop`, `main`, `master` ni ramas de integración. En `runtime` monorrepo la rama la crea INIT tras CONTEXT y antes del PLAN (`run branch`); en multirrepo se aprueba y crea una rama por repositorio antes de DISCOVER, según `devkit-run-initialization`. En `legacy`/`shadow` aplica la Phase -1 de la referencia. El nombre debe usar la clave textual de la US (por ejemplo `US-05`), nunca el IID numérico; si no se ve con certeza, preguntar antes de crearla.
2. **Leer el modo:** ejecutar `devtools config mode` (lee `lifecycle.mode` de `.devkit/project.yaml`; `runtime` si no existe). El ciclo nuevo es el predeterminado; solo se usa `legacy` si está declarado explícitamente.
3. **Enrutar según el modo:**

| Modo | Qué hacer |
|---|---|
| `legacy` | **Deprecated**: mantener solo para proyectos existentes que declaren explícitamente `lifecycle.mode: legacy`. No recomendarlo para proyectos nuevos ni cambiar a este modo como alternativa automática. |
| `shadow` | Modo transitorio de compatibilidad: ejecutar el flujo legacy y registrar el estado con `devtools run checkpoint` tras cada fase (sin imposición). No usarlo para iniciar proyectos nuevos. |
| `runtime` | No ejecutar las Phases A–E de la referencia. Delegar: INIT → `devkit-run-initialization`, DEV → `devkit-run-development`, INT → `devkit-run-integration`, QA → `devkit-run-qa`. Retomar en la Phase H de la referencia solo cuando el run alcance `DEV.READY`. |

### Pausa obligatoria entre áreas del runtime

Cada área (`INIT`, `DEV`, `INT`, `QA`) es una unidad de trabajo independiente. Al terminar un área:

1. Enviar al chat un resumen breve con el estado del run, trabajo realizado, evidencias/gates,
   decisiones relevantes, bloqueos y el siguiente paso pendiente.
2. Preguntar explícitamente si el usuario autoriza comenzar el área siguiente.
3. Detenerse y esperar una respuesta afirmativa del usuario antes de invocar otro especialista
   o ejecutar pasos de esa área.

**Cierre de INIT → DEV:** antes de la pregunta o wizard de autorización, publicar en el chat, en
el mismo turno, una sección `### 📋 Documentos de INIT` con enlaces Markdown clicables a las rutas
absolutas reales de los documentos devueltos por `plan render --check --json`: **guía de implementación manual si existe**, **plan de implementación** y **plan de pruebas**, en ese orden. Las rutas, los avisos y el hash se recuperan y verifican según
`devkit-run-initialization` (`plan render --check --json` y aprobación del plan). Publica el
`chat_markdown` verificado que devuelve el comando, como Markdown, no como bloque de código. No sustituyas
los enlaces por un resumen ni por rutas visibles solo en la herramienta. Repite los enlaces de todos
los documentos aplicables en este cierre aunque ya se mostraran para aprobar el plan; no repitas una
pregunta pendiente. Si falta o no coincide un documento requerido, informa del bloqueo sin inventar
enlaces ni pedir pasar a DEV.

Agrupa la autorización de DEV y la elección de modo `manual`/`auto` en el mismo wizard (o tabla).
Espera la respuesta explícita; solo si autoriza, registra el modo con
`devtools dev mode set <run_id> manual|auto`. Entonces solicita y registra `area_transition`,
ligada a ese modo, citando la respuesta humana si el canal es `chat`. Si es `terminal`, la persona
concede la solicitud con `run approve`. No avances por Autopilot.

El runtime lo impone: `INIT.READY`, `DEV.READY` e `INT.READY` solo se superan con una aprobación
`area_transition` concedida por una persona. Ejecutar
`devtools run request-area-approval <run_id> --reason "<resumen>"` y pasar el `approval_params`
impreso en el checkpoint. En INIT, la solicitud se crea después de registrar el modo elegido; en
los demás cierres puede crearse antes de preguntar. Solo tras el sí del usuario registra la
aprobación con `devtools run grant <run> <ap-id> --user-message "<mensaje literal>"`. El usuario
no necesita abrir un terminal (salvo `agent.approval_channel: terminal`). Prohibido ejecutar
`grant` sin una respuesta afirmativa del usuario a esa pregunta concreta; la cita queda en el registro del run.

Esto se aplica también cuando el usuario pidió implementar la US completa. Una respuesta anterior
autoriza el área solicitada, no todas las áreas posteriores. El modo Autopilot o la aceptación
automática de llamadas a herramientas no constituye aprobación para cambiar de área. El avance
interno del run al siguiente estado tras un checkpoint tampoco es autorización conversacional.

Informar del progreso después de cada step del área y antes de operaciones largas, sin narrar cada
comando. Distinguir siempre “área completada” de “US completada”: solo afirmar que el ciclo terminó
si el runtime confirma `COMPLETED`; en otro caso indicar el estado actual y el trabajo pendiente.

4. **Configuración del proyecto:** leer `.github/devkit-project.config.md` si existe (la Phase 0 de la referencia detalla campos y defaults).
5. **Skills de área:** `devkit-clean-code-guardian`, `devkit-clean-architecture-quality`, `devkit-git-workflow`, `devkit-mr-description-generator`.

## Expected outputs
- **Planning artifacts**:
  - En `runtime`, la guía manual, el plan y el plan de pruebas generados por `devtools plan render`;
    las rutas reales dependen de `--output` y se recuperan del JSON del comando, no se presuponen.
  - En el flujo legacy se usan, entre otros, los siguientes:
  - `docs/plan-implementation/US-XXX-implementation-plan.md`
  - `docs/test-cases/US-XXX-test-cases.md`
  - `docs/smoke-test/US-XXX-smoke-suite.md`
- **Quality artifacts**:
  - `docs/quality/clean-code/US-XXX-clean-code-report.md`
  - `docs/quality/clean-architecture/US-XXX-architecture-report.md`
  - Optional: `docs/quality/US-XXX-e2e-instructions.md`
- **MR/PR artifacts**:
  - `docs/mr/US-XXX-description.md`
- **API documentation** (backend stacks, when `api_docs != no`):
  - `docs/api/openapi.yaml` (swagger/openapi-file-only)
  - `docs/api/US-XXX-postman-collection.json` (postman)
- **Knowledge artifacts** (optional):
  - `skills/<stack>/devkit-<feature-slug>/SKILL.md`
- **Code changes**: Implemented and committed atomically
- **Branch state**: Ready for push and MR/PR creation

## Validation
- All quality gates passed (clean-code, architecture, coverage)
- All acceptance criteria covered by test cases
- User confirmed E2E and smoke tests (or explicitly skipped)
- Atomic commits executed and branch ready for review
- MR/PR description generated with complete traceability
- Feature branch pushed and MR/PR created against `develop` with the generated description, when the user confirmed publication

## Examples

### Example 1: Full lifecycle execution
```
User: "Ejecuta el ciclo completo para US-042"
Agent: [Phase A] Leyendo US-042: "Add user authentication"
Agent: [Phase A.1.1] Consultando expertos...
Agent: → Arquitectura: Recomienda Clean Architecture con JWT en capa de infraestructura
Agent: → Patrones: Recomienda Strategy para múltiples métodos de auth
Agent: → Calidad: Detecta deuda técnica en AuthController existente
Agent: [Phase A.1.2] Plan de implementación generado: docs/plan-implementation/US-042-implementation-plan.md
Agent: [Phase A.1.3] Test cases y smoke tests generados
Agent: ¿Procedo con la implementación según el plan?
User: "Sí"
Agent: [Phase B] Implementando...
Agent: [Phase C] Generando tests unitarios...
Agent: [Phase D.1] Análisis clean-code: ✓ Score 8.5, 0 critical issues
Agent: [Phase D.2] Análisis arquitectura: ✓ Compliant, 0 violations
Agent: [Phase D.3] Cobertura de tests: ✓ 52%
Agent: Quality gates pasados. ¿Deseas ejecutar pruebas E2E?
User: "Sí"
Agent: [Phase F] Instrucciones E2E: docker compose up --build && curl http://localhost:8080/auth/login
Agent: Confirma que las pruebas E2E pasaron
User: "Confirmado"
Agent: ¿Deseas ejecutar smoke tests?
User: "No"
Agent: [Phase H] Commits propuestos:
  1. feat(domain): add User and AuthToken entities
  2. feat(application): implement LoginUser use case with JWT
  3. feat(infrastructure): add JWTAuthService implementation
  4. test: add unit tests for LoginUser
Agent: ¿Ejecutar estos commits?
User: "Sí"
Agent: [Phase H] Commits ejecutados
Agent: [Phase I] MR description generada: docs/mr/US-042-description.md
Agent: [Phase J] ¿Quieres capturar el conocimiento de esta feature como skill?
User: "Sí"
Agent: [Phase J] Skill generada: skills/backend-kotlin/devkit-jwt-authentication/SKILL.md
Agent: Ciclo completo. Branch lista para push. ¿Proceder con push y creación de MR?
```

### Example 2: Quality gate failure with correction loop
```
User: "Implementa US-085 con ciclo guiado"
Agent: [Phase A-C] ... implementación completada
Agent: [Phase D.1] Análisis clean-code: ✗ 3 critical issues detected
Agent: [Phase D] Quality gate FAILED. Entrando en bucle de corrección...
Agent: [Phase E] Consultando expertos con reporte de fallos...
Agent: [Phase A.1.2] Plan ajustado con correcciones: docs/plan-implementation/US-085-implementation-plan.md (v2)
Agent: [Phase B-C] Re-implementando con correcciones...
Agent: [Phase D.1] Análisis clean-code: ✓ Score 8.0, 0 critical issues
Agent: [Phase D.2-D.3] ✓ Arquitectura compliant, ✓ Coverage 45%
Agent: Quality gates pasados (intento 2/3). Continuando...
```

## Notes
- The skill coordinates multiple handoffs to expert agents
- User decisions are mandatory at Phases F, G, H
- Quality gates are non-negotiable (Phase D)
- Maximum 3 correction loop iterations before escalation
- All artifacts are persisted in `docs/` for traceability and audit
- Phase J knowledge capture is always optional — never forced
