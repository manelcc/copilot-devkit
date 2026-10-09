# 03 — Plan de políticas, seguridad y configuración

> Dependencias: 02 (esquemas) · Bloquea: 05, 06 · Sustituye: lógica duplicada de Regla de Oro, parte de `devkit-project-config-wizard`

## 1. Objetivo

Garantizar que la autonomía alta sea segura: permisos, paths protegidos, aprobaciones y secretos se hacen cumplir **por código**, no por prompt, y la configuración del proyecto es declarativa y validable.

## 2. Componentes

### 2.1 Configuración `.devkit/project.yaml`

- Esquema versionado, campos desconocidos rechazados, sin secretos (solo referencias `*_REF`).
- Secciones: `project`, `work_item`, `repository`, `ci`, `stacks` (con `stacks.<perfil>.commands`, ver `10-stack-profiles.md`), `policies`, `quality_gates`, `qa`, `lifecycle.mode`.
- Overrides por entorno en `.devkit/environments/<env>.yaml`.
- Genera `.devkit/project.lock.yaml` (capacidades detectadas, comandos validados, hashes).
- **Migración**: el wizard sigue produciendo `.github/devkit-project.config.md` y además emite `project.yaml` durante una versión; luego el md pasa a vista generada.

### 2.2 PolicyEngine

Entrada: `{actor, area, action, risk, paths[], params}` → salida `allow | deny | require_approval` + motivo, siempre registrada en `events.jsonl`.

Clasificación de riesgo:

| Nivel | Ejemplos | Tratamiento |
|---|---|---|
| R0 lectura | leer repo, docs | Automático |
| R1 local reversible | editar código permitido, build/tests en worktree | Automático si path permitido y plan aprobado |
| R2 externo reversible | commit, push a feature, MR draft, comentario | Política explícita + idempotency key |
| R3 sensible | transición de US, dependencia major, cambio API pública, migración, path especial | Aprobación ligada a acción exacta |
| R4 admin/irreversible | merge, permisos, variables CI, secretos, infra, producción | Bloqueado en este agente |

### 2.3 Paths protegidos (catálogo inicial, ADR-005)

`.gitlab-ci.yml`, `.github/**` (excepto `.github/skills|agents|instructions` en el repo DevKit, configurable), `azure-pipelines*.yml`, `bitbucket-pipelines.yml`, `infra/**`, `terraform/**`, `fastlane/**`, `gradle/wrapper/**`, `**/*.keystore`, `**/*.jks`, `**/*.p12`, `**/*.mobileprovision`, `CODEOWNERS`, `**/.env*`.

Las rutas específicas por stack (Android, iOS, KMP, CMP, Python) se definen en `10-stack-profiles.md` §3 y se combinan con este catálogo común.

### 2.4 ApprovalService

Aprobación = `{id, run_id, action_hash, params_hash, actor, expires_at, consumed}`. Un solo uso; si cambian parámetros, se invalida. `devtools run approve <id>` lo ejecuta el humano, nunca el agente.

### 2.5 Operaciones prohibidas

Force push, push a rama protegida, merge sin aprobación, edición de permisos/variables CI, impresión de secretos, desactivar tests/lint/cobertura para pasar gates.

### 2.6 Secretos

Resolución vía referencias (`GITLAB_TOKEN_REF`) a variables de entorno o keychain del sistema; el runtime redacta patrones conocidos de salida, logs y artefactos antes de pasarlos al modelo. Detector de secretos como gate (`secrets_scan`).

### 2.7 Prompt injection

- Datos recuperados marcados como no confiables en el contrato (campo `trust: untrusted`).
- Ningún fichero del repositorio puede ampliar políticas; las políticas solo se leen de `.devkit/policies/` en la rama base.
- Validación de cada acción con efecto contra schema + PolicyEngine antes de ejecutarla.

### 2.8 Defensa redundante en servidor

Documentar y verificar (WP-03.7) branch protection, approvals y CODEOWNERS en el proveedor; el runtime lo comprueba como precondición de integración.

### 2.9 Herramientas de dispositivo y del CLI `android`

