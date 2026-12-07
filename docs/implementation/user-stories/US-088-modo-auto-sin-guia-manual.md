---
id: US-088
title: Permitir ejecución automática sin bloquear INIT por la guía manual
source: devkit-local-backlog
validated_by: Solicitante en chat (opción A)
state: IN-PROGRESS
updated_at: 2026-12-07
---
# US-088 — Permitir ejecución automática sin bloquear INIT por la guía manual

**Como** persona que desarrolla con el runtime de DevKit,
**quiero** poder elegir ejecución automática sin que INIT exija una guía manual completa,
**para** llegar a DEV sin repetir planificación ni crear documentación que no voy a utilizar.

---

## Requerimientos de inicio

| ID | Requerimiento | Estado | Tipo | Evidencia/Nota |
|---|---|---|---|---|
| RQ-001 | Mantener aprobación humana explícita del plan y del cambio de área | Necesario | Técnico | No se permite que el modo automático conceda aprobaciones. |
| RQ-002 | Conservar el flujo manual actual y sus requisitos de guía | Necesario | Técnico | La guía debe seguir siendo completa y validada cuando se elige `manual`. |

## Criterios de aceptación

1. Dado un run cuyo modo de ejecución seleccionado es `auto`, cuando INIT valida y renderiza un plan sin tutorial manual, entonces puede completar la aprobación del plan y llegar a `INIT.READY` sin exigir ni generar una guía manual ficticia; el plan de implementación y el plan de pruebas siguen siendo obligatorios.
2. Dado un run cuyo modo de ejecución seleccionado es `manual`, cuando INIT valida y renderiza el plan, entonces exige y verifica la guía manual completa; una guía ausente o incompleta bloquea INIT con un motivo accionable.
3. La aprobación queda ligada al modo y al hash de la revisión del plan. Si cambia cualquiera de ellos, la aprobación anterior no permite pasar a DEV y se requiere una aprobación humana nueva.
4. El handoff de `INIT.READY` publica los documentos requeridos por el modo elegido y no presenta como disponible un documento inexistente.
5. Las pruebas automatizadas cubren ambos modos, la ausencia de plan o plan de pruebas, los cambios de hash y la discrepancia entre el modo aprobado y el modo solicitado; no se relajan otros gates ni se concede automáticamente ninguna aprobación.

## Solución funcional

- **Alcance técnico**: ajustar validación, renderizado y aprobación de planes, selección del modo y handoff de INIT para distinguir los requisitos `auto` y `manual`; actualizar las instrucciones compartidas afectadas y añadir pruebas de regresión.
- **Fuera de alcance**: cambios de producto en Transform Recipes o CardioScoring; relajar calidad, cobertura, seguridad o aprobaciones humanas.
- **Restricciones**: el modo y la revisión aprobada deben quedar trazables; no se aceptan documentos ficticios ni transiciones sin autorización.
- **Decisiones abiertas**: ninguna conocida; el diseño debe respetar los estados y contratos actuales del runtime.
- **Supuestos**: el usuario puede escoger `auto` o `manual` para el run y aprobar explícitamente el plan antes de DEV.

## Validación INVEST

| Criterio | Estado | Observación |
|---|---|---|
| Independiente | OK | Es una corrección acotada al flujo INIT/DEV del runtime. |
| Negociable | OK | Se fija el resultado y las salvaguardas; la implementación queda abierta. |
| Valiosa | OK | Evita bloquear DEV en modo automático por una guía que no se utilizará. |
| Estimable | OK | El alcance identifica validación, renderizado, aprobación, handoff e invariantes. |
| Small | OK | Se limita a un flujo y sus instrucciones/pruebas de regresión. |
| Testeable | OK | Los dos modos, los artefactos requeridos y los hashes son verificables. |

## Épica relacionada

EP-8 / EP-9 — ciclo de desarrollo y CLI DevTools.

## Prioridad

P1 — bloquea la ejecución de una historia de producto autorizada.

## Dependencias y restricciones

- **Dependencias funcionales/técnicas**: estado actual de INIT/DEV, validación de planes v3 y mecanismo de aprobación.
- **Riesgos aplicables**: permitir que un cambio de modo reutilice una aprobación obsoleta; romper la guía del flujo manual.
- **Pendientes de validación**: ninguno conocido.
- **Bloqueantes**: resolver la compatibilidad con los documentos requeridos en `INIT.READY` antes de cerrar el plan.

## Checklist de calidad

- [ ] `auto` no depende de la guía manual ni crea un sustituto ficticio.
- [ ] `manual` conserva la validación completa de la guía.
- [ ] Cambio de modo o hash invalida la aprobación previa y exige aprobación humana.
- [ ] Las pruebas cubren éxito, ausencia de artefactos obligatorios y discrepancias de aprobación.

## Casos de prueba

- **Funcionales/técnicos**:
  - Plan `auto` sin tutorial: validación/renderizado permitidos; plan de implementación y pruebas presentes.
  - Plan `manual` sin tutorial completo: INIT bloqueado con diagnóstico accionable.
  - Plan válido en ambos modos: la revisión y el modo aprobados coinciden antes de DEV.
- **Errores y recuperación**:
  - Falta el plan de implementación o el plan de pruebas: INIT bloqueado en ambos modos.
  - Cambia el hash o el modo después de aprobar: transición rechazada hasta nueva aprobación humana.

## Definition of Ready

- [x] Baseline del problema y resultado esperado registrados desde la autorización explícita en chat.
- [x] Dependencias del runtime identificadas en el repositorio.
- [x] Casos de prueba identificados.
- [ ] Plan de implementación revisado y aprobado por la persona.
