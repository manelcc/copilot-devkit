# 07 — Plan del área QA

> Dependencias: 02, 03; ideal 06 (puede iniciar con `--adopt-mr`) · Absorbe: Phase F, G, `devkit-qa-testcase-agent`, `devkit-test-strategy-planning`

## 1. Objetivo

Verificar la integración y los recorridos end-to-end de la US contra un entorno identificado,
con estrategia basada en riesgo y trazabilidad a los AC; distinguir ejecuciones automáticas de
pruebas que necesitan intervención humana, clasificar fallos y proponer regresión permanente.
QA no ejecuta tests unitarios: esos son responsabilidad de DEV.

## 2. Decisión de diseño D-QA-2 (sustituye a D-QA-1)

Orden de áreas: **INIT → DEV → QA → INT**. QA verifica el código ya implementado y su informe es lo que habilita INT. Se conserva un smoke local mínimo en DEV.GATES.

- **Plan de pruebas en INIT**: el plan incluye `test_cards` (fichas trazables a AC; esquema en `cli-tools/devtools/runtime/testcards.py`). Las capas ejecutables en QA son `integration|e2e`; tests unitarios y de componente pertenecen a DEV. Capturas, layout y logs son evidencias auxiliares, no sustituyen la comprobación de integración. Cada ficha declara modalidad `automated|assisted|manual`, entorno/servicios requeridos, precondiciones, pasos, resultado esperado, oráculo de verificación y evidencias obligatorias. Las fichas son la base de la regresión futura (`regression_candidate`).
- **Automatización y participación humana son dimensiones distintas**: `automated` se ejecuta sin una persona durante el caso; `assisted` requiere una acción humana concreta y el runner recoge señal de confirmación; `manual` la persona ejecuta los pasos y registra resultado y evidencias. Cualquiera puede ser integration o E2E. Cada caso informa su modalidad real: nunca se reporta como automático un caso asistido/manual. Una señal que confirma una acción (p. ej. acercar NFC) no demuestra por sí sola el resultado de negocio: también debe comprobarse el oráculo esperado.
- **Ejecución contra entorno concreto**: se registra URL/target (sin credenciales), identificador del entorno, versión de app/servicio o imagen Docker, commit/tree hash, SO/dispositivo, configuración relevante y seed/dataset. Los servicios/contenedores declaran origen, versión y estado; tests locales aislados con fakes no cuentan como integración del sistema. Los datos de prueba se preparan y limpian de forma reproducible.
- **Evidencia verificable por caso**: el resultado procede del runner aprobado o de una atestación manual estructurada; un JSON escrito por el agente no es una fuente de ejecución. Se conserva salida nativa del runner (JUnit/xcresult/JSON/HTTP), comandos o acciones, timestamps, resultado esperado/obtenido, entorno y SHA-256 de cada artefacto. Se valida existencia e integridad de los ficheros. Requests, responses y logs se redactan; nunca se guardan secretos.
- **QA obligatoria u omitible**: `qa_policy.required` se calcula según los casos QA requeridos, no únicamente según automatización completa. Casos manuales/asistidos obligatorios también requieren QA y solo se omiten con `qa_waiver` explícito. Desde `DEV.READY` la persona decide QA o diferirla; ambos caminos pasan por `LEARN`. Diferir QA de lote usa `devtools run request-area-approval --skip-qa --reason ...`.
- **Diferir QA ya iniciada**: desde `QA.EXECUTE` activo, `run request-area-approval <run> --skip-qa --reason ...` solicita `area_transition` y `qa_waiver` para `LEARN`. Tras la aprobación humana de ambas, `run defer-qa <run>` registra un checkpoint `deferred`: conserva los casos, gates y pendientes sin aprobarlos. No admite fallos de producto o sin clasificar ni omite gates adicionales. LEARN sigue siendo obligatorio antes de INT.
- **Defectos de producto vuelven a DEV**: `QA.EXECUTE`, `QA.REGRESSION` y `QA.READY` admiten `failed -> DEV.IMPLEMENT` (`machine.REWORK_SOURCES`). `devtools run rework <run> --reason ...` lo ejecuta, marca obsoletos los gates de DEV y deja los defectos en `pending_items`; tras el fix se repite `DEV.GATES -> DEV.READY -> QA`. Cuenta contra `max_repair_cycles`. Los fallos de entorno no vuelven a DEV.
- **Vínculo código-informe**: `devtools qa tree-hash` (hash del contenido frente a HEAD) se registra como `build_sha` del informe; `INT.COMMIT` rechaza el commit si el código cambió tras la QA.
- **Catálogo del proyecto** (`.devkit/testcards/`, versionado): `flows/<id>.json` son tramos parametrizados (login, crear reserva…) que las fichas invocan con un paso `use` (`flow` + `params`, sustitución `{{param}}`, anidado máx. 3, sin ciclos); `cards/<id>.json` son fichas promovidas a regresión. El plan solo contiene lo específico de la feature y referencia el resto. Credenciales de prueba como `env:NOMBRE`, resueltas al ejecutar y nunca escritas en plan ni informe. CLI: `devtools qa catalog list|add-flow|promote`, `qa run-cards --regression`; las fichas añadidas desde el catálogo también deben coincidir con la matriz y el plan aprobados.
- **Vínculo plan-ficha-ejecución**: la aprobación de INIT cubre las fichas y los pasos efectivos expandidos de los flujos `use`. La matriz registra el hash del plan, de cada ficha y de sus pasos; los runners Android/HTTP vinculan el informe y `evidence/<case>/execution.json` a esos hashes. `qa execute` y los checkpoints vuelven a verificar plan, matriz, resultado, evidencias y, en multirrepo, árbol conjunto. Un cambio en un flujo o aserción, aunque conserve su ID, exige una nueva revisión y aprobación; los planes antiguos con `use` aprobados sin expansión necesitan revalidación en INIT. Regenera la matriz y las evidencias QA para la revisión aprobada. Los hashes verifican integridad, no son una firma contra la falsificación deliberada de todos los archivos.
- **Documentos**: `plan render` genera `implementation-plan.md`, el tutorial `PLAN DE IMPLEMENTACIÓN MANUAL.md` desde los pasos del plan sujeto a aprobación y `test-plan.md` con el flujo numerado de cada ficha (precondiciones, acciones, aserciones, acciones de persona), para no inferir el recorrido y adjuntarlo al informe de QA.
- **Ejecución disponible**: `devtools qa run-cards` ejecuta fichas Android (CLI `android`/adb; logcat redactado, capturas, layout y traza Perfetto acotada). `devtools qa run-http-cards` ejecuta fichas backend declarativas (`http_request` + `http_assert`) sin dispositivo; solo permite destinos cuyo `host[:puerto]` exacto esté en `qa.http.allowed_hosts`. Resuelve credenciales desde variables `env:NOMBRE`, redacta los valores referenciados y campos JSON sensibles antes de guardar el intercambio y calcula hashes de evidencia. Puede firmar peticiones con HMAC-SHA256 v1 (`service_id`, `key_id`, `secret` como referencias de entorno), usando el método, ruta/query ordenada, hash del body serializado, timestamp UTC y service id; mantiene los headers del contrato v1. `devtools qa run-configured` rechaza comandos automáticos: aún no puede acreditar su vínculo con el oráculo aprobado. Para varios runners, los informes se combinan con `--merge` y conservan el SHA, entorno y versión. Para una matriz completamente manual, `--manual-only` prepara casos `pending_human` sin consumir `qa.commands` ni `qa.services` globales.
- **Contrato de ficha HTTP**: las fichas backend declaran `device: none`, `automation: full` y solo pasos `http_request`/`http_assert`. Las aserciones `status`, `json_present`, `json_absent` y `json_equals` distinguen campo ausente de `null`, `0` y `false`. Las rutas son relativas al base URL pasado al runner; no se permiten URLs completas en los pasos ni se siguen redirects. Una indisponibilidad queda como fallo de entorno; respuestas o aserciones incorrectas, como defecto de producto. Las peticiones/respuestas se guardan como evidencia redacted con SHA-256, sin headers de request ni secreto.
- **Evidencia obligatoria vs opcional**: cada ficha declara artefactos obligatorios e informativos. Si falta evidencia obligatoria, el caso queda `blocked`/`inconclusive` y no puede pasar. Perfetto puede ser informativo si no es criterio de aceptación; el informe registra «Evidencia no capturada» y la causa. Ninguna ausencia se convierte en éxito.
- **Sin unit tests en QA**: la matriz rechaza `unit`; la evidencia `unit_tests` de DEV se referencia como precondición. Cada AC se cubre mediante integración o E2E, automática o humana. Si no puede ejecutarse, queda bloqueado/pendiente o se difiere con aprobación; nunca se degrada a unit.
- **Ejecución desatendida y manual**: los casos automáticos corren con runner por perfil, incluidos servicios Docker cuando el contrato lo requiera; readiness, logs y estado de contenedores son evidencia técnica. Casos manuales/asistidos muestran instrucciones, entorno, build y tiempos; recogen resultado por paso, ejecutor, nota y adjuntos (capturas, vídeo o logs pertinentes). Se identifica explícitamente evidencia humana, que no se atribuye al runner.
- **Adopción**: `--area qa --adopt` exige build, unit tests, clean code y arquitectura (ya no MR/CI verde).
- **Unit tests no aplicables**: el preflight de `qa plan` consulta la política congelada del run. Con `required` exige evidencia `passed` e informe nativo íntegro; con `not_applicable` admite solo el registro autorizado (estado `not_applicable`, hash de política coincidente, aceptado por el run en DEV.GATES) y no exige JUnit. Una afirmación manual o una ficha QA nunca cuenta como evidencia unitaria.
- Pendiente: QA por lote como run propio (hoy se difiere la QA de cada run con waiver; no hay comando de lote).

