# DevKit: recuperar runs con pruebas manuales y aprobaciones de chat

Guia comun para proyectos consumidores Android, iOS, Kotlin/Ktor, Java y Python. El flujo pertenece al runtime agentico de DevKit, no a una plataforma concreta.

Fecha: 2026-11-09. Implementacion local, pendiente de distribuir al proyecto consumidor.

Origen: solicitudes DEVKIT-01 a DEVKIT-05 de un proyecto iOS. Los identificadores y fechas de aquel incidente no son instrucciones para otros runs. Esta guia no autoriza excepciones, atestigua pruebas ni permite saltar areas. No se ha operado sobre ningun run consumidor.

## 1. Alcance y diferencias entre stacks

Las aprobaciones de excepciones, la validacion de eventos, las atestaciones QA y la revision de historia/plan son comunes a los stacks. No es necesario instalar un SDK movil para registrar una aprobacion de chat en un backend.

`gate smoke` conserva el identificador `device_smoke` y su ruta automatica de UI/dispositivo. No sustituir por el un smoke HTTP o un gate backend ya configurado: usar los gates y comandos QA que correspondan al proyecto. La ruta manual explicita valida el contrato comun y no detecta la plataforma por su nombre.

| Concepto del contrato | Android | iOS | Backend JVM (Kotlin/Ktor/Java) | Backend Python |
|---|---|---|---|---|
| `app_id` | Application ID | Bundle ID | Identificador del servicio | Identificador del servicio |
| `device` | Dispositivo/emulador | Dispositivo/simulador | Host, pod o instancia probada | Host, pod o instancia probada |
| `os` | Version de Android | Version de iOS | OS/runtime real del target | OS/runtime real del target |
| `binary` | Artefacto instalado y su correspondencia con el build | Ejecutable del .app y su correspondencia con el build | JAR/distribucion o artefacto de imagen verificable | Wheel/distribucion o artefacto de imagen verificable |
| `installation_record` | Registro de instalacion en el target | Registro de instalacion en el target | Registro de despliegue de esa version en esa instancia | Registro de despliegue de esa version en esa instancia |

Los nombres `device`, `binary` e `installation` son campos actuales del esquema: no renombrarlos en el JSON. En backend describen el target, el artefacto distribuido y su despliegue. Una URL, etiqueta Docker mutable o nombre de paquete sin huella y procedencia no identifica lo probado. `binary` requiere un archivo real con tamano y SHA-256; una referencia remota no sustituye ese archivo ni demuestra su despliegue.

**Limite actual:** cada caso de la nueva ruta manual exige captura PNG/JPG o video MP4, tambien en backend. Logs, trazas o respuestas HTTP pueden complementar esa evidencia, pero no reemplazan la captura/video. No hay un modo log-only en esta entrega. El contrato comun tampoco implica que todos los stacks tengan un runner automatico nativo implementado.

## 2. Actualizar CLI y artefactos

Actualizar la copia de DevKit que suministra el CLI con la entrega validada. Si la instalacion es editable, ya usa los fuentes de esa copia; en otro caso reinstalar en el entorno Python que proporciona `devtools`:

```sh
python3 -m pip install -e /ruta/a/DEVKIT/cli-tools
devtools gate smoke --help
devtools qa attest --help
```

Ambas ayudas deben mostrar `--manual-report`, `--request-approval` y `--approval-id`. No basta actualizar las skills: el cambio esta en el runtime Python. Registrar la revision y los cambios locales de la instalacion; un HEAD por si solo no identifica una copia modificada. No reinstalar en otro interprete distinto del usado por el ejecutable `devtools`.

Desde la raiz del proyecto consumidor, revisar el origen/revision de su manifest y sincronizar las skills actualizadas:

```sh
devtools sync --dry-run
devtools sync
```

No usar `--force` para sobrescribir cambios locales del consumidor. Un origen git fijado a una revision anterior no incorporara estos cambios hasta actualizarse a una entrega que los contenga. No hacer `git pull` ciego sobre una copia de DevKit con modificaciones locales.

## 3. Inventario del run

Ejecutar desde la raiz del proyecto consumidor y sustituir el valor por su run real:

