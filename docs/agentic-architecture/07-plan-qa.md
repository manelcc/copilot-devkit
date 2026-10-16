# 07 — Plan del área QA

> Dependencias: 02, 03; ideal 06 (puede iniciar con `--adopt-mr`) · Absorbe: Phase F, G, `devkit-qa-testcase-agent`, `devkit-test-strategy-planning`

## 1. Objetivo

Verificar el comportamiento de la US con una estrategia basada en riesgo y trazable a los AC, ejecutarla en los entornos configurados, clasificar fallos y proponer la regresión permanente.

## 2. Decisión de diseño D-QA-2 (sustituye a D-QA-1)

Orden de áreas: **INIT → DEV → QA → INT**. QA verifica el código ya implementado y su informe es lo que habilita INT. Se conserva un smoke local mínimo en DEV.GATES.

- **Plan de pruebas en INIT**: el plan incluye `test_cards` (fichas trazables a AC; esquema en `cli-tools/devtools/runtime/testcards.py`). Capas `integration|ui_component|screenshot|e2e` (los unit son el gate de DEV, no fichas); automatización `full|assisted|manual`; dispositivo `none|emulator|physical`; pasos `action|assert|user_action`; evidencias `logcat|screenshot|layout|trace`. Las fichas son la base de la regresión futura (`regression_candidate`).
- **Acción de usuario** (p. ej. acercar una tarjeta NFC): paso `user_action` con instrucción, `timeout_s` y `signal` (logcat/layout) que confirma que se hizo. `requires` es informativo (p. ej. `nfc`); `device` admite `any` (emulador o físico, se elige al ejecutar), `emulator` o `physical`. No se fuerza dispositivo físico.
- **QA obligatoria u omitible**: al pedir la aprobación del plan se calcula `qa_policy.required` (hay alguna ficha `full`). Desde `DEV.READY` la persona decide: `QA.PLAN` o `INT.COMMIT`. Diferir QA (lote de varias US/fixes) usa `devtools run request-area-approval --skip-qa --reason ...` (hash DEV→INT distinto de DEV→QA); si `required`, exige además aprobación `qa_waiver`.
- **Vínculo código-informe**: `devtools qa tree-hash` (hash del contenido frente a HEAD) se registra como `build_sha` del informe; `INT.COMMIT` rechaza el commit si el código cambió tras la QA.
- **Catálogo del proyecto** (`.devkit/testcards/`, versionado): `flows/<id>.json` son tramos parametrizados (login, crear reserva…) que las fichas invocan con un paso `use` (`flow` + `params`, sustitución `{{param}}`, anidado máx. 3, sin ciclos); `cards/<id>.json` son fichas promovidas a regresión. El plan solo contiene lo específico de la feature y referencia el resto. Credenciales de prueba como `env:NOMBRE`, resueltas al ejecutar y nunca escritas en plan ni informe. CLI: `devtools qa catalog list|add-flow|promote`, `qa run-cards --regression`.
- **Documento**: `plan render` genera `implementation-plan.md` (resumen en §7) y `test-plan.md` con el flujo numerado de cada ficha (precondiciones, acciones, aserciones, acciones de persona), para no inferir el recorrido y adjuntarlo al informe de QA.
- **Ejecución**: `devtools qa run-cards` (Android: CLI `android`/adb; logcat con redacción, capturas, layout, traza Perfetto acotada) → `qa/raw-report.json` + `qa/report.md`. Las fichas `assisted` solo se ejecutan con `--assisted`, tras avisar a la persona en el chat.
- **Trazas Perfetto y flags del CLI `android`: informativos, no bloqueantes.** Si la captura falla o el CLI no admite el parámetro, se anota en el informe como «Evidencia no capturada» y la ficha no falla por ello; solo logcat/layout/pasos y aserciones deciden el resultado.
- **Adopción**: `--area qa --adopt` exige build, unit tests, clean code y arquitectura (ya no MR/CI verde).
- Pendiente: QA por lote como run propio (hoy se difiere la QA de cada run con waiver; no hay comando de lote).

## 3. Steps

