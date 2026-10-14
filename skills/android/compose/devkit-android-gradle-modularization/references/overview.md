# Overview — Android Gradle Modularization

Índice de referencias del skill `devkit-android-gradle-modularization`.

- [gradle-kts-conventions.md](gradle-kts-conventions.md): estructura Gradle Kotlin DSL, version catalog, convention plugins y reglas con severidad.
- [module-layers.md](module-layers.md): capas de módulos (`app`, `feature`, `domain`, `data`, `core`, `build-logic`), dirección de dependencias y violaciones típicas.

```mermaid
flowchart LR
    app --> feature
    feature --> domain
    data --> domain
    app --> core
    feature --> core
    data --> core
```

Orden de lectura recomendado: primero `module-layers.md` para clasificar el grafo y después `gradle-kts-conventions.md` para revisar la configuración de cada módulo.