## 3. Steps

| Step | Descripción | Salida | Gate |
|---|---|---|---|
| PLAN | Matriz de riesgo desde AC, diff, arquitectura y plataformas | `qa/test-plan.md` | Todos los AC cubiertos por integración/E2E; modalidad, entorno, oráculos y evidencia declarados |
| GENERATE | Casos de integración/E2E; unit/component se asignan a DEV | `qa/test-cases.*`, `traceability-matrix.json` | Runner/framework aprobado; modalidad y fuente de resultado explícitas |
| ENVIRONMENT | Preparar y comprobar servicios, app y datos (Docker, entorno compartido o dispositivo) | `qa/environment.json`, logs/estado de servicios | Versiones/imagen y health checks verificados; target inequívoco |
| EXECUTE | Runner automático o flujo asistido/manual diferenciado | `execution-report.json`, evidencia por caso | Build/SHA, entorno, resultado, timestamps y artefactos íntegros |
| TRIAGE | Clasifica: `product_defect`, `flaky_test`, `environment`, `invalid_test` | Defectos reproducibles | Cada fallo clasificado |
| REGRESSION | Propone casos a regresión permanente y recorridos críticos | `qa/regression-proposal.json` | Sin duplicidad entre capas |
| READY | `QA.READY` → `COMPLETED` | — | AC trazados, resultados registrados, bloqueos resueltos o aceptados con aprobación |