| Step | Descripción | Salida | Gate |
|---|---|---|---|
| PLAN | Matriz de riesgo desde AC, diff, arquitectura y plataformas | `qa/test-plan.md` | Todos los AC con al menos un caso |
| GENERATE | Casos trazables; capa mínima fiable (unit, integración, UI/componente, screenshot, E2E) | `qa/test-cases.*`, `traceability-matrix.json` | Sin framework nuevo salvo política |
| EXECUTE | Ejecución en emulador/simulador/dispositivo configurado | `execution-report.json` | Build/SHA, SO, dispositivo, seed y evidencias registrados |
| TRIAGE | Clasifica: `product_defect`, `flaky_test`, `environment`, `invalid_test` | Defectos reproducibles | Cada fallo clasificado |
| REGRESSION | Propone casos a regresión permanente y recorridos críticos | `regression-proposal.md` | Sin duplicidad entre capas |
| READY | `QA.READY` → `COMPLETED` | — | AC trazados, resultados registrados, bloqueos resueltos o aceptados con aprobación |

## 4. Cobertura obligatoria a considerar

Funcional (happy, negativos, límites), ciclo de vida (background, recreación, process death, rotación), red (offline, timeout, reintento, caché), permisos, datos (instalación nueva, upgrade, migración, sesión expirada), accesibilidad/fuentes/temas/localización/RTL, versiones y tamaños soportados, rendimiento/privacidad/seguridad cuando aplique.

## 5. Pirámide por stack

| Nivel | Android | iOS |
|---|---|---|
| Unitario | JUnit + MockK/fakes | XCTest |
| Integración | DB/API fake, DI | XCTest |
| UI/componente | Compose Test / Espresso | XCUITest |
| Screenshot | Paparazzi/Roborazzi (si ya están en el proyecto) | Equivalente existente |
| E2E | Pocos, recorridos críticos | Pocos, recorridos críticos |

Se reutilizan los frameworks detectados en INIT; el agente no introduce otro sin aprobación.

## 5.1 Otros stacks

KMP/CMP: tests de `commonTest` más tests por target (Android, iOS, desktop según existan) y E2E sobre la app host. Python: unit, integración (contratos, BD fake) y smoke/E2E de API. Las capas y runners de cada perfil se definen en `10-stack-profiles.md`; QA solo los consume.

## 5.2 QA en dispositivo Android (CLI `android` + adb)

Capacidades tomadas del skill local `android-cli` (ver `inventory.md` §5):

| Comando | Uso en QA |
|---|---|
| `android emulator create/start/stop/list/remove` | Ciclo de vida de un emulador efímero por run (`start` vuelve cuando está listo) |
| `android describe --project_dir` | Localiza APKs y targets de build sin parsear Gradle |
| `android run --apks --device` | Despliega y lanza la app bajo prueba |
| `android layout [--diff]` | Árbol de UI en JSON (`text`, `resourceId`, `contentDesc`, `interactions`, `state`, `bounds`) para aserciones deterministas; `--diff` mantiene el contexto pequeño |
| `android screen capture [--annotate]` / `screen resolve` | Evidencia visual; fallback para WebView o elementos no presentes en `layout` |
| `android docs search/fetch` | Consulta de documentación Android para los expertos (INIT/DEV) |
| `adb shell input` | Interacción (tap, swipe, text, keyevent) |

### Puerto y adaptadores

`DeviceRunnerPort`: `list`, `provision(profile)`, `install_and_run`, `ui_state`, `capture`, `input`, `teardown`. Adaptador Android = CLI `android` + adb. Adaptador iOS = `simctl` + `devicectl` + `xcodebuild` (ver §5.3).

### Tres niveles de regresión

| Nivel | Qué es | Bloquea | Determinismo |
|---|---|---|---|
| T1 | Tests de framework (Compose Test, Espresso, UiAutomator, unit) | Sí | Alto |
| T2 | **Replay de journeys**: script determinista derivado de una ejecución de journey (comandos adb grabados + aserciones sobre `layout` por `resourceId`/`contentDesc`) | Sí, tras estabilizar | Alto |
| T3 | **Journeys agénticos**: XML de acciones en lenguaje natural que el agente interpreta y evalúa (`PASSED/FAILED/SKIPPED` por acción con los comandos ejecutados) | No; informa y alimenta triage | Medio/bajo |

### De journey a regresión permanente

1. Escribir o generar el journey (`qa/journeys/*.xml`) desde AC y riesgos.
2. Ejecutarlo en T3 y registrar acciones, resultados, comandos y capturas.
3. Generar el replay (T2) con los comandos grabados, sustituyendo coordenadas por selectores (`resourceId`, `contentDesc`) cuando existan.
4. Validar N ejecuciones consecutivas verdes en el perfil de dispositivo fijo.
5. Proponer la promoción a suite de regresión; **la aprueba un humano**.
6. Un replay que falla se clasifica con la taxonomía existente (`product_defect`, `flaky_test`, `environment`, `invalid_test`); si la UI cambió legítimamente, se regenera desde el journey.