```sh
RUN='<run-id>'
devtools run status "$RUN" --json
devtools run next "$RUN" --json
devtools run approvals "$RUN" --json
devtools run events "$RUN" --validate
```

Se reconocen los eventos historicos `qa_policy_set` como categoria `policy`, sin modificarlos. Otros errores de esquema siguen siendo errores y hay que revisarlos.

Comprobar el estado y la revision de historia/plan antes de aplicar evidencia. En el step correspondiente, un run `blocked` permite registrar la atestacion manual; antes del checkpoint debe volver a `active` mediante el procedimiento normal:

```sh
devtools run resume "$RUN" --note "Bloqueo corregido; se reevaluaran los gates con evidencia real"
```

Reanudar no supera ningun gate. No reanudar un run pausado por otra decision humana sin su autorizacion.

## 4. Excepcion de Clean Code

Consultar los identificadores reales del hallazgo y la aprobacion. Si la aprobacion sigue granted, vigente y vinculada al mismo run, estado, finding y hash:

```sh
devtools decision apply-exception "$RUN" <finding-id> <approval-id>
```

Si ha caducado o cambio el contexto, solicitar una nueva:

```sh
devtools decision request-exception "$RUN" <finding-id> --justification "Motivo concreto revisado por la persona"
```

Mostrar la solicitud a la persona y, solo tras su autorizacion especifica, usar el ID devuelto:

```sh
devtools run grant "$RUN" <approval-id> --user-message "<cita literal de la autorizacion real>"
devtools decision apply-exception "$RUN" <finding-id> <approval-id>
```

El canal terminal conserva `devtools run approve`. No inventar usuario ni reemplazar la cita por un nombre. La cita es evidencia declarada de chat, no autenticacion independiente del proveedor.

Reevaluar el informe real, usando su ruta existente y el checkout/worktree correcto:

```sh
devtools findings check "$RUN" <clean-code-findings.json> --source clean_code --evidence
```

La excepcion mantiene visible y abierto el hallazgo. Otro bloqueante, una revision semantica incompleta o una excepcion caducada mantiene el gate en fallo. Revisar tambien la vigencia de las excepciones de secretos que tenga ese run; no extender fechas ni editar decisiones.

## 5. Preparar evidencia de ejecucion manual

Solicitar solo los datos que falten: persona, fecha real con zona horaria, entorno, target, OS/runtime, version/configuracion, artefacto desplegado, esperado/observado por cada paso y evidencias anonimizadas.

La confirmacion global y las capturas no identifican por si solas el artefacto probado. Hace falta conservarlo, acreditar su origen y disponer de un registro de instalacion/despliegue en el target. Si no puede recuperarse esa relacion historica, repetir la prueba sobre un build identificado. No generar ahora registros tecnicos atribuyendolos a una ejecucion anterior.

Guardar la declaracion y los artefactos originales ya anonimizados en una carpeta como `.devkit/manual-input/smoke/`. Las rutas de artefactos son relativas a esa carpeta; no se admiten rutas absolutas, `..` ni symlinks. `report.json`, `plan.json` y `receipt.json` son nombres reservados para artefactos internos: nombrar la declaracion de entrada, por ejemplo, `input.json`.

Antes de construir y probar, conservar estas referencias del checkout/worktree realmente usado:

```sh
git rev-parse HEAD
devtools qa tree-hash "$RUN"
devtools plan approval-params --plan <plan-aprobado.json>
```

`source_commit` es el commit completo de ese checkout; `source_hash` es la salida de `qa tree-hash` (diff frente a HEAD, incluidos cambios nuevos no ignorados). El ultimo comando devuelve el hash canonico del plan bajo la clave `plan_approval`: usar su valor como `plan_hash`. El codigo debe seguir coincidiendo al importar y al aceptar el checkpoint. Si se usa worktree, ejecutar git dentro de el; `qa tree-hash` lo selecciona automaticamente.

Para cada archivo real, obtener SHA-256 y tamano sin exponer su contenido. Ejemplo en macOS:

```sh
shasum -a 256 <archivo>
stat -f %z <archivo>
```