| Acción | Riesgo | Tratamiento |
|---|---|---|
| `android docs`, `android info`, `android describe`, `android layout`, `android screen capture/resolve`, `android emulator list` | R0 | Automático |
| `android emulator create/start/stop/remove`, `android run` y `adb shell input`, `screencap`, `am start`, `pm clear` del paquete bajo prueba, `logcat` filtrado, sobre **emulador** | R1 | Automático con lista blanca de comandos adb |
| Cualquier acción sobre **dispositivo físico** | R3 | Aprobación ligada al número de serie |
| `android sdk install/update/remove`, `android update`, `android init`, `android skills add/remove` | R3 | Modifican el entorno o los skills del agente: aprobación |
| `adb shell` arbitrario, `adb install` en físico, borrar datos ajenos, tocar ajustes del sistema | Prohibido | Denegado por el PolicyEngine |

Además: nunca teclear credenciales reales (solo cuentas de prueba), y el texto de `layout` o de las capturas es dato no confiable.

Telemetría: el CLI `android` envía nombres de comandos y opciones y trazas anonimizadas (`01b` §4.1). Propuesta: invocarlo siempre con `--no-metrics`, pendiente de aprobación de seguridad.

**iOS** (`01b` §4.2):

| Acción | Riesgo | Tratamiento |
|---|---|---|
| `xcrun simctl` sobre simuladores, `xcodebuild build/test`, `devicectl list` y `device info` | R0/R1 | Automático |
| `devicectl` instalar, lanzar o copiar ficheros en dispositivo físico | R3 | Aprobación por UDID |
| Activar "Allow external agents to use Xcode tools" y configurar `xcrun mcpbridge` | R3 | Lo hace el humano: expone el proyecto abierto en Xcode al agente |
| `devicectl manage pair`, material de firma | Prohibido | Denegado |

### 2.10 Skills remotos (origen oficial)

- Solo desde orígenes en lista blanca (p. ej. `github.com/android/skills`, `developer.android.com`); se registra tag, SHA y hash del contenido.
- Un skill remoto es instrucción de terceros: **no amplía permisos**; toda herramienta que pida pasa por el PolicyEngine.
- Los `scripts/` de un skill solo se ejecutan con aprobación y en sandbox (R3). Si una versión nueva añade scripts o herramientas, se revisa antes de usarla.
- `android skills add/update` escribe en directorios de agentes (R3); preferir `--project` apuntando a la caché del run.

## 3. Work packages

| WP | Entregable | Aceptación |
|---|---|---|
| WP-03.1 | Esquema `project.yaml` + validador + `project.lock.yaml` | Config inválida o con secreto falla con mensaje accionable |
| WP-03.2 | Perfil `mobile-safe-default.yaml` | Revisado por seguridad |
| WP-03.3 | PolicyEngine + tests de matriz de acciones | 100 % de la matriz R0–R4 cubierta |
| WP-03.4 | Protección de paths (glob, symlinks, rename) | Test: intento de escribir en path protegido vía symlink denegado |
| WP-03.5 | ApprovalService + `run approve` | Aprobación caduca, es de un solo uso y ligada a hash |
| WP-03.6 | Redactor de secretos y gate `secrets_scan` | Corpus de secretos sintéticos detectado; falsos positivos medidos |
| WP-03.7 | Checklist de protecciones de servidor por proveedor | Verificadas con documentación oficial (WP-01.2) |
| WP-03.8 | Sustituir Regla de Oro duplicada en orquestadores por llamada a `run start` | Un único punto de verdad; orquestadores solo delegan |
| WP-03.9 | Evolución del wizard para emitir `project.yaml` | Round-trip con el md actual sin pérdida |
| WP-03.10 | Lista blanca de adb/`android` CLI y regla de dispositivo físico (§2.9) | Test: shell arbitrario e instalación en físico denegados; emulador permitido |
| WP-03.11 | Política de skills remotos (§2.10): lista blanca de orígenes, fijado por SHA y hash, scripts con aprobación | Test: origen no permitido y script no aprobado denegados; cambio de versión con scripts nuevos exige revisión |

## 4. Criterios de aceptación del área

- El LLM no puede escribir en paths protegidos ni ejecutar R4 aunque lo pida.
- Toda decisión de política queda auditada con motivo.
- Aprobaciones no reutilizables y no autogenerables por el agente.

## 5. Entrada independiente

Puede entregarse sin los planes 04–07: `devtools policy check --action ... --path ...` y `devtools config validate` son útiles ya en el ciclo legado.

## 6. Riesgos

- Falsos positivos de paths bloqueando trabajo legítimo: perfil configurable + flujo extraordinario con aprobación R3.
- Divergencia entre política local y reglas del servidor: comprobación en precondición de INT.