### 3.1 Contrato objetivo de informe y evidencias

El contrato de abajo describe el resultado objetivo. En la implementación actual se persisten plan,
matriz, entorno, informe por caso, defectos y, tras validación, un manifiesto de evidencias con
ruta, tamaño y SHA-256. No todos los campos previstos para el informe están todavía automatizados:
en particular, `run-configured` no puede inferir el oráculo funcional de un comando y rechaza su
ejecución automática hasta disponer de una vinculación verificable; atestación manual registra resultado y adjuntos, no firma
criptográfica ni evidencia separada para cada paso.

Artefactos persistidos en el run:

- `qa/test-plan.json` y `qa/traceability-matrix.json`: fichas aprobadas, AC, modalidad,
  tipo de capa, entorno, oráculo y evidencias obligatorias.
- `qa/environment.json`: target/URL, identificadores de servicio o imagen y versiones, health
  checks, dispositivo/SO, seed/dataset, fecha y configuración no sensible.
- `qa/execution-report.json` y `qa/report.md`: un registro por caso, incluido todo caso no
  ejecutado, con modalidad real, AC, resultado, pasos, esperado/obtenido, timestamps,
  runner/versión o ejecutor humano, build hash y entorno.
- `qa/evidence-manifest.json` y `qa/evidence/<case-id>/`: rutas, tipo, tamaño y SHA-256 de
  salida nativa, logs redactados, HTTP request/response redactados, capturas/vídeo, layout,
  estado de servicios/contenedores y cualquier adjunto manual. La validación comprueba que los
  artefactos estén dentro del directorio permitido, existan y coincidan con el hash.