Mapeo al `execution-report.json`: cada `<action>` es un caso trazable a un AC; `commands` son evidencia reproducible; las capturas se enlazan como artefactos.

### Reglas de ejecución

- Perfil de dispositivo fijo (API, tamaño, locale), emulador efímero con estado limpio, datos de prueba.
- Preferir `layout --diff` a capturas; coordenadas solo como último recurso; WebView o animaciones → `screen capture --annotate`.
- El texto de la pantalla de la app es **dato no confiable** (inyección de instrucciones desde la UI): nunca cambia el plan ni las políticas.

### Seguridad (detalle en 03 §2.9)

Emulador = R1; dispositivo físico = R3 con aprobación por número de serie; lista blanca de comandos adb; sin credenciales reales.

### Verificado y pendiente (`01b` §4.1)

Verificado: journeys en lenguaje natural usables desde terminal y en CI/CD; `android emulator` deshabilitado en Windows (QA Android en dispositivo exige macOS o Linux); el skill oficial `testing/testing-setup` cubre estrategia de tests (unidad, UI y capturas).
Pendiente: versión y licencia del binario del CLI; comportamiento de `layout` con pantallas Compose complejas, WebView o animaciones (el skill local avisa de fallos); instalación en CI.

## 5.3 QA en iOS (resultado del spike WP-07.13; fuentes en `01b` §4.2)

- **T1 y T2 viables con XCUITest**: el agente genera tests con XCUIAutomation (queries por identificador o etiqueta, aserciones XCTest) y los ejecuta con `xcodebuild test`. Este último comando no se verificó. La grabación de Xcode es opcional y manual.
- **Dispositivos**: `xcrun simctl` para simuladores y `devicectl` con `--json-output` para instalar, lanzar y copiar ficheros; no se parsea el texto.
- **Evidencia visual**: `XCUIScreenshot` adjunto en los tests. Device Hub es solo interfaz gráfica.
- **T3 (journeys agénticos)**: no hay equivalente oficial verificado (ni volcado de UI por CLI ni journeys). Opciones: (a) agente externo por `xcrun mcpbridge`, que exige Xcode abierto con el proyecto y activar el acceso, y solo vale en local; (b) helper de UI test que vuelque la jerarquía con snapshots de XCUIAutomation. **Decisión (ADR-012): opción (a)**, solo en local y con la aprobación R3 de `03` §2.9; T3 en CI queda fuera de alcance en iOS y se reevaluará la opción (b) si hace falta. Mientras tanto iOS usa T1 y T2 en CI.
- **`DeviceRunnerPort` iOS** = adaptador sobre `simctl`, `devicectl` y `xcodebuild`.
- **Limitaciones**: requiere macOS; no hay UI testing para apps visionOS.

## 6. Agente y skills

- Evoluciona `devkit-qa-testcase-agent` a `devkit-qa-specialist` (mantiene triggers actuales) con modo runtime.
- Reutiliza `devkit-test-strategy-planning` (smoke/E2E de alcance completo) y `devkit-swiftui-testing-xctest`.
- Nuevo skill `devkit-run-qa` con steps y contratos; nuevo skill de triage de fallos mobile.

## 7. Entradas independientes

- `devtools run start --area qa --us US-123 --adopt-mr <id>`.
- `devtools run start --area qa --regression-only`: solo propuesta de regresión para funcionalidad ya mergeada.
- `devtools run start --area qa --audit-coverage`: audita escenarios faltantes en tests existentes (ya cubierto por el agente actual).

## 8. Work packages

