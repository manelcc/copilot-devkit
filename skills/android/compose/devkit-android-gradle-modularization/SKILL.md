---
name: devkit-android-gradle-modularization
description: >
  Convenciones Gradle Kotlin DSL y modularización por capas para apps Android/Kotlin:
  version catalogs, convention plugins, módulo build-logic, reglas de dependencia entre
  módulos (app, feature, domain, data, core) y validación del grafo de módulos.
triggers:
  - "gradle kotlin dsl android"
  - "modularizar app android por capas"
  - "crear modulo gradle android"
  - "convention plugin gradle"
  - "version catalog libs.versions.toml"
  - "revisar grafo de modulos gradle"
non_triggers:
  - "pipeline ci"
  - "backend ktor gradle"
  - "ios swiftui"
  - "migrar agp"
---

# Android Gradle Modularization

## Purpose
Definir cómo se estructura y configura un proyecto Android multi-módulo con Gradle Kotlin DSL (`*.gradle.kts`): qué módulos existen, quién puede depender de quién, cómo se centralizan versiones y configuración, y cómo se verifica que el grafo respeta la arquitectura por capas. Complementa a `devkit-android-patterns` (patrones de código) y `devkit-android-clean-architecture-quality` (auditoría), que no cubren la capa de build.

## When to use
- Crear un módulo nuevo (feature, domain, data, core, build-logic) en una app Android.
- Dividir un módulo monolítico `:app` en capas.
- Introducir o revisar `gradle/libs.versions.toml`, convention plugins o `build-logic`.
- Auditar dependencias entre módulos (ciclos, `api` vs `implementation`, módulos que saltan capas).
- Migrar scripts Groovy (`build.gradle`) a Kotlin DSL.

## When NOT to use
- Actualizaciones de AGP, Navigation 3 y similares: usar los skills oficiales (`agp-9-upgrade`, `navigation-3`) según ADR-009/010.
- Backend Kotlin/Ktor: usar `devkit-clean-architecture` y el orquestador backend.
- KMP/CMP (`commonMain`, targets): perfil propio.
- Código de UI o patrones de diseño: `devkit-jetpack-compose-patterns` y `devkit-android-patterns`.

## Inputs
- `settings.gradle(.kts)` y `build.gradle(.kts)` de los módulos afectados.
- `gradle/libs.versions.toml` si existe, y el módulo `build-logic`/`buildSrc` si existe.
- Capas deseadas y la US o el cambio a realizar.
- Comando de build confirmado en INIT (`./gradlew`).

## Steps
1. **Inventariar el grafo**: listar módulos de `settings.gradle(.kts)` y sus `project(":x")` por configuración. Fuente: `./gradlew projects` y los `build.gradle.kts`.
2. **Clasificar cada módulo** por capa (ver `references/module-layers.md`): `app`, `feature:*`, `domain`, `data`, `core:*`, `build-logic`.
3. **Validar la dirección de dependencias**: `app → feature → domain ← data`; `core` no depende de capas superiores; `domain` es Kotlin/JVM puro, sin Android.
4. **Revisar la configuración Gradle** (ver `references/gradle-kts-conventions.md`): Kotlin DSL, catálogo de versiones, convention plugins en lugar de bloques `android {}` duplicados, `implementation` por defecto y `api` solo si el tipo forma parte de la API pública.
5. **Aplicar el cambio** (módulo nuevo, mover código, extraer convention plugin) con pasos pequeños; mantener `namespace` y `settings.gradle.kts` coherentes.
6. **Verificar**: `./gradlew projects`, build del módulo afectado y de sus dependientes, tests unitarios; comprobar que no aparecen ciclos ni dependencias hacia arriba.
7. **Reportar** con severidad CRITICAL/HIGH/MEDIUM/LOW y evidencia (fichero y línea).

### Per-file references
- `references/gradle-kts-conventions.md`
- `references/module-layers.md`

## Expected outputs
- Mapa de módulos con capa y dependencias declaradas.
- Hallazgos priorizados (ciclos, dependencias hacia arriba, `api` innecesario, versiones hardcodeadas, configuración duplicada entre módulos).
- Cambios Gradle mínimos para el módulo o la migración pedida.
- Evidencia de verificación (comando y resultado).

## Validation
- `./gradlew projects` lista los módulos esperados y el build compila sin ciclos.
- Ningún `build.gradle.kts` declara versiones literales fuera de `libs.versions.toml`.
- `domain` no importa `android.*` ni `androidx.*`.
- Los módulos `feature` no dependen entre sí; se comunican vía contratos en `domain` o `core`.

## Safety
- No tocar `gradle/wrapper/**`, keystores ni `google-services.json` (rutas protegidas del perfil Android, ADR-005).
- Los cambios de versión mayor de AGP, Kotlin o Gradle requieren plan aprobado y política de dependencias (R3).
- No añadir plugins ni repositorios nuevos sin aprobación.

## Examples
- "Crea el módulo `:feature:login` siguiendo las capas del proyecto."
- "Extrae la configuración Android duplicada a un convention plugin."
- "Revisa si `:data` depende de `:feature:*` o si hay ciclos."
