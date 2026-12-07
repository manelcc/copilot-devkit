# 05 — Plan del área Development

> Dependencias: 02, 03, 04 · Bloquea: 06 · Absorbe: Phase B, C, D, E del ciclo actual

## 1. Objetivo

Implementar el plan aprobado con diff mínimo, tests en la capa adecuada y gates con evidencia machine-readable, en un worktree aislado, reanudable por unidad de cambio.

## 2. Steps

| Step | Origen actual | Descripción | Gate |
|---|---|---|---|
| PREPARE | A (revalidación) | Revalida US, plan, política y `head_sha`; sincroniza base sin acciones destructivas; descompone en unidades | Plan vigente (no `stale`); unidades con AC asociados |
| IMPLEMENT | B.1/B.2/B.3 | Aplica unidades; modos `auto`, `manual`, `hybrid` | Cada unidad: diff dentro de alcance y de paths permitidos |
| TESTS | C | Genera/actualiza tests junto al comportamiento | Tests asociados a AC en matriz |
| GATES | D.1–D.5, E | Ejecuta gates, bucle de corrección acotado | Todos los gates requeridos PASS con evidencia |
| READY | — | Checkpoint `DEV.READY` | Sin pendientes ni aprobaciones abiertas |

### Modos de implementación

- `execution_mode` (`manual|auto`) se persiste en el RunState. INIT lo solicita junto con la autorización de transición a DEV; el hash de `area_transition` queda ligado al modo elegido.
- `manual`: requiere la guía correspondiente al plan aprobado, completa y verificada; la persona sigue sus acciones, explicaciones y comprobaciones. El agente no escribe código ni marca pasos completos sin inspeccionar el cambio. Las unidades se inicializan con `owner: human`. Los planes v2 aprobados conservan sus guías anteriores.
- `auto`: el agente implementa unidades pendientes y no requiere tutorial ni guía manual. El plan de implementación y el de pruebas siguen siendo obligatorios. Las unidades se inicializan con `owner: agent`.
- `dev mode set <run> auto` durante DEV registra el traspaso manual → IA, reasigna solo unidades abiertas y devuelve `resume_point`; los estados completos y sus hashes permanecen intactos. Antes de continuar, el agente inspecciona el diff completo y valida qué está realmente hecho, incluso cambios sin commit y ficheros nuevos.
- El modo de ubicación `worktree|local` es independiente de `execution_mode`.

### Unidad de cambio (persistida)

`{id, ac_refs[], files[], status: pending|in_progress|done|blocked, diff_hash, tests[], owner}`. `pending_items` del RunState se deriva de aquí; `owner` permite distribuir unidades en los cambios de modo sin reiniciar el progreso.

## 3. Gates de calidad con evidencia

| Gate | Fuente | Evidencia |
|---|---|---|
| scope | Diff vs plan | Archivos fuera de alcance → revertir o replantear |
| build | `mobile.commands.bootstrap/build` | exit code + log filtrado |
| format / lint | Spotless, Detekt/Ktlint, SwiftLint/SwiftFormat | Informe por herramienta, findings nuevos vs baseline |
| unit_tests | Gradle / `xcodebuild test` | Resultados estructurados (JUnit XML / xcresult) |
| coverage | JaCoCo / Xcode coverage, **código cambiado** | % vs `COVERAGE_THRESHOLD` |
| secrets_scan | Detector de 03 | Informe sin secretos |
| architecture | `devkit-clean-architecture-quality` | `findings.json` con severidad |
| clean_code | `devkit-clean-code-guardian` | `findings.json` con severidad |
| diff_review | Revisión de riesgos, dead code, accesibilidad | Hallazgos clasificados |

Política de findings: HIGH/MEDIUM nuevos o agravados bloquean; LOW/smell requieren decisión D.5 (`fix|accept_debt|ignore+justificación`). El analizador puede grandfather findings estáticos del `base` del run solo si el mismo hallazgo continúa sin empeorar. Esta clasificación no rebaja severidad y no se puede declarar desde el informe.

Una excepción aprobada puede desbloquear un HIGH/MEDIUM exacto durante un máximo de 168 horas. Solicitarla con `devtools decision request-exception <run> <finding-id> --justification "..."`; una persona debe concederla interactivamente con `devtools run approve <run> <approval-id>` y luego registrarla con `devtools decision apply-exception <run> <finding-id> <approval-id>`. La excepción queda en `decisions.json`, el artefacto del gate y el historial Markdown junto con justificación, aprobador, ID de aprobación y caducidad. El finding sigue abierto; al caducar vuelve a bloquear. El `no_quality_relaxation` no cambia y sigue prohibiendo reducir severidades/umbrales, desactivar checks o introducir supresiones.