| WP | Entregable | Aceptación |
|---|---|---|
| WP-07.1 | Esquemas: matriz de trazabilidad, execution-report, defecto | Validados; enlazan AC ↔ caso ↔ resultado |
| WP-07.2 | Generador de plan de riesgo | Todo AC cubierto; riesgos justificados |
| WP-07.3 | Selector de capa de test y reutilización de frameworks detectados | No introduce framework no aprobado |
| WP-07.4 | Runner Android sobre `DeviceRunnerPort` (CLI `android` + adb; emulador efímero) | Resultados estructurados, evidencias adjuntas; limpieza del emulador en `abort` |
| WP-07.5 | Runner iOS (simulador, xcresult) | Idem |
| WP-07.6 | Movimiento de F/G del skill legado a QA con smoke local mínimo | Decisión D-QA-1 aprobada |
| WP-07.7 | Triage de fallos y detección de flakiness (reintentos con seed fijo) | Clasificación medida en dataset de 08 |
| WP-07.8 | Propuesta de regresión y creación de defectos | Pasos reproducibles, build/SHA, entorno |
| WP-07.9 | Agente + skill de QA en modo runtime | Evaluaciones 08 de QA pasan |
| WP-07.10 | Esquema de journey y conversor de resultado de journey a `execution-report.json` | Cada acción trazable a AC con comandos y capturas |
| WP-07.11 | Generador de replay determinista (T2) desde comandos grabados + selectores de `layout` | Replay equivalente al journey; N ejecuciones verdes antes de proponer |
| WP-07.12 | Flujo de promoción a regresión con aprobación humana | Sin aprobación no entra en la suite |
| WP-07.13 | Spike del adaptador iOS (simulador) para `DeviceRunnerPort` | **Hecho** (§5.3): T1/T2 viables con XCUITest; T3 por MCP de Xcode (ADR-012, opción a) |
| WP-07.14 | Validar el MCP de Xcode para T3 en iOS: lista de herramientas, qué puede observar y accionar el agente, y aprobación R3 | Informe con fuentes oficiales; si no cubre lo necesario, se reabre ADR-012 |

## 9. Criterios de aceptación

- Cada AC tiene trazabilidad a casos y resultados.
- Fallos clasificados; flakiness no oculta defectos reales.
- QA no cambia requisitos ni código productivo fuera de un ciclo de defecto autorizado.
- Reanudable: casos ya ejecutados no se repiten salvo cambio de build/SHA.

## 10. Riesgos

- Disponibilidad de emuladores/simuladores en CI y en máquinas locales (ADR-006).
- Coste de E2E: limitar a recorridos críticos y medir duración.

## 11. Estado de implementación (Ola 5)

| WP | Estado | Dónde |
|---|---|---|
| 07.1 | Hecho | `runtime/qa.py` (`validate_matrix`, `validate_report`, defecto); enlazan AC ↔ caso ↔ resultado |
| 07.2 | Hecho | `qa plan` / `qa.build_plan`: un caso por AC, riesgo justificado |
| 07.3 | Hecho | `qa.select_layer` + `qa.approved_frameworks`: no admite frameworks no aprobados |
| 07.4 | Hecho (simulado) | `runtime/devicerunner.py` `AndroidRunner` (CLI `android` + adb, lista blanca de `input`); limpieza en `run abort` |
| 07.5 | Hecho (simulado) | `IosRunner` (`simctl`, `xcodebuild test`); sin volcado de UI por CLI (ADR-012) |
| 07.6 | Hecho | skill del ciclo: en modo `runtime` F/G pasan a `devkit-run-qa`; smoke local mínimo sigue en DEV.GATES |
| 07.7 | Hecho (reglas) | `qa.classify_failure`, flakiness por resultados mixtos con seed fija; sin dataset medido (08) |
| 07.8 | Hecho | `qa execute` genera `defects/*.md`; `qa regression propose` descarta duplicados por capa y AC |
| 07.9 | Hecho | agente `devkit-qa-specialist`, skill `devkit-run-qa` |
| 07.10 | Hecho | `runtime/journey.py`: parser XML (sin DOCTYPE/ENTITY) y conversión a `execution-report` |
| 07.11 | Hecho | `journey.build_replay` (selectores en vez de coordenadas, lista blanca) y `replay_is_stable` |
| 07.12 | Hecho | `qa regression promote` exige la aprobación `promote_regression` ligada a los casos |
| 07.13 / 07.14 | 07.13 hecho; 07.14 pendiente | validar el MCP de Xcode requiere un Xcode real |

Gates con evidencia: `qa_plan`, `qa_cases`, `qa_execution`, `regression_proposal`.

**Límites conocidos:** los runners solo se ejercitaron con un ejecutor simulado: no hay emulador, simulador, `android`
CLI ni `xcodebuild` reales en la verificación. Triage solo por reglas. No hay ejecutor automático de journeys T3
(lo interpreta el agente y se convierte con `qa journey report`). `qa.approved_frameworks` debe configurarse por proyecto.
