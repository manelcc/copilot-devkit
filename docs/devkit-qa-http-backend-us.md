# Borrador de US: fichas QA HTTP para servicios backend

**Estado:** soporte HTTP implementado en DevKit; adopción y pruebas de servicio pendientes en MyCardioChef. La corrección de integridad posterior bloquea `qa.commands` automáticos sin vínculo verificable al oráculo aprobado; ver decisión técnica.
**Identificador, prioridad y responsable:** pendientes de asignación.  
**Origen:** bloqueo de planificación de [US-FIX-01](https://gitlab.com/mycardiochef/backend-microservices/product-backlog/-/work_items/90), run `90-20261127-98e5d0`.

## Historia

**Como** equipo que usa DevKit para desarrollar servicios backend,  
**quiero** definir fichas QA de integración y E2E con operaciones y verificaciones HTTP, sin requerir un dispositivo móvil,  
**para** planificar y ejecutar pruebas de contratos y recorridos entre servicios con resultados y evidencias trazables.

## Contexto comprobado

- Antes de esta implementación, el esquema de `test_cards` aceptaba acciones de interfaz y comprobaciones de layout, logcat o pantalla, pero no una petición HTTP ni una aserción de respuesta HTTP/JSON.
- Antes de esta implementación, el validador rechazaba una ficha E2E automatizada con `device: none`, incluso cuando el recorrido solo implica servicios backend.
- Antes de la corrección de integridad, `devtools qa run-configured` ejecutaba comandos de integración configurados y recogía resultados, pero no acreditaba que verificasen el oráculo aprobado.
- En US-FIX-01 se necesita probar, con datos sintéticos, la autenticación HMAC, las respuestas HTTP y la propagación entre `middleware` y `cardioscoring`.
- La wiki externa puede tratarse como parche documental en LEARN. Su publicación real se verifica por separado y no forma parte de este bloqueo.

## Criterios de aceptación

1. Dada una ficha de integración backend, se pueden declarar una petición HTTP y comprobaciones explícitas del estado y del contenido JSON esperado, incluyendo presencia, ausencia y valores `null`, `0` y `false` diferenciados.
2. Dada una ficha E2E que solo afecta a servicios backend, el plan puede declarar `device: none` sin relajar la exigencia de dispositivo para recorridos móviles que lo necesitan.
3. Las fichas backend conservan identificador, criterios de aceptación, precondiciones, pasos ordenados, resultado esperado y evidencias; los unit tests siguen siendo responsabilidad de DEV.
4. Una ejecución backend usa un runner aprobado y verificable. Si en el futuro se restablece la ejecución automática de `qa run-configured`, debe acreditar el oráculo aprobado, conservar comandos sin shell y, en multirrepositorio, el `repo_id` del checkout correspondiente.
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
- **Compatibilidad:** mantener los flujos Android y backend cuyo plan y evidencias puedan vincularse a la aprobación; no aceptar comandos cuyo oráculo no pueda acreditarse.
- **Implementación abierta:** DevKit debe decidir si incorpora acciones HTTP nativas o una referencia verificable a pruebas de un runner aprobado; un comando que solo devuelve éxito no basta.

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

## Decisión técnica implementada en DevKit

- Se añade `qa run-http-cards` para peticiones HTTP declarativas. `qa run-configured` rechaza explícitamente los `qa.commands` automáticos hasta que exista un vínculo verificable con el oráculo aprobado; para campañas totalmente manuales sigue disponible con `--manual-only`.
- Las fichas HTTP usan `http_request` y `http_assert` (`status`, `json_present`, `json_absent`, `json_equals`); aceptan `device: none` solo si no mezclan pasos de dispositivo.
- El destino debe coincidir con `qa.http.allowed_hosts` de `.devkit/project.yaml`; no se siguen redirects. Las variables `env:NOMBRE` se resuelven durante la ejecución y sus valores y campos JSON sensibles se redactan antes de guardar evidencia.
- La firma opcional HMAC-SHA256 v1 usa el contrato ya definido en DevKit y las referencias `INTERNAL_AUTH_SERVICE_ID`, `INTERNAL_AUTH_KEY_ID` e `INTERNAL_AUTH_SECRET`.
- Los informes conservan build, entorno, versión y hash de la evidencia. Los casos HTTP y Android pueden combinarse con `--merge`; los fallos de servicio se clasifican como entorno y las respuestas/oráculos incorrectos como defecto de producto.
- INIT aprueba las fichas y los pasos efectivos de los flujos `use`; matriz, informe y evidencia de ejecución conservan sus hashes. Una modificación de la ficha o de un flujo exige nueva aprobación y nueva evidencia QA; planes antiguos con `use` sin snapshot requieren revalidación en INIT. Los hashes no sustituyen una firma ni demuestran por sí solos la ejecución.

La integración sintética del runner está cubierta en DevKit. MyCardioChef aún debe añadir sus propias fichas y la prueba de integración entre middleware y cardioscoring, incluida la comprobación de que una firma de una ruta no autentica otra; el runner firma la ruta realmente solicitada y no ofrece una opción para firmar una ruta distinta.

## Activación en MyCardioChef

1. Actualiza el paquete CLI `devtools` a una versión que incluya `qa run-http-cards` (en desarrollo local: `python -m pip install -e <ruta-a-DEVKIT>/cli-tools`). `devtools sync` actualiza skills y agentes, pero no instala ni actualiza el CLI.
2. Sincroniza los artefactos de agentes/skills si MyCardioChef los consume: `devtools sync --dry-run` y después `devtools sync`.
3. En `.devkit/project.yaml`, conserva los frameworks aprobados existentes y añade el host exacto del entorno de pruebas:

   ```yaml
   qa:
     approved_frameworks:
       integration: pytest
     http:
       allowed_hosts:
         - "middleware:8080"
         - "cardioscoring:8080"
   ```

   Ajusta los host:puerto a los servicios QA reales. `--base-url` debe tener uno de esos mismos host:puerto. No uses hosts de producción.
4. Añade `test_cards` al plan aprobado de la US. Las fichas HTTP deben declarar `device: none`, `automation: full` y solo pasos `http_request`/`http_assert`. Ejemplo ilustrativo:

   ```json
   {
     "id": "TC-HTTP-SCORE",
     "title": "Middleware llama a cardioscoring",
     "layer": "integration",
     "automation": "full",
     "device": "none",
     "ac_refs": ["AC-1"],
     "steps": [
       {
         "kind": "http_request",
         "method": "POST",
         "path": "/api/v1/score",
         "headers": {"X-Request-ID": "env:QA_REQUEST_ID"},
         "json": {"sample": "synthetic"},
         "auth": {
           "scheme": "hmac-sha256-v1",
           "service_id": "env:INTERNAL_AUTH_SERVICE_ID",
           "key_id": "env:INTERNAL_AUTH_KEY_ID",
           "secret": "env:INTERNAL_AUTH_SECRET"
         }
       },
       {"kind": "http_assert", "check": "status", "expect": 200},
       {"kind": "http_assert", "check": "json_present", "path": "result"},
       {"kind": "http_assert", "check": "json_equals", "path": "result.score", "expect": 0}
     ]
   }
   ```

5. Inyecta `INTERNAL_AUTH_SERVICE_ID`, `INTERNAL_AUTH_KEY_ID`, `INTERNAL_AUTH_SECRET` y las demás variables de prueba en el entorno efímero del runner/CI. Usa claves y datos sintéticos; no los incluyas en el JSON del plan ni en ficheros versionados.
6. Con servicios QA ya iniciados, crea el plan y ejecuta:

   ```sh
   devtools qa plan <run> --acceptance ac.json --build-sha <hash> --cards plan.json --evidence
   devtools qa cases <run> --acceptance ac.json --evidence
   devtools qa run-http-cards <run> --cards plan.json --base-url http://middleware:8080 \
     --build-sha <hash> --environment-id mycardiochef-qa --target-version <version>
   devtools qa execute <run> --report <run-dir>/qa/raw-report.json --evidence
   ```

   Si el plan mezcla fichas Android y HTTP, combina el informe del otro runner mediante `--merge`; no se cierra QA hasta cubrir todos los casos y AC. Para el criterio de firma asociada a ruta, añade además un test de integración del receptor/servicio en MyCardioChef que presente una firma válida para una ruta y la reutilice en otra; el runner no tiene una opción para falsificar la ruta firmada.