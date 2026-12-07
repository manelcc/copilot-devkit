# Capas de módulos y reglas de dependencia

## Capas

| Módulo | Contenido | Tipo de plugin | Puede depender de |
|---|---|---|---|
| `:app` | Application, DI raíz, navegación global, manifest | `com.android.application` | `feature:*`, `core:*`, `domain`, `data` (solo para el grafo DI) |
| `:feature:<nombre>` | Pantallas, ViewModel, estado de UI | `com.android.library` | `domain`, `core:*` |
| `:domain` | Entidades, casos de uso, interfaces de repositorio | `kotlin("jvm")` (sin Android) | nada del proyecto (como mucho `core:common` JVM) |
| `:data` | Implementación de repositorios, red, base de datos, mappers | `com.android.library` o JVM | `domain`, `core:*` |
| `:core:<nombre>` | UI compartida, diseño, red base, utilidades | library | solo otros `core:*` inferiores |
| `:build-logic` | Convention plugins | included build | nada del proyecto |

## Dirección permitida

```
app ──► feature ──► domain ◄── data
 │         │                    │
 └─────────┴────────► core ◄────┘
```

## Violaciones típicas

| Violación | Severidad |
|---|---|
| Ciclo entre módulos | CRITICAL |
| `domain` con `android.*`/`androidx.*` o dependiendo de `data` | CRITICAL |
| `feature` dependiendo de otro `feature` | HIGH |
| `data` o `core` dependiendo de `feature` o `app` | HIGH |
| `feature` usando clases de `data` directamente (saltarse `domain`) | HIGH |
| Módulo "cajón de sastre" (`core:common`) con responsabilidades mezcladas | MEDIUM |
| Módulo con un solo fichero sin motivo de aislamiento | LOW |

## Proyectos con pocas capas o legacy

Si el proyecto tiene pocas capas (p. ej. `:app` + `:data`), mantener la dirección de dependencias y extraer módulos de forma incremental. No imponer la estructura completa en un único cambio.

## Verificación

- `./gradlew projects` para el listado.
- `./gradlew :<módulo>:dependencies --configuration implementation` para el grafo de un módulo.
- Búsqueda de imports prohibidos en `domain` (`android.`, `androidx.`).