`secrets_scan` admite excepciones independientes solo para falsos positivos verificados, nunca para secretos reales (que deben rotarse). Se identifican como `SEC-<hash>` ligado al contenido del fichero; `devtools secrets request-exception <run> <SEC-id> <rutas> --justification "..."` solicita aprobación humana, `devtools run grant` la concede y `devtools secrets apply-exception <run> <SEC-id> <approval-id> <rutas>` la registra con caducidad máxima de 168 horas. Repetir `devtools secrets scan --run-id <run> --evidence` genera evidencia nueva; solo se exceptúan los hallazgos exactos vigentes y la evidencia identifica cada excepción y su caducidad. Si cambia el fichero, el ID cambia y vuelve a bloquear.

**Contrato de informes**: las skills de calidad escriben el informe Markdown con la plantilla oficial en `docs/quality/`. Durante un run, el JSON de hallazgos se guarda en `.devkit/runs/<run>/artifacts/quality/`; la evaluación/evidencia generada por `findings check` queda en `.devkit/runs/<run>/artifacts/gates/`. No se guardan JSON en `docs/quality/`. El parser de compatibilidad para informes Markdown antiguos se mantiene (ver 02 §7).

**Frontera DEV/QA**: DEV ejecuta tests unitarios y cobertura como gates de calidad de la
implementación; también mantiene tests de componente que no requieren validar una integración
desplegada. El resultado de `unit_tests` incluye el informe nativo del runner (por ejemplo,
JUnit XML o `xcresult`), su ubicación y hash, versión del runner, árbol de código probado,
conteos de tests y exit code. La evidencia resumida del gate enlaza ese artefacto persistido.
QA consume la evidencia de DEV para confirmar la precondición; no vuelve a ejecutar esos tests.
**Aplicabilidad**: si `.devkit/project.yaml` declara `testing.unit_tests.policy: not_applicable` (con motivo; ver 03 §2.1), el run congela esa política y `unit_tests` se registra como `not_applicable`, sin ejecución, sin informe nativo ni JUnit ficticio y nunca como `passed`. La misma política resuelve DEV.GATES, adopción y rework; un fallo real, un comando ausente bajo `required`, un informe vacío o un hash alterado siguen bloqueando, y el resto de gates no se relajan.
Las pruebas entre componentes/servicios y los recorridos E2E pertenecen a QA (07). El smoke local
de DEV.GATES es solo diagnóstico/arranque rápido, no sustituye la verificación de aceptación QA.

## 4. Bucle de corrección (Phase E)

- Se reutiliza `MAX_ITERATIONS`.
- Cada ciclo registra: causa raíz, hipótesis, cambio, evidencia, resultado.
- Prohibido: desactivar tests/lint, bajar umbrales, supresiones globales, tocar CI. Lo hace cumplir el PolicyEngine (gate `no_quality_relaxation`: detecta cambios en configs de lint/cobertura).
- Misma causa dos veces → escalar, no variar al azar.

## 5. Agente y skills

- Agente `devkit-development-specialist` (Android/iOS/KMP): implementa solo el plan aprobado; no hace push ni MR.
- Skill `devkit-run-development`; reutiliza patrones y arquitectura por stack, `devkit-clean-*`, `devkit-unit-testing-kotlin` y `devkit-swiftui-testing-xctest`.
- Para mobile, comandos por plataforma salen de `project.yaml`, no de prompts.
- Android, con el CLI `android` disponible (detectado en INIT; si falta, se degrada y se registra):
  - Los expertos consultan `android docs search/fetch` y los skills oficiales aplicables (ver `10-stack-profiles.md` §2.1).
  - **Verificación en emulador por unidad de UI**: `android describe` localiza el APK, `android run` lo despliega, `android layout --diff` comprueba el cambio y `android screen capture` adjunta la evidencia al gate. Es R1 con las reglas de `03` §2.9.
  - **Gate `device_smoke`** (obligatorio si el cambio toca UI): ejecuta el smoke local mínimo de D-QA-2 con un journey corto; evidencia = resultado por acción, comandos y capturas. Los niveles T2/T3 completos siguen en QA (07 §5.2).
  - En el bucle de corrección, `layout` es la vía rápida de diagnóstico antes de volver a ejecutar gates completos.
  - Migraciones (`agp-9-upgrade`, `navigation-3`, `edge-to-edge`, `migrate-xml-views-to-jetpack-compose`, `play-billing-library-version-upgrade`): solo con plan aprobado; versión mayor de dependencia = R3.
  - `r8-analyzer` puede ser un gate opcional sobre reglas keep.

## 6. Entradas independientes

- `devtools run start --us US-123 --area development --adopt-branch`: plan existente o generado en modo mínimo; revalida baseline.
- `devtools run start --area development --gates-only`: solo ejecutar gates sobre cambios existentes (útil tras desarrollo manual).
- Retomar: `run resume` muestra unidades pendientes y gates invalidados por cambio de `inputs_hash`.

## 7. Work packages