- `qa/defects/*.md`: pasos reproducibles, resultado esperado/obtenido, clasificación, entorno,
  versión, SHA y enlaces a evidencias. `qa/regression-proposal.json` conserva los casos verdes
  no duplicados y aprobables.
- QA referencia la ruta y hash de la evidencia `unit_tests` de DEV como precondición; no copia
  esos casos a sus resultados ni los vuelve a ejecutar.

Ejemplo de configuración histórica del runner genérico en `.devkit/project.yaml` (no acredita
actualmente un oráculo aprobado ni habilita ejecución automática):

```yaml
qa:
  approved_frameworks:
    integration: pytest
    e2e: playwright
  target: http://127.0.0.1:8080
  commands:
    - case_id: TC-API-01
      id: integration-api
      argv: ["python3", "-m", "pytest", "tests/integration/test_api.py", "-q"]
      timeout: 120
      reports: ["artifacts/integration/junit.xml"]
  services:
    - name: api
      container: qa-api
```

Que `argv` sea shell-free, devuelva cero o genere `reports` no demuestra que haya ejecutado las
aserciones aprobadas: `run-configured` falla explícitamente ante `qa.commands`. Utiliza una ficha
HTTP/Android ejecutable vinculada o, si procede, una campaña totalmente manual y atestada.
`services` solo identifica contenedores ya iniciados; el runtime no los inicia ni comprueba
readiness. Casos pendientes u omitidos no permiten cerrar QA.

El resumen Markdown presenta al menos una tabla `AC | caso | integration/E2E |
automated/assisted/manual | estado | entorno/build | artefactos (hash)` y totales separados para
automático, humano, fallido, bloqueado y omitido, además de cobertura de AC, duración y defectos.
El manifiesto no incluye secretos. Caso obligatorio `skipped`, evidencia obligatoria ausente o
resultado `inconclusive` impide `QA.READY`; una exención requiere aprobación explícita y queda
en el informe.

## 4. Cobertura obligatoria a considerar

Funcional (happy, negativos, límites), ciclo de vida (background, recreación, process death, rotación), red (offline, timeout, reintento, caché), permisos, datos (instalación nueva, upgrade, migración, sesión expirada), accesibilidad/fuentes/temas/localización/RTL, versiones y tamaños soportados, rendimiento/privacidad/seguridad cuando aplique.

Para cada AC se elige la prueba de integración/E2E más pequeña que demuestre el comportamiento
integrado. Los AC de riesgo alto deben comprobar el límite real relevante (por ejemplo,
cliente→API→persistencia); no es necesario que todos los casos sean E2E de UI. La prueba manual
cubre el mismo contrato cuando una acción física, cuenta o capacidad impide automatizarla.

## 5. Cobertura por stack y niveles

