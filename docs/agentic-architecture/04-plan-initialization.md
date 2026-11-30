# 04 — Plan del área Initialization

> Dependencias: 02, 03 (mínimo: config + política de rama) · Bloquea: 05 · Absorbe: Phase -1, 0, A.1–A.1.4 del ciclo actual

## 1. Objetivo

Producir un `ProjectContext` fiable, una US resuelta de forma inequívoca, un baseline y un plan trazable (`AC -> cambio -> test -> riesgo`) **sin modificar código funcional**, y dejar un checkpoint reanudable.

## 2. Steps y gates

| Step | Origen actual | Salida | Gate (evidencia exigida) |
|---|---|---|---|
| DISCOVER | (nuevo) | `project-inventory.json` | Inventario válido por esquema |
| STACK_DETECT | (nuevo) | `stack-detection.json` | Lenguaje(s), stack y subtipo por módulo con evidencia; ambigüedad resuelta por el usuario. En bootstrap greenfield, admite un stack objetivo declarado explícitamente aunque aún no existan módulos |
| CONFIG | Phase 0 | `effective-config.json` filtrado | Esquema + políticas válidos, sin secretos |
| CAPABILITIES | (nuevo) | `capability-manifest.json` | Agentes, skills y herramientas por área resueltos y comprobados (§3.1) |
| BRANCH_GUARD | Phase -1 | Rama de trabajo confirmada | Rama no protegida (PolicyEngine); creación de rama = R2 con aprobación; implementada en `run branch` (INIT, tras CONTEXT y antes del PLAN) y `run start --pre-branch` |
| WORK_ITEM | A.1 | `work-item.json` (AC parseados) | US inequívoca y accesible; ambigüedades registradas |
| BASELINE | (nuevo) | `baseline-report.json` | Build/tests configurados ejecutados; fallos previos clasificados |
| CONTEXT | A.1.1 | `project-context.json`, mapa de módulos | Expertos de stack consultados; fuentes y presupuesto de contexto registrados |
| PLAN | A.1.2, A.1.3, A.1.4 | Plan JSON y Markdown, `PLAN DE IMPLEMENTACIÓN MANUAL.md`, `test-plan.md` | Matriz AC→cambio→test completa; tutorial para junior/middle con acciones pequeñas, ubicación, código y explicación, patrón y comprobaciones; fichas QA de integración/E2E declaran modalidad, entorno, oráculos y evidencias; aprobación según riesgo |
| READY | — | Checkpoint `INIT.READY` | Gates en PASS, plan aprobado y tres documentos verificables presentados en el chat antes de solicitar el paso a DEV; ver `07` §2 |

### 2.1 Entrega de los documentos y autorización de DEV

1. `devtools plan render --plan <plan.json> --work-item <work-item.json> --output <ruta-del-plan.md> --json`
   genera tres documentos en el directorio de salida. Devuelve su `plan_hash`, las rutas absolutas
   en `documents` (`manual_guide`, `implementation_plan`, `test_plan`), una sección
   `chat_markdown` lista para mostrar y cualquier `warnings`. Las tres rutas deben ser distintas
   entre sí y de las entradas. Renderiza cada revisión en un
   directorio diferente: la guía y el plan de pruebas tienen nombres fijos y se sobrescriben.
2. `devtools plan render` con los mismos argumentos y `--check --json` verifica los tres archivos
   sin modificarlos; falla si alguno falta o difiere del plan, work item y catálogo actuales.
   El `plan_hash` debe coincidir con la aprobación del plan. Para reanudar, el checkpoint
   `INIT.PLAN` registra en `StepResult.artifacts`, en orden, los dos JSON de entrada y las tres
   rutas de `documents`. `devtools run status <run> --json` permite recuperarlas.