| WP | Entregable | Aceptación |
|---|---|---|
| WP-05.1 | Worktree/sandbox aislado por run (`WorkspacePort`) | Cambios no afectan el árbol principal; limpieza en `abort` |
| WP-05.2 | Esquema de unidades de cambio + `run unit` | Estado de unidades reanudable |
| WP-05.3 | Esquema común `findings.json` y adaptación de los 2 skills de calidad | Markdown con template en `docs/quality/`; JSON y evaluación del run bajo `.devkit/runs/<run>/artifacts/`; parser de compatibilidad para informes antiguos |
| WP-05.4 | Gate runners Android (Gradle) | Evidencia completa con versión de herramienta e `inputs_hash` |
| WP-05.5 | Gate runners iOS (xcodebuild/xcresult) | Idem |
| WP-05.6 | Gate runner KMP/CMP por target | Idem |
| WP-05.6b | Gate runner Python (pytest, lint/formato, cobertura) | Idem; mismo esquema de evidencia |
| WP-05.7 | Gate `scope` y `no_quality_relaxation` | Test: relajar Detekt/umbral → denegado |
| WP-05.8 | Decisiones D.5 y excepciones aprobadas por finding | LOW/smell recuperables; HIGH/MEDIUM solo con aprobación ligada al run/finding y caducidad |
| WP-05.9 | Bucle de corrección con diario de decisiones | Límite respetado; escalado con resumen |
| WP-05.10 | Agente + skill; modo `runtime` en `devkit-development-lifecycle` | Evaluaciones 08 de DEV pasan |
| WP-05.12 | Gate `device_smoke` y verificación en emulador por unidad de UI (Android, CLI `android`) | Evidencia con comandos y capturas; sin CLI se degrada y queda registrado |
| WP-05.13 | Persistir informes nativos de tests y cobertura como artefactos verificables de DEV | El gate enlaza informe, hash, versión del runner, árbol probado, conteos y exit code; QA puede referenciar la misma evidencia |

## 7b. Estado de implementación (Ola 3)

| WP | Estado | Módulo / comando | Límites |
|---|---|---|---|
| 05.1 | Hecho | `runtime/workspace.py`, `devtools workspace create\|status\|remove`; `run abort` limpia el worktree | Probado con git real en repos temporales |
| 05.2 | Hecho | `runtime/units.py`, `devtools unit init\|list\|set` | `done` exige `diff_hash` |
| 05.3 | Hecho | `runtime/findings.py`, `devtools findings convert\|check`; las skills guardan Markdown en `docs/quality/` y, durante un run, JSON bajo `.devkit/runs/<run>/artifacts/quality/` | `runtime/staticcheck.py` analiza el diff y fusiona sus hallazgos con los declarados (un JSON vacío ya no aprueba); la emisión del JSON declarado depende del agente; `findings check` guarda la evaluación bajo `.devkit/runs/<run>/artifacts/gates/` |
| 05.4 / 05.6 / 05.6b | Hecho (genérico) | `runtime/gaterun.py`, `devtools gate run`; perfiles gradle y python con valores por defecto | Sin ejecución real de Gradle; iOS y Spring requieren `gates.<gate>` en `project.yaml` |
| 05.5 | Pendiente de proyecto | Declarar `xcodebuild` en `project.yaml`; sin `xcresult` propio | Sin Xcode en el entorno de pruebas |
| 05.7 | Hecho | `devtools gate scope\|relaxation`; `no_quality_relaxation` exigido en `DEV.IMPLEMENT` | Heurístico por patrones de diff |
| 05.8 | Hecho | `devtools decision record\|list` (`decisions.json`) | |
| 05.9 | Hecho | `runtime/devloop.py`, `devtools correction record\|status` | Escala (exit 2) al llegar al límite o repetir causa |
| 05.10 | Parcial | Agente `devkit-development-specialist` y skill `devkit-run-development` | Modo `runtime` del ciclo legado y evaluaciones 08 pendientes |
| 05.12 | Hecho (degradable) | `runtime/devsmoke.py`, `devtools gate smoke` | Sin CLI `android`: exit 3; no probado con emulador |

Además: `devtools gate plan-current` verifica hash del plan aprobado, vigencia de la US y cobertura AC → unidades.
Límite transversal: la ejecución de gates no es un sandbox de SO (entorno depurado, sin shell, timeout).

## 8. Criterios de aceptación del área

- Reanudar a mitad de implementación continúa en la unidad pendiente exacta.
- Ningún gate PASS sin evidencia válida.
- Cambios fuera de alcance o en paths protegidos son bloqueados/revertidos.
- Se detiene ante migraciones, API pública, dependencia major o credenciales (R3).

## 9. Riesgos

- Tiempo de build/test mobile: ejecución incremental por módulo y caché; gate "rápido" tras cada unidad, completo al final.
- Gradle/Xcode en entornos distintos: comandos y versiones explícitas en `project.lock.yaml`.
