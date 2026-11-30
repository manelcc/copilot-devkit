# Borrador de US: fichas QA HTTP para servicios backend

**Estado:** propuesta para revisión por el equipo de DevKit.  
**Identificador, prioridad y responsable:** pendientes de asignación.  
**Origen:** bloqueo de planificación de [US-FIX-01](https://gitlab.com/mycardiochef/backend-microservices/product-backlog/-/work_items/90), run `90-20261127-98e5d0`.

## Historia

**Como** equipo que usa DevKit para desarrollar servicios backend,  
**quiero** definir fichas QA de integración y E2E con operaciones y verificaciones HTTP, sin requerir un dispositivo móvil,  
**para** planificar y ejecutar pruebas de contratos y recorridos entre servicios con resultados y evidencias trazables.

## Contexto comprobado

- El esquema actual de `test_cards` acepta acciones de interfaz y comprobaciones de layout, logcat o pantalla, pero no una petición HTTP ni una aserción de respuesta HTTP/JSON.
- El validador rechaza una ficha E2E automatizada con `device: none`, incluso cuando el recorrido solo implica servicios backend.
- `devtools qa run-configured` ya permite ejecutar comandos de integración configurados y recoger sus resultados; esta historia no debe presentar esa funcionalidad como inexistente.
- En US-FIX-01 se necesita probar, con datos sintéticos, la autenticación HMAC, las respuestas HTTP y la propagación entre `middleware` y `cardioscoring`.
- La wiki externa puede tratarse como parche documental en LEARN. Su publicación real se verifica por separado y no forma parte de este bloqueo.

## Criterios de aceptación

1. Dada una ficha de integración backend, se pueden declarar una petición HTTP y comprobaciones explícitas del estado y del contenido JSON esperado, incluyendo presencia, ausencia y valores `null`, `0` y `false` diferenciados.
2. Dada una ficha E2E que solo afecta a servicios backend, el plan puede declarar `device: none` sin relajar la exigencia de dispositivo para recorridos móviles que lo necesitan.
3. Las fichas backend conservan identificador, criterios de aceptación, precondiciones, pasos ordenados, resultado esperado y evidencias; los unit tests siguen siendo responsabilidad de DEV.
4. Una ejecución backend usa un runner aprobado y verificable. Si se emplea `qa run-configured`, conserva su ejecución de comandos sin shell y, en multirrepositorio, el `repo_id` del checkout correspondiente.
5. Si el estado HTTP o una comprobación JSON no coincide, o el servicio no responde, la prueba queda fallida o bloqueada con una causa explícita; nunca se registra como superada.
6. El resultado identifica caso, entorno y versión o hash del build y conserva evidencia nativa verificable con hash. En multirrepositorio, cualquier cambio en los árboles vinculados invalida la evidencia que corresponda.
7. Credenciales y datos sensibles se resuelven mediante referencias autorizadas, nunca se incluyen en el plan ni en las evidencias, y se redactan de solicitudes, respuestas y logs. Las pruebas utilizan datos sintéticos.
8. Las fichas móviles y la ejecución backend ya existentes mantienen su comportamiento. Una ficha válida previamente no queda invalidada únicamente por introducir este soporte.
9. Hay pruebas automatizadas de petición y respuesta correctas, estado HTTP inesperado, JSON incorrecto o ausente, indisponibilidad del servicio, ausencia de credenciales y compatibilidad con fichas móviles.
10. Una prueba de integración muestra un recorrido sintético entre dos servicios con autenticación interna y verifica que una firma asociada a una ruta no autentica otra, sin registrar secretos.

## Alcance y restricciones

- **Incluye:** contrato de fichas, validación, selección del runner, ejecución o integración con el runner configurado, evidencia y documentación necesaria.
- **Fuera:** implementar el score de US-FIX-01, desplegar servicios de producción o modificar reglas clínicas.
- **Seguridad:** no introducir tokens, claves ni datos reales en fixtures, planes, logs o informes.
- **Compatibilidad:** mantener los flujos Android y el runner backend configurable existentes.
- **Implementación abierta:** DevKit debe decidir si incorpora acciones HTTP nativas o una referencia verificable a pruebas de un runner aprobado; el comportamiento observable anterior es obligatorio en ambas opciones.

## Riesgos y dependencias

- El runner configurado puede ejecutar comandos backend, pero cada caso necesita un comando y una fuente de evidencia identificados; un comando que solo devuelve éxito no acredita las aserciones HTTP.
- La captura de solicitudes, respuestas y logs puede revelar credenciales o datos personales si no se redacta antes de persistirlos.
- Deben conservarse la integridad de evidencias, las políticas de aprobación y la invalidación por cambios del build en runs multirrepositorio.
- La disponibilidad de servicios, configuración QA y datos sintéticos del entorno de prueba debe confirmarse antes de ejecutar las fichas.

## Validación INVEST

| Criterio | Estado | Observación |
|---|---|---|
| Independiente | Pendiente | Confirmar dependencias del runner y del esquema de planes. |
| Negociable | Sí | La solución técnica queda abierta; los resultados verificables no. |
| Valiosa | Sí | Permite expresar y acreditar integración backend sin simular pruebas móviles. |
| Estimable | Pendiente | El equipo de DevKit debe revisar alcance y esfuerzo. |
| Small | Pendiente | Confirmar si contrato y ejecución caben en una historia. |
| Testeable | Sí | Los criterios definen resultados y errores observables. |

## Definition of Ready

- [ ] Equipo de DevKit confirma identificador, responsable, prioridad y estimación.
- [ ] Se revisan duplicados en el backlog de DevKit y se acuerda el alcance.
- [ ] Se acuerda el runner y el formato de evidencia, incluida la gestión segura de credenciales.
- [ ] Se confirma compatibilidad con fichas móviles y con runs multirrepositorio.

## Definition of Done

- [ ] Criterios de aceptación y pruebas automatizadas superados.
- [ ] Documentación de autoría y ejecución de fichas backend actualizada.
- [ ] Evidencia de regresión móvil y backend revisada.
- [ ] Ejemplo sintético entre servicios ejecutado y evidencias verificadas sin secretos.