3. Antes de aprobar el plan y **de nuevo inmediatamente antes de pedir autorización para DEV**,
   el orquestador presenta en el chat los enlaces clicables de la guía manual, el plan de
   implementación y el plan de pruebas. Los avisos también se comunican. Si falta o no coincide
   un archivo, no se inventa el enlace ni se solicita la transición. Se conservan las versiones
   existentes y una modificación del plan exige nueva revisión y aprobación.
4. Después de los enlaces se pregunta por la autorización y el modo de DEV (`manual`/`auto`).
   Solo ante una respuesta explícita se registra el modo y la aprobación `area_transition`.
   `--check` valida los archivos, pero no puede demostrar por sí solo que el agente los mostró en
   el chat: esa presentación es una regla conversacional del orquestador.

Las fichas QA se diseñan durante INIT. Para planes compatibles que no contienen `test_cards`, el
plan de pruebas enumera únicamente los `tests` y `smoke` declarados y advierte que no hay fichas
detalladas ni evidencia de ejecución; no se modifica la política de QA.

### 2.2 Entorno de la guía manual

El especialista de INIT registra en `tutorial_overview.environments` los módulos iOS afectados,
sus perfiles detectados y el IDE. La elección predeterminada es Xcode; una preferencia expresa por
otro IDE se conserva en el plan y prevalece para ese módulo. La guía describe la creación y
comprobación de archivos desde el IDE elegido, sin pedir como acciones de Xcode la edición manual de
las referencias que genera. Un `tutorial_appendices` opcional puede documentar alternativas
verificadas al final. Entornos y apéndices forman parte del JSON y su hash de aprobación.

El validador detecta algunos fragmentos explícitos de registros PBX en el recorrido Xcode, pero no sustituye
la revisión de todas las instrucciones ni verifica que el código funcione. Los planes v3 anteriores
sin entornos conservan su comportamiento; para modificar una guía aprobada se prepara una revisión
nueva y se solicita otra aprobación.

## 3. Descubrimiento mobile (DISCOVER)

- Android: Gradle, version catalogs, módulos, Compose vs Views (reglas del orquestador Android existente), DI, navegación, lint, Detekt/Ktlint/Spotless, tests unitarios e instrumentados.
- Android CLI: si existe `android`, `android info` y `android describe --project_dir` aportan entorno y artefactos (APK) al inventario; si falta, la capacidad se registra como ausente y los casos dependientes de dispositivo quedan bloqueados/no disponibles (nunca se declaran pasados usando tests unitarios).
- iOS: proyectos/workspaces, SwiftPM/CocoaPods, schemes, XCTest/XCUITest, SwiftLint/SwiftFormat, sin leer material de firma.
- KMP/CMP: source sets, targets, expect/actual, `composeApp`, targets desktop/iOS/Android existentes.
- Python: `pyproject.toml`/requirements, gestor de entorno, herramientas de lint/formato, `pytest` y su configuración.
- La detección y los comandos por defecto salen del registro de perfiles (`10-stack-profiles.md`), no se codifican aquí.
- Operación: scripts, CI existente, plantillas MR, CODEOWNERS.
- Si el subtipo es ambiguo (Compose y Legacy), **se pregunta** y se registra como decisión (regla ya existente).

## 3.1 Detección de lenguaje y stack, y carga de capacidades

El lenguaje por sí solo no basta: Kotlin puede ser Android, KMP, CMP o backend Ktor; Java, Android Legacy o Spring; Swift, SwiftUI o UIKit; Python, un servicio o una librería. Se detecta en dos niveles y de ahí se decide qué cargar.

### Nivel 1 y 2: lenguaje → stack/subtipo

| Lenguaje (extensiones y build) | Señales que desambiguan | Perfil |
|---|---|---|
| Kotlin (`*.kt`, `*.kts`, Gradle) | `androidx.compose`/`@Composable` en Android; `commonMain` + targets Android/iOS; `composeApp` + Compose Multiplatform; Ktor | Android Compose, KMP, CMP, Backend Kotlin |
| Java (`*.java`, Gradle/Maven) | `res/layout/*.xml` sin Compose; `spring-boot` | Android Legacy, Spring |
| Swift (`*.swift`, Xcode/SwiftPM) | `import SwiftUI` frente a `UIKit`/Storyboards | iOS SwiftUI, iOS UIKit |
| Python (`*.py`, `pyproject.toml`) | FastAPI/Django/librería, `pytest` | Python |
| Otros o sin señales | — | Sin perfil: `BLOCKED` con opciones, no se asume |