| Nivel (área dueña) | Android | iOS |
|---|---|---|
| Unitario (DEV) | JUnit + MockK/fakes | XCTest |
| Componente/UI aislado (DEV) | Compose Test / Espresso | XCTest |
| Integración (QA) | App/servicio o API real del entorno objetivo | App/servicio o API real del entorno objetivo |
| E2E (QA) | Recorridos críticos en emulador/dispositivo | Recorridos críticos en simulador/dispositivo |
| Manual/asistido (QA) | NFC, permisos u otras acciones no automatizables, con evidencias humanas | Capacidades/acciones físicas no automatizables, con evidencias humanas |

Se reutilizan los frameworks detectados en INIT; el agente no introduce otro sin aprobación.

## 5.1 Otros stacks

KMP/CMP: tests de `commonTest` más tests por target en DEV; integración/E2E en QA sobre app host y servicios reales del entorno. Backend Python/Kotlin/Spring: unitarios en DEV; pruebas QA de API/contrato contra servicio levantado o desplegado (Docker si aplica), comprobando respuestas y efectos persistidos. Una prueba solo contra BD fake no demuestra integración del sistema. Los runners y modalidades por perfil se definen en `10-stack-profiles.md`.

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

| Suite | Qué es | Bloquea | Determinismo |
|---|---|---|---|
| T1 | Suite de integración/contrato contra servicios del entorno objetivo; no incluye unit/component | Sí | Alto |
| T2 | **Replay de journeys E2E**: script determinista derivado de una ejecución (comandos adb + aserciones sobre `layout` por `resourceId`/`contentDesc`) | Sí, tras estabilizar | Alto |
| T3 | **Journey exploratorio**: XML de acciones interpretado por agente, con `PASSED/FAILED/SKIPPED` por acción, comandos y evidencias | No por sí solo; informa y alimenta triage | Medio/bajo |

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
| WP-07.15 | Separar capas y modalidades QA en el contrato | **Hecho**: matriz/CLI rechazan `unit`; capas `integration|e2e`; fichas identifican `full|assisted|manual`; unit tests quedan en DEV |
| WP-07.16 | Validación estricta de informes y evidencias | **Hecho en runtime**: productor aprobado, timestamps, resultado por paso, entorno/SHA, artefactos existentes y SHA-256; `pending_human` y `skipped` bloquean |
| WP-07.17 | Runner de integración backend con evidencia Docker | **Bloqueado para comandos automáticos**: falta vincular `argv` y reports al oráculo aprobado. `run-configured` conserva la preparación de campañas manuales; no aprovisiona servicios ni espera readiness |
| WP-07.18 | Flujo manual/asistido | **Parcial**: atestación manual exige confirmación, resultado y adjuntos PNG/JPG/MP4 con hashes; Android puede ejecutar modalidad asistida con persona identificada. Atestación manual por paso pendiente |
| WP-07.19 | Adaptadores E2E por perfil | **Parcial**: runner Android disponible; runner genérico configurable para comandos de integración. Adaptadores nativos iOS/KMP/CMP/Spring/Ktor pendientes |
| WP-07.20 | Informe QA trazable | **Hecho en runtime**: informes por caso con modalidad, runner/persona, pasos, entorno, SHA y artefactos; evidencia de DEV separada como precondición |
| WP-07.21 | Evaluaciones de integridad QA (08) | **Pendiente**: ampliar la suite de evaluación con resultados reales por stack y criterios de calidad funcional |

## 9. Criterios de aceptación

- Cada AC tiene trazabilidad a casos y resultados de integración/E2E; unitarios solo cuentan como evidencia de DEV.
- El informe separa casos automáticos, asistidos, manuales, bloqueados, fallidos y omitidos, con causa; no hay `skipped` sin resolver en un QA aprobado.
- Un PASS procede de un runner verificable o de atestación manual estructurada; un informe redactado por el agente sin fuente de ejecución no es válido.
- Cada ejecución se vincula a código, artefacto desplegado, entorno, servicio/imagen y dataset/seed relevantes; cambia cualquiera y el informe se invalida.
- Evidencias obligatorias existen, son accesibles y sus hashes se verifican; logs/tráfico se redactan y respetan retención.
- Fallos clasificados; flakiness no oculta defectos reales.
- QA no cambia requisitos ni código productivo fuera de un ciclo de defecto autorizado.
- Reanudable: casos ya ejecutados no se repiten salvo cambio de build/SHA.