En Linux, los equivalentes habituales son `sha256sum <archivo>` y `stat -c %s <archivo>`.

### Formato de input.json

Todos los marcadores entre `<...>` deben sustituirse por datos reales; no son valores aceptables para cerrar gates. Este ejemplo corresponde a smoke; la seccion QA indica los cambios para atestiguar un caso QA.

```json
{
  "schema_version": 1,
  "kind": "smoke",
  "run_id": "<run-id>",
  "state": "DEV.GATES",
  "actor": "<persona que atestigua>",
  "executed_at": "<fecha ISO con zona horaria de la ejecucion real>",
  "anonymized": true,
  "plan_hash": "sha256:<hash canonico del plan aprobado>",
  "environment": {
    "environment_id": "<entorno>",
    "device": "<dispositivo, simulador, host, pod o instancia>",
    "os": "<OS/runtime real del target>",
    "target_version": "<version/build probado>"
  },
  "build": {
    "build_id": "<identificador inequivoco del build>",
    "app_id": "<identificador de aplicacion o servicio>",
    "version": "<version y numero de build>",
    "configuration": "<configuracion/target>",
    "source_commit": "<commit completo>",
    "source_hash": "sha256:<qa tree-hash capturado al construir>",
    "binary": {"path": "files/tested-artifact", "sha256": "<64 hex>", "size_bytes": 123},
    "provenance": {"path": "files/provenance.json", "sha256": "<64 hex>", "size_bytes": 123},
    "installation": {"path": "files/installation.json", "sha256": "<64 hex>", "size_bytes": 123},
    "build_record": {"path": "files/build.log", "sha256": "<64 hex>", "size_bytes": 123},
    "installation_record": {"path": "files/deploy.log", "sha256": "<64 hex>", "size_bytes": 123}
  },
  "cases": [
    {
      "id": "<ID real en plan.smoke>",
      "expected": "<resultado esperado>",
      "actual": "<resultado observado>",
      "result": "passed",
      "artifacts": [{"path": "files/safe-capture.png", "sha256": "<64 hex>", "size_bytes": 123}]
    }
  ]
}
```

`cases` debe contener exactamente los IDs de `smoke` del plan aprobado, sin omisiones ni duplicados. Registrar `failed` si fallo. Cada caso requiere captura PNG/JPG o video MP4, ademas de esperado y observado. `anonymized: true` significa revision humana de todos los archivos: el runtime no detecta automaticamente datos sensibles dentro de medios o logs. No conservar PAN, CVV, credenciales, datos personales ni originales sensibles como evidencia compartida.

Si el plan exige mas evidencias, adjuntarlas tambien. Cada descriptor puede llevar `kind: screenshot|video|logcat|layout|trace`; captura y video se infieren de PNG/JPG/MP4 si falta kind. Para trazas, logs y layout especificar kind, path, sha256 y size_bytes. Una captura no sustituye una traza exigida; los tipos desconocidos se rechazan. En QA se conservan los requisitos `evidence` de la ficha dentro de la matriz. Las matrices ya creadas que no los contengan deben regenerarse por el flujo normal a partir de las fichas aprobadas antes de atestiguar; no editarlas para omitir requisitos.

### Procedencia e instalacion/despliegue

`provenance.json` es un indice verificable de los registros reales del build, no un sustituto de estos. Debe contener estos campos, identicos a `build`:

- `build_id`, `app_id`, `version`, `configuration`, `source_commit`, `source_hash`.
- `binary_sha256`: huella del archivo indicado en `binary`.
- `record_sha256`: huella del archivo indicado en `build_record`.

`installation.json` debe contener:

- `build_id`, `app_id`, `version`, `binary_sha256`: los mismos del build probado.
- `environment_id`, `device`, `os`, `target_version`: los mismos de `environment`.
- `record_sha256`: huella de `installation_record`.
- `installed_at`: fecha real ISO con zona horaria, anterior o igual a `executed_at`.

Los registros deben respaldar la relacion de origen/build/target, no limitarse a una captura de pantalla:

