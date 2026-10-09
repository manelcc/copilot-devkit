---
name: devkit-clean-architecture
description: >
  Guía de arquitectura limpia para Kotlin server-side: reglas de dependencia,
  límites de capas (domain/application/infrastructure/entrypoint), diseño de use cases,
  puertos/adapters y validación de imports entre capas.
applyTo:
  - "**/*.kt"
triggers:
  - "clean architecture"
  - "cómo estructuro este use case"
  - "regla de dependencias"
  - "layer violation"
  - "arquitectura por capas"
  - "ports and adapters"
non_triggers:
  - Generación de pipelines CI/CD (usar skills *-cicd)
  - Revisión de estilo/código limpio sin foco arquitectónico (usar devkit-clean-code-guardian)
---

# Clean Architecture Kotlin

## Purpose

Definir y aplicar una arquitectura limpia en servicios Kotlin, manteniendo
acoplamiento bajo y direccionalidad correcta de dependencias.

## When to use

- Diseñar o revisar un use case, repositorio o límite de capas en un servicio Kotlin.
- Validar imports entre capas.

## When NOT to use

- Auditoría sistémica de calidad (usar `devkit-clean-architecture-quality`).
- Estilo y legibilidad sin foco arquitectónico (usar `devkit-clean-code-guardian`).

## Inputs

- Paquetes o módulos afectados y, si existe, la estructura actual de capas.

## Steps

1. Identificar la capa de cada clase afectada.
2. Aplicar las reglas base y el checklist.
3. Proponer el refactor mínimo por prioridad.

## Reglas base

- `domain` no depende de ninguna otra capa.
- `application` depende de `domain` y define puertos (interfaces).
- `infrastructure` implementa puertos de `application`.
- `entrypoint` (Ktor/Spring controllers, MCP handlers) solo orquesta y delega en `application`.
- Nunca importar `infrastructure` desde `domain` o `application`.

## Checklist rápido

- Use case sin acceso directo a framework o DB.
- Repositorio definido como interfaz en `application/domain` e implementación en `infrastructure`.
- DTOs de entrada/salida aislados del modelo de persistencia.
- Wiring en DI (`Koin`/equivalente) en capa de composición.

## Expected outputs

Cuando se use esta skill, entregar:

1. Diagnóstico de capas actuales.
2. Violaciones detectadas (si existen).
3. Propuesta mínima de refactor por prioridad.
4. Estructura objetivo de paquetes y dependencias.

## Validation

- Ningún import de `infrastructure` en `domain` ni `application`.
- Cada violación citada con fichero y línea.

## Examples

- "¿Dónde pongo la interfaz del repositorio de usuarios?" → en `application`/`domain`; la implementación en `infrastructure`.