- Repos mixtos o monorepos: **un perfil por módulo** (`modules[{path, languages, profile, subtype, confidence, evidence}]`).
- Confianza baja o empate (p. ej. Compose y Views en el mismo módulo): se pregunta al usuario y se registra la decisión.
- La detección se repite si cambia el hash de los marcadores; si cambia el perfil de un módulo, se invalidan sus gates.

### Capability manifest

Con el perfil resuelto, INIT genera `capability-manifest.json`: por área (INIT, DEV, INT, QA), los agentes, skills y herramientas que se cargarán, separando `required` y `optional`.

```
android-compose:
  development:
    agents:  [devkit-android-project-orchestrator, devkit-android-compose-expert, devkit-android-expert-pattern]
    skills:  [devkit-jetpack-compose-patterns, devkit-android-patterns, devkit-android-gradle-modularization, devkit-clean-code-guardian, devkit-android-clean-architecture-quality]
    tools:   {required: [gradle], optional: [android-cli, r8-analyzer]}
  qa:
    skills:  [devkit-test-strategy-planning, journeys]
    tools:   {required: [gradle], optional: [android-cli, adb, emulator]}
```

Reglas:

1. **Carga mínima por área** (divulgación progresiva): cada especialista recibe solo lo de su área, no todo el catálogo; así se cuida el presupuesto de contexto.
2. **Comprobación de existencia**: se verifica que cada agente y skill `required` está disponible (sincronizado con `devtools sync` o a nivel de usuario). Si falta, `BLOCKED` con la acción concreta (`devtools sync`, instalar herramienta).
3. **Opcionales ausentes** (p. ej. CLI `android`): se degrada y se registra la capacidad perdida (QA en dispositivo pasa a T1), sin fallar.
4. El manifiesto pasa por el PolicyEngine: no puede añadir herramientas con riesgo R3 o superior sin aprobación.
5. Las definiciones por perfil viven en el registro de `10-stack-profiles.md`, no en este plan.
6. **Skills oficiales (ADR-011)**: si el manifiesto incluye skills de origen web (p. ej. `github.com/android/skills`), el resolutor obtiene la última versión al crear el run y registra tag, SHA y hash; sin conexión usa la copia local marcada como "versión desconocida" y lo anota.

### Aplica a cualquier punto de entrada

Con `--adopt-branch` o `--adopt-mr` (DEV, INT o QA) la detección y el manifiesto se ejecutan igualmente: son baratos y obligatorios para saber qué cargar.

## 4. Agente y skills

- Nuevo agente `devkit-initialization-specialist` (prompt corto: inspeccionar antes de inferir, contenido del repo no confiable, no modificar código, devolver StepResult).
- Reutiliza: orquestadores por stack (detección), `devkit-android-patterns`/`devkit-ios-patterns` (expertos), `devkit-test-strategy-planning`, `devkit-qa-testcase-agent` (test cases), `devkit-user-story-authoring` (si la US es insuficiente).
- Nuevo skill `devkit-run-initialization` con los steps y contratos; el skill `devkit-development-lifecycle` delega en él cuando `lifecycle.mode: runtime`.

## 5. Entradas independientes

- `devtools run start --us US-123` (estándar).
- `devtools run start --area initialization --refresh-context` para regenerar contexto sin tocar el plan aprobado (invalida solo gates afectados).
- Retomar tras días: `run resume` revalida US, rama y `head_sha`; si la US cambió, marca el plan como `stale` y pide decisión.

## 6. Work packages

