# Convenciones Gradle Kotlin DSL (Android)

## Estructura recomendada

```
settings.gradle.kts
build.gradle.kts                 # solo plugins con `apply false`
gradle/libs.versions.toml        # única fuente de versiones
build-logic/                     # included build con convention plugins
  settings.gradle.kts
  convention/build.gradle.kts
  convention/src/main/kotlin/    # AndroidLibraryConventionPlugin.kt, etc.
app/  feature/*/  domain/  data/  core/*/
```

## Reglas

| Regla | Severidad si se viola |
|---|---|
| Scripts en Kotlin DSL (`.gradle.kts`), sin mezclar Groovy salvo migración en curso | LOW |
| Versiones y coordenadas en `libs.versions.toml`; sin literales en `build.gradle.kts` | MEDIUM |
| Configuración común (compileSdk, JVM target, lint, Compose) en convention plugins, no copiada por módulo | MEDIUM |
| `build-logic` como included build (`includeBuild`) en lugar de `buildSrc` en proyectos grandes (invalida menos caché) | LOW |
| `implementation` por defecto; `api` solo si el tipo aparece en la API pública del módulo | HIGH |
| Dependencias entre módulos con *type-safe project accessors* (`projects.core.ui`) cuando estén habilitados | LOW |
| `namespace` único y explícito por módulo Android; sin `package` en el manifest | MEDIUM |
| Sin ciclos entre módulos | CRITICAL |
| Sin lógica de negocio ni tareas con efectos laterales en `build.gradle.kts` | HIGH |
| Caché de configuración y build paralelo no deshabilitados sin motivo documentado | LOW |

## Fragmentos de referencia

Catálogo:

```toml
[versions]
kotlin = "<versión del proyecto>"

[libraries]
androidx-core-ktx = { module = "androidx.core:core-ktx", version.ref = "androidx-core" }

[plugins]
android-library = { id = "com.android.library", version.ref = "agp" }
```

Módulo que usa el convention plugin:

```kotlin
plugins {
    alias(libs.plugins.devkit.android.library)
}

android { namespace = "com.example.feature.login" }

dependencies {
    implementation(projects.domain)
}
```

Las versiones concretas las fija el proyecto; este skill no las impone. Para saber la última versión estable consultar la documentación oficial.