- Android: relacionar el APK/artefacto de distribucion con el paquete y version instalados en el dispositivo/emulador. No asumir que una nueva compilacion o firma corresponde a pruebas de un artefacto anterior.
- iOS: usar el ejecutable del `.app` y conservar registros de Xcode/CI y despliegue. Si interviene firma, empaquetado o descarga de otro binario, conservar la correspondencia de UUID/version y su procedencia. El hash de un ZIP/IPA no identifica por si solo el ejecutable instalado.
- Kotlin/Ktor/Java: relacionar el JAR/distribucion o imagen con la revision de codigo, configuracion y despliegue de la instancia probada.
- Python: relacionar el wheel/distribucion o imagen con el codigo, dependencias y despliegue probados. Una etiqueta de imagen o nombre de entorno virtual no acredita por si solo su contenido.

El runtime comprueba igualdad e integridad de las referencias. La veracidad del registro original y la ejecucion real siguen dentro del modelo de confianza de la atestacion humana, no de una atestacion remota del dispositivo o servidor.

### Solicitar, aprobar y registrar un smoke manual

Usar esta ruta cuando corresponda registrar el gate `device_smoke`, no como sustituto de otros gates del proyecto:

```sh
devtools gate smoke "$RUN" --manual-report .devkit/manual-input/smoke/input.json --plan <plan-aprobado.json> --request-approval
```

Mostrar el informe y la solicitud devueltos a la persona, incluyendo build, casos, resultados y evidencias. Solo despues de su confirmacion concreta:

```sh
devtools run grant "$RUN" <approval-id> --user-message "<confirmacion literal de esta ejecucion y resultados>"
devtools gate smoke "$RUN" --manual-report .devkit/manual-input/smoke/input.json --plan <plan-aprobado.json> --approval-id <approval-id> --evidence
```

Para terminal, la persona usa `run approve` en lugar de `run grant`. No simular entrada terminal. El informe queda archivado con sus artefactos y la aprobacion se consume. Un reintento identico no duplica el registro; cambiar cualquier contenido exige nueva aprobacion.

El ultimo comando emite evidencia `device_smoke` manual para el StepResult. Incluirla en el checkpoint, junto a todos los demas gates reales. El smoke registrado pasa a ser obligatorio para ese run; no basta omitirlo del resultado. Una prueba fallida se registra pero emite gate failed. Datos incompletos, hashes alterados o build discordante se rechazan. `--accept-degraded` sigue significando verificacion no realizada por falta de herramienta: no sirve para registrar este smoke.

## 6. Checkpoint normal de DEV

Reejecutar todos los gates que correspondan al codigo y contexto actuales, incluido el escaneo de secretos. Incorporar las evidencias emitidas por los comandos al StepResult real, sin editar artefactos nativos ni declararlos passed a mano:

```sh
devtools run checkpoint "$RUN" --result <resultado-DEV.GATES.json>
```

El checkpoint vuelve a comprobar codigo, aprobacion, plan archivado y archivos del smoke manual registrado. No borrar las copias archivadas ni modificar el codigo entre la prueba y ese checkpoint. El bloqueo puede persistir por otros gates; revisar `run next` y el error concreto. Al llegar a DEV.READY se conserva la pausa y aprobacion humana antes de QA/INT.

## 7. QA manual por chat, cuando se autorice su area

No iniciar ni cerrar automaticamente la campana QA porque paso un smoke. Preparar las fichas y la matriz con el flujo QA normal. Para una campana solo manual, `qa run-configured` genera pendientes aunque no haya comandos; su salida no-cero no significa que deban fabricarse resultados. Si `.devkit/project.yaml` contiene comandos o servicios de otra campaña, usar `--manual-only`: exige que todas las fichas sean manuales e ignora esa configuración global sin modificarla.

Fijar build, entorno, OS/runtime y target reales al inicializar una campana totalmente manual:

```sh
devtools qa run-configured "$RUN" --build-sha "$(devtools qa tree-hash "$RUN")" --environment-id <entorno> --target-version <version-build> --os "<OS/runtime real>" --device <target-id> --manual-only
```