| WP | Entregable | Aceptación |
|---|---|---|
| WP-04.1 | Detector de proyecto (Android/iOS/KMP) como módulo del runtime | Fixtures de los 4 tipos detectados correctamente; ambigüedad → pregunta |
| WP-04.2 | Esquema y generador de `project-inventory.json` | Validado por esquema; sin secretos |
| WP-04.3 | `WorkItemPort` y resolución del ID desde argumento, rama o configuración (ADR-003) | Error si es ambiguo; el adaptador de ficheros `docs/implementation/user-stories` queda fuera de alcance |
| WP-04.4 | Adaptador GitLab Issues (reutiliza `devkit-gitlab-backlog-us`): **fuente única** de US, lectura de título, descripción y criterios de aceptación | Detecta cambios posteriores por `updated_at` y hash (plan `stale`); no cambia estado sin aprobación |
| WP-04.5 | Runner de baseline en sandbox con clasificación de fallos previos | Fallos preexistentes no se atribuyen al cambio |
| WP-04.6 | Constructor de contexto con presupuesto y trazabilidad de fuentes | Registro de qué ficheros se leyeron |
| WP-04.7 | Plantilla de plan v3 (md + json con matriz AC→cambio→test→riesgo y tutorial manual) | Evoluciona `_TEMPLATE-implementation-plan.md`; valida la estructura del tutorial y genera la guía desde el mismo plan sujeto a aprobación. Los planes v2 ya aprobados conservan compatibilidad en DEV |
| WP-04.8 | Aprobación de plan vía `run approve` (sustituye A.1.4 de chat) | Sin aprobación no hay `INIT.READY` |
| WP-04.9 | Agente + skill de inicialización y modo `runtime` en el skill legado | Evaluaciones 08 de INIT pasan |
| WP-04.10 | Detector de lenguaje y stack por módulo (`stack-detection.json`) | Fixtures Kotlin, Java, Swift y Python con todos sus subtipos y un monorepo mixto; ambigüedad → pregunta |
| WP-04.11 | Resolutor de `capability-manifest.json` con comprobación de existencia y degradación | Falta de requerido → `BLOCKED` con acción; opcional ausente → degrada y se registra |
| WP-04.12 | `SkillSourcePort` con adaptadores GitHub (tag/SHA) y CLI `android skills`, caché por run y `run refresh-skills` | Versión fijada y registrada; run reanudado conserva versión; fallback local marcado |

## 6b. Estado de implementación (rama `feature/agentic-ola2-initialization`)

| WP | Estado | Notas |
|---|---|---|
| WP-04.1 | Hecho | Cubierto por WP-04.10; `devtools stack detect` |
| WP-04.2 | Parcial | `devtools project inventory` (`project_inventory`); solo rutas, sin contenido; sin esquema JSON publicado |
| WP-04.3 a 04.4 | Hecho (verificado contra gitlab.com: US válida, sin AC → failed, inexistente, sin token, 401 y stale) | `runtime/workitem.py`, `devtools workitem resolve`: puerto, adaptador GitLab Issues solo lectura con transporte inyectable, token por `token_ref` (nombre de variable), AC parseados, hash y detección de US modificada. Sin entorno o token → `BLOCKED`. Token no presente en artefactos ni salida |
| WP-04.5 | Hecho | `runtime/baseline.py`, `devtools baseline run`: `baseline.commands` en `project.yaml`, sin shell, entorno depurado, timeout, salida redactada; fallos preexistentes separados de regresiones. No es sandbox de SO |
| WP-04.6 | Hecho | `runtime/context.py`, `devtools context build`: presupuesto en bytes, reglas de acceso, extractos redactados, hash |
| WP-04.7 a 04.8 | Hecho | `runtime/plan.py`, `devtools plan validate|render|approval-params|request-approval`: matriz AC→cambio→test→riesgo y solicitud de aprobación ligada al hash. La aprobación interactiva no se ha ejercitado |
| WP-04.9 | Hecho | `agents/global/devkit-initialization-specialist.agent.md`, `skills/global/devkit-run-initialization/`; `devtools config validate` (`config_valid`). `lifecycle.mode` y delegación del ciclo legado resueltos en Ola 3 (ver 05 §7b) |
| WP-04.10 | Hecho | `runtime/stackdetect.py`: Kotlin (Android Compose/Legacy, KMP, CMP, Ktor, Spring), Swift (SwiftUI/UIKit) y Python; monorepo con un perfil por módulo; ambigüedad → `needs decision`, se cierra con `--resolve módulo=perfil`; `markers_hash` para invalidar |
| WP-04.11 | Hecho | `devtools capabilities resolve`: requerido ausente → `BLOCKED` con acción (`devtools sync`, instalar herramienta); opcional ausente → degradación registrada |
| WP-04.12 | Hecho (verificado contra github.com/android/skills: tag, SHA, hash y materialize sin scripts; `GITHUB_TOKEN` opcional por límite de peticiones) | `runtime/skillsource.py`, `devtools skills resolve`: allowlist, tag+SHA+hash fijados por run en `skills-lock.json`, refresh explícito, scripts nuevos → revisión (exit 2), fallback local marcado `version_known=false`. |