## 10. Riesgos

- Disponibilidad de emuladores/simuladores en CI y en máquinas locales (ADR-006).
- Disponibilidad, seguridad y deriva de entornos de integración/Docker; usar datos sintéticos, aislamiento y limpieza al terminar.
- Coste de E2E: priorizar recorridos críticos y pruebas API de integración, midiendo duración sin limitar arbitrariamente la proporción de E2E.
- Falsos positivos manuales: mitigar con pasos estructurados, evidencia verificable y aprobación explícita.

## 11. Estado de implementación (Ola 5)

| WP | Estado | Dónde |
|---|---|---|
| 07.1 | Hecho | `runtime/qa.py` (`validate_matrix`, `validate_report`, defecto); enlazan AC ↔ caso ↔ resultado |
| 07.2 | Hecho | `qa plan` / `qa.build_plan`: un caso por AC, riesgo justificado |
| 07.3 | Hecho | `qa.select_layer` + `qa.approved_frameworks`: no admite frameworks no aprobados |
| 07.4 | Implementado; dispositivo real pendiente de validar | `runtime/cardexec.py` + `qa run-cards`: runner Android CLI/adb, evidencias y modalidad asistida; no se ha validado en dispositivo real en esta suite |
| 07.5 | Pendiente | No hay adaptador iOS XCTest/xcresult integrado en runtime |
| 07.6 | Hecho | skill del ciclo: en modo `runtime` F/G pasan a `devkit-run-qa`; smoke local mínimo sigue en DEV.GATES |
| 07.7 | Hecho (reglas) | `qa.classify_failure`, flakiness por resultados mixtos con seed fija; sin dataset medido (08) |
| 07.8 | Hecho | `qa execute` genera `defects/*.md`; `qa regression propose` descarta duplicados por capa y AC |
| 07.9 | Hecho | agente `devkit-qa-specialist`, skill `devkit-run-qa` |
| 07.10 | Hecho | `runtime/journey.py`: parser XML (sin DOCTYPE/ENTITY) y conversión a `execution-report` |
| 07.11 | Hecho | `journey.build_replay` (selectores en vez de coordenadas, lista blanca) y `replay_is_stable` |
| 07.12 | Hecho | `qa regression promote` exige la aprobación `promote_regression` ligada a los casos |
| 07.13 / 07.14 | 07.13 hecho; 07.14 pendiente | validar el MCP de Xcode requiere un Xcode real |

Gates con evidencia: `qa_plan`, `qa_cases`, `qa_execution`, `regression_proposal`.

**Límites conocidos:** las pruebas automatizadas verifican la lógica del runner con procesos simulados; no se
ejecutaron contra un Docker, emulador, dispositivo Android ni Xcode reales. El runner configurado captura
contenedores existentes, pero no provisiona ni valida readiness. Las atestaciones manuales adjuntan imagen o
vídeo y registran el resultado global, no una firma criptográfica ni evidencia individual por paso. No hay
adaptadores nativos fuera de Android ni ejecución automática de journeys T3. Los comandos configurados deben
contener sus propias aserciones funcionales: el runtime comprueba su código de salida y conserva informes
declarados, pero no puede inferir por sí mismo la corrección semántica de cualquier comando de proyecto.

**Estado real:** se cerraron en runtime las brechas de capa `unit`, procedencia de los informes, validación de
artefactos/hashes, binding a SHA/entorno y bloqueo de casos `skipped`/pendientes. Estos controles hacen que un
PASS sin la evidencia exigida no cierre QA, pero no certifican que se haya ejecutado un E2E real ni sustituyen
la revisión de los resultados y oráculos funcionales del caso. Una suite de tests verde solo acredita el
comportamiento del runtime bajo sus fixtures simulados.