`--device` aqui solo identifica el target de una campana completamente manual: dispositivo/emulador Android, dispositivo/simulador iOS, o host/pod/instancia de backend. No conecta con el ni ejecuta pruebas; todos los casos quedan pendientes. No editar el informe crudo para atribuir ejecuciones a un runner. Un fallo o datos insuficientes siguen bloqueando.

Por cada caso, usar el mismo contrato de declaracion con estos cambios:

- `kind: qa`, `state: QA.EXECUTE` y `cases` con exactamente el caso atestiguado.
- `plan_hash` es el hash canonico de `qa/traceability-matrix.json`, no del plan de INIT. Obtenerlo con `devtools plan approval-params --plan .devkit/runs/"$RUN"/qa/traceability-matrix.json` y usar el valor devuelto bajo `plan_approval`.
- `build.source_hash` debe coincidir con `build_sha` de la matriz. Entorno, target, dispositivo/instancia y OS/runtime deben coincidir con el informe crudo y `environment.json`.

```sh
devtools qa attest "$RUN" --case <case-id> --manual-report <input-del-caso.json> --request-approval
devtools run grant "$RUN" <approval-id> --user-message "<confirmacion concreta de ese caso>"
devtools qa attest "$RUN" --case <case-id> --manual-report <input-del-caso.json> --approval-id <approval-id>
devtools qa execute "$RUN" --report .devkit/runs/"$RUN"/qa/raw-report.json --evidence
```

Una confirmacion global no completa datos que falten en los casos particulares. Un caso sin prueba o evidencia sigue pending_human; el caso fallido permanece failed. Reutilizar pruebas anteriores solo si existe correspondencia completa de build, casos y evidencias; conservar la fecha de ejecucion original. El comando interactivo tradicional `qa attest --actor ... --expected ... --actual ... --result ... --artifact ...` sigue disponible y requiere confirmacion en terminal; no permite fingir entrada desde el agente ni aporta por si mismo la nueva procedencia de build.

## 8. Historia modificada y plan revisado

1. Conservar con nombres diferentes las instantaneas y planes originales y revisados. No sobrescribir la instantanea inicial del run.
2. Ejecutar `workitem resolve --manual-file <US.md> --previous <wi-r1.json> --output <wi-r2.json> --evidence` (o resolver desde el proveedor configurado). Stale produce salida no-cero y genera la nueva instantanea: es el comportamiento esperado.
3. Revisar diferencias, AC, riesgos, pruebas y unidades. Crear plan-r2.json; ejecutar `plan validate --plan <plan-r2.json> --work-item <wi-r2.json>` y `plan render` con salida nueva.
4. No hay una operacion atomica general de replanificacion implementada para regresar desde DEV a INIT. Para un cambio de alcance que requiera nueva baseline, usar el camino conservador: `run pause <run-anterior> --reason "Historia revisada; se enlaza run sucesor"`, `run start --us <US-id>` e INIT normal, conservando referencias al run anterior en el nuevo contexto/plan. No adoptar como verificados los pasos anteriores sin evidencia.
5. Solicitar `plan request-approval <nuevo-run> --plan <plan-r2.json> --work-item <wi-r2.json>` y registrar el si humano por el canal configurado. No reutilizar la aprobacion del plan anterior para nuevo alcance.
6. Usar en el nuevo run la instantanea aprobada revisada al verificar plan_current; conservar la comparacion r1/r2 como evidencia de la decision. No usar r2 como baseline del run antiguo para esconder el cambio.

La deteccion de cambios no es un defecto. Continuar el mismo run solo procede si todas las operaciones requeridas estan soportadas y el contexto autorizado sigue siendo valido; esta entrega no incorpora un comando para reescribirlo.

## 9. Resultado esperado

Cualquier proyecto consumidor puede aplicar una excepcion de chat legitima y registrar QA manual por caso mediante el contrato soportado. Cuando corresponda `device_smoke`, puede registrar su ejecucion manual por la ruta explicita. Los gates siguen rechazando datos incompletos, artefactos desplegados discordantes, archivos alterados y pruebas fallidas. El desbloqueo depende de las evidencias reales de cada run y no es automatico por actualizar DevKit.