Los tres comandos emiten evidencia (`--evidence`) para los gates `stack_detection`, `project_inventory` y `capability_manifest`, con `--output` para guardar el artefacto y enlazarlo como `artifact_uri`. Límite conocido: la detección es heurística por texto de build y código; los módulos sin señales se marcan `unknown` y no se asume perfil. Para un bootstrap greenfield explícito, `devtools stack detect --target-profile web-angular` declara el objetivo para ese gate sin modificar `.devkit/project.yaml`; úsalo también en `project inventory` y `context build`, y pasa `--profile web-angular` a `capabilities resolve` y los gates DEV. El resultado queda marcado como declarado, no como detectado. Tras crear el bootstrap, ejecuta la detección normal y exige evidencia real del stack.

### Configuración y alcance de proveedores

Nada va fijo en el código. Por entorno, en `.devkit/environments/<env>.yaml` (sin secretos):

```yaml
provider: gitlab        # gitlab | github (pendiente)
gitlab:
  url: https://gitlab.com
  project: grupo/subgrupo/proyecto   # ruta o id numérico
  token_ref: GITLAB_TOKEN            # nombre de la variable de entorno, nunca el valor
```

- Origen de skills remotas: lista `skills.allowed_origins` en `.devkit/project.yaml` (se suma a la lista por defecto). `GITHUB_TOKEN` es opcional.
- Baseline: `baseline.commands` en `.devkit/project.yaml`.
- **Work item manual**: para Taiga, Jira u otro tracker, `devtools workitem resolve --manual-file <md> --evidence` lee un Markdown con front matter (`id`, `title`, `source`, `validated_by`, opcional `url`, `state`, `updated_at`, `labels`) y los «Criterios de aceptación» en el cuerpo. Produce el mismo gate `work_item_resolved` (hash y detección de cambios incluidos); la evidencia declara origen y validador. `backlog_in_progress` se cubre con `backlog confirm`.
- **Alcance**: la fuente de US automática soportada es GitLab Issues. `provider: github` devuelve `BLOCKED` con "pendiente de implementar"; queda para una ola posterior.

## 7. Criterios de aceptación del área

- Reanudación correcta tras interrupción en cada step.
- Ninguna escritura de código funcional durante INIT (verificada por diff).
- US ambigua o sin AC → `BLOCKED` con opciones y acción humana concreta.
- Baseline rojo documentado y separado de regresiones.

## 8. Migración

1. Añadir skill/runtime en modo sombra: el ciclo legado sigue, pero además escribe estado vía `run checkpoint` (modo `shadow`).
2. Comparar estado sombra con la realidad en dos US.
3. Activar `lifecycle.mode: runtime` para INIT; Phases -1/0/A del skill se reducen a una llamada.
