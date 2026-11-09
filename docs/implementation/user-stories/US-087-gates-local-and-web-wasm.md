# US-087 — Ejecutar gates con base local y smoke web/WASM

**Como** equipo de desarrollo que utiliza DevKit,
**quiero** que las auditorías acepten una rama base local y que el smoke se adapte al target web/WASM,
**para** validar proyectos sin remoto ni plataforma móvil sin exigir infraestructura inexistente.

---

## Requerimientos de inicio

| ID | Requerimiento | Estado | Tipo | Evidencia/Nota |
|---|---|---|---|---|
| RQ-001 | Identificar la fuente y precedencia de la rama base entre configuración del proyecto y argumento explícito | Pendiente | Técnico | El contrato debe admitir `develop` local en proyectos sin remoto. |
| RQ-002 | Definir el runner y el formato de pasos para el smoke web/WASM | Pendiente | Técnico | Debe ejecutar el navegador y producir evidencia verificable. |
| RQ-003 | Configurar el runtime y el tracker del repositorio DevKit para iniciar el run | Necesario | Técnico | No existe `.devkit/project.yaml` en el repositorio DevKit. |

## Criterios de aceptación

1. Dada una rama base local seleccionada que existe, cuando se ejecutan Clean Code y Clean Architecture en un repositorio sin remoto, entonces ambas auditorías comparan el working tree y los commits de la rama contra esa base sin requerir `origin/develop`.
2. Los informes indican la referencia utilizada, si es local o remota, y su SHA; no afirman que se utilizó un remoto cuando la base fue local.
3. Si la base seleccionada no existe o no es accesible, el preflight falla con un mensaje accionable. No cambia de base silenciosamente ni crea referencias remotas ficticias.
4. Dado un proyecto cuyo target UI es web/WASM, cuando se ejecuta el gate de smoke con pasos de navegador configurados, entonces se ejecutan esos pasos y se registra su resultado y evidencia sin exigir configuración ni herramientas Android.
5. Si un paso web/WASM falla, falta el ejecutor o no se obtiene la evidencia requerida, el gate no informa éxito y explica la causa.
6. Los proyectos Android/iOS conservan el comportamiento actual del smoke de dispositivo.
7. La resolución de base y del target no desactiva reglas de calidad, análisis semántico, hallazgos ni otros gates.

## Solución funcional

- **Alcance técnico**: adaptar los preflight de Clean Code y Clean Architecture para aceptar una base local explícita; hacer que el smoke gate seleccione el runner de navegador para targets web/WASM y mantenga el runner de dispositivo para targets móviles; añadir pruebas y documentación.
- **Fuera de alcance**: crear remotos o referencias `origin/*` ficticias, añadir una plataforma Android al proyecto BANKINTER-DASHBOARD-MOBILE o relajar los quality gates.
- **Restricciones**: la base elegida debe existir y quedar registrada; el smoke solo puede pasar con ejecución y evidencia verificables.
- **Decisiones abiertas**: fuente y precedencia de la base; esquema y runner para los pasos de smoke web/WASM.
- **Supuestos**: DevKit debe seguir soportando proyectos con remoto y proyectos móviles; un proyecto puede declarar como base una rama local, por ejemplo `develop`.

## Validación INVEST

| Criterio | Estado | Observación |
|---|---|---|
| Independiente | OK | Es una mejora del flujo de quality gates de DevKit. |
| Negociable | OK | El contrato está definido; los mecanismos de configuración quedan abiertos. |
| Valiosa | OK | Evita bloqueos falsos en proyectos locales y web/WASM. |
| Estimable | Pendiente | Falta decidir la configuración de base y el runner web. |
| Small | Pendiente | Abarca auditorías y smoke; dividir si la estimación excede un sprint. |
| Testeable | OK | Los escenarios local, remoto, web/WASM y móvil son verificables. |

## Épica relacionada

No definida.

## Prioridad

Pendiente de priorización.

## Dependencias y restricciones

- **Dependencias funcionales/técnicas**: configuración del runtime DevKit y acceso al tracker; definición del runner de navegador disponible para los proyectos consumidores.
- **Riesgos aplicables**: regresión en proyectos con remoto; considerar suficiente un comando de compilación como smoke sin ejecutar el navegador.
- **Pendientes de validación**: precedencia de referencias local/remota; formato de configuración y evidencia del smoke web/WASM.
- **Bloqueantes**: resolver RQ-001 y RQ-002 antes de cerrar el plan de implementación.

## Checklist de calidad

- [ ] Repositorios con remoto mantienen sus auditorías y smoke actuales.
- [ ] Repositorios locales pueden auditar contra una rama base existente sin configurar un remoto.
- [ ] El smoke web/WASM ejecuta el navegador y produce evidencia verificable.
- [ ] La ausencia de base o runner produce un bloqueo explícito, nunca un falso éxito.

## Casos de prueba

- **Funcionales/técnicos**:
  - Repositorio sin remotos con `develop` local: ambas auditorías terminan contra `develop` y registran su SHA.
  - Repositorio con `origin/develop`: el comportamiento remoto existente se conserva.
  - Proyecto web/WASM con pasos configurados: el navegador ejecuta el smoke y se registra la evidencia.
  - Proyecto móvil: se ejecuta el smoke de dispositivo existente.
- **Errores y recuperación**:
  - La base seleccionada no existe: preflight bloqueado con referencia a la rama ausente.
  - El runner web/WASM no existe, falla o no produce la evidencia configurada: gate fallido o bloqueado, nunca superado.

## Definition of Ready

- [ ] Se acuerda la fuente y precedencia de la rama base.
- [ ] Se identifica el runner de navegador y la evidencia esperada para web/WASM.
- [ ] Se confirma el runtime y el tracker del repositorio DevKit.
- [ ] Los casos de prueba y la compatibilidad con targets móviles quedan cubiertos.
