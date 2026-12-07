# Plan DevKit: aprobaciones por chat y evidencia manual verificable

> Estado: aprobado por la persona e implementado en copia local; pendiente de distribucion al consumidor.
> Fecha: 2026-11-09.
> Origen: solicitud iOS `DEVKIT-solicitudes-desbloqueo-US-002.md`, DEVKIT-01 a DEVKIT-05.
> Baseline inspeccionada: HEAD `365135c` con cambios locales, incluidos modulos de runtime afectados.
> Alcance: runtime agentico, CLI, pruebas, skills operativas y documentacion. Sin cambios en la app iOS.

Procedimiento de aplicacion y limites operativos: [guia comun de recuperacion de runs](devkit-guide-manual-run-recovery.md). La aprobacion del plan no autoriza excepciones concretas ni atestigua pruebas del consumidor.

## Entrega local

- U1: excepciones por chat y terminal, decision estructurada y reevaluacion de findings sin ocultar otros bloqueantes.
- U2: qa_policy_set clasificado como policy sin migrar eventos historicos.
- U3: gate smoke con --manual-report, solicitud/aplicacion de aprobacion exacta, archivo de evidencia y revalidacion en checkpoint. El smoke registrado es obligatorio en ese run.
- U4: qa attest por caso con el mismo contrato, preservando terminal; run-configured --device prepara targets de campanas totalmente manuales sin ejecutar pruebas. La matriz conserva las evidencias exigidas por las fichas.
- U5: procedimiento conservador de revisiones inmutables y run sucesor probado, sin agregar una operacion general de replanificacion.
- Compatibilidad y casos negativos cubiertos con repositorios/runs temporales y artefactos sinteticos de tests. No se ha operado sobre el proyecto consumidor; sus pruebas manuales y aprobaciones requieren verificacion propia.

## 1. Dictamen y limites

Las cinco peticiones son factibles. DEVKIT-01 y DEVKIT-04 tienen causas locales identificadas; DEVKIT-02 necesita una capacidad nueva; DEVKIT-03 amplia un flujo manual existente; DEVKIT-05 requiere documentar y probar el procedimiento, no asumir un defecto.

La entrega permite representar decisiones y ejecuciones reales, no rebajar gates. No garantiza desbloquear el run observado: eso depende de la vigencia de sus aprobaciones, del contexto actual y de que existan evidencias suficientes del build y de cada prueba.

No se ha inspeccionado ni modificado el run consumidor. Las conclusiones sobre el CLI se basan en lectura del codigo actual; los defectos se reproduciran en runs temporales antes de corregirlos. El HEAD no identifica por si solo esta baseline: al implementar se registraran tambien los cambios locales relevantes y las versiones efectivas del CLI.

## 2. Evidencia local y comprobacion discriminante

| Peticion | Evidencia en el codigo actual | Hipotesis y comprobacion inicial |
|---|---|---|
| DEVKIT-01, P0 | `commands/run_cmd.py:grant_cmd` guarda channel, interactive y quote sin user. `commands/dev_cmd.py:decision_apply_exception` exige user. `commands/secrets_cmd.py:apply_exception_cmd` ya distingue terminal y chat. | Una aprobacion legitima de chat falla por incompatibilidad de representacion. Reproducir request -> grant -> apply-exception en fixture; repetir con terminal y comparar. |
| DEVKIT-02, P0 | `runtime/devsmoke.py:run_device_smoke` devuelve blocked si hay UI sin pasos; `commands/dev_cmd.py:gate_smoke` solo consume ejecucion por comandos. | No existe entrada de smoke manual en esta ruta. Probar un cambio UI sin pasos y luego el nuevo contrato manual con build y artefactos validos. |
| DEVKIT-03, P1 | `commands/qa_cmd.py:attest_cmd` exige click.confirm. `runtime/qa.py` ya valida atestaciones, hashes, rutas y casos pendientes. | Puede reutilizarse la validacion de evidencia, agregando aprobacion por canal y contexto. Probar chat sin stdin y terminal con confirmacion real en CliRunner. |
| DEVKIT-04, P1 | `runtime/service.py:set_qa_policy` emite qa_policy_set; falta en `runtime/observability.py:CATEGORY`. | Clasificarlo como policy permite validar el historial sin modificarlo. Emitir con el servicio, validar y normalizar; conservar rechazos de eventos desconocidos. |
| DEVKIT-05, P2 | `commands/init_cmd.py:workitem_resolve` compara con previous; plan validate/request-approval existen. `commands/dev_cmd.py:gate_plan_current` compara snapshots y hash aprobado. | La deteccion stale es correcta. Probar la secuencia completa con revisiones diferentes sin sobrescribir la anterior ni saltar estados. |

No se incluye una auditoria general ni se modifican los cambios locales de aplicabilidad de unit tests. Estos son una dependencia de compatibilidad que debe preservarse.

## 3. Contratos y decisiones propuestas

### 3.1. Aprobacion humana por canal

- Reutilizar el registro de aprobaciones del runtime y su enlace a run, estado, accion, hash de parametros, decision y caducidad.
- Extraer solo la validacion comun necesaria para los consumidores tocados; no introducir un subsistema de identidad nuevo ni refactorizar todas las aprobaciones.
- Terminal: exigir interactive=true e identificador user no vacio, conservando el flujo actual.
- Chat: exigir channel=chat, interactive=false, cita no vacia y decision concedida con fecha. Las nuevas concesiones deben respetar agent.approval_channel; no degradar la comprobacion existente del comando grant.
- No inventar user ni guardar la cita como si fuera un nombre autenticado. Conservar decided_by estructurado y approval_id; mantener compatibilidad de lectura con approved_by existente mediante una representacion explicita del canal, no una identidad ficticia.
- La cita documenta una autorizacion que el agente declara haber recibido: el CLI local no puede autenticar por si solo el origen del chat ni interpretar de forma fiable una frase afirmativa. La skill debe preguntar por el contexto exacto y no ejecutar grant ante silencio, ambiguedad o rechazo. Una identidad autenticada por el proveedor de chat queda fuera de esta entrega.
- Rechazar solicitudes pendientes, denegadas, caducadas, de otro run/estado/accion/finding o con hash distinto; tambien registros incompletos o canales inconsistentes.
- Para nueva evidencia manual, usar acciones especificas, propuestas como manual_smoke_attestation y manual_qa_attestation. El hash cubre el contenido canonico completo de la declaracion, no solo el nombre del caso.
- Al registrar una atestacion, consumir su aprobacion de manera consistente con el almacenamiento del runtime. El reintento identico no duplica resultados; una declaracion modificada requiere otra aprobacion. No cambiar retroactivamente la semantica de consumo de excepciones existentes.

### 3.2. Contrato comun de ejecucion manual

Definir un contrato versionado y validadores reutilizables para smoke y QA, manteniendo separados sus resultados y gates. Campos minimos:

| Grupo | Datos obligatorios |
|---|---|
| Contexto | schema_version, run_id, estado, tipo de prueba, revision/hash del plan y casos o pasos concretos. |
| Persona y tiempos | actor que atestigua, fecha real de ejecucion con zona horaria, fecha de registro, canal, cita/decision y approval_id. Distinguir ejecutor y aprobador cuando sean distintos. |
| Entorno | environment_id, dispositivo o simulador identificable, plataforma y version de sistema, configuracion/target de la app. |
| Build | Identificador de build, version de app, bundle/application ID, referencia al manifiesto de build y huella verificable del binario/paquete probado. |
| Codigo de origen | Commit y huella del contenido usado para construir, incluidos cambios sin commit cuando existan; relacion documentada entre fuentes, build e instalacion. |
| Ejecucion | Por caso/paso: identificador, esperado, observado, resultado passed/failed, tiempos y artefactos requeridos por el plan. |
| Artefactos | Rutas seguras, tipo, tamano y SHA-256; evidencia de procedencia del build y de su instalacion/ejecucion en el target declarado. |

La persona y las evidencias del run afectado pueden aportar parte de estos datos. No completar automaticamente campos desconocidos ni reemplazar la fecha de ejecucion por la de importacion.

### 3.3. Vinculacion al build realmente probado

- Conservar build_sha existente como referencia al codigo/arbol, sin redefinirlo como hash del binario. Anadir la identidad del build probado como dato distinto.
- Aceptar procedencia de CI o de build local conservada: manifiesto que relacione fuente y artefacto, huella del paquete/binario o UUID del ejecutable cuando corresponda, version y configuracion, junto con evidencia de despliegue/instalacion que identifique ese mismo build en el dispositivo/simulador.
- Para iOS, concretar y probar la correspondencia entre .app/.ipa o ejecutable, bundle ID, version/build y UUID cuando proceda. No asumir que un archivo comprimido identifica por si solo el ejecutable instalado.
- Comprobar coincidencia de build entre manifiesto, evidencia de instalacion, declaracion y plan/entorno fijados. Ni los metadatos declarados sin respaldo ni una captura aislada bastan.
- Los hashes garantizan integridad posterior al registro, no prueban por si solos que una persona ejecuto el binario. La procedencia se sustenta en los registros de build/despliegue y en la atestacion explicita; no presentar esto como atestacion criptografica del dispositivo.
- Si falta la procedencia historica, pedir solo la evidencia ausente. Si no puede recuperarse, ejecutar de nuevo los casos afectados sobre un build identificado. No reconstruir un binario distinto y atribuirle pruebas anteriores.
- Un cambio de codigo/build, plan, entorno, resultado o artefactos invalida la reutilizacion de la aprobacion correspondiente. Revalidar tambien al consumir la evidencia en el checkpoint, para detectar alteraciones posteriores al registro.

### 3.4. Seguridad y conservacion

- Copiar los artefactos aceptados al espacio del run con huellas verificadas, rutas contenidas y sin seguir enlaces que permitan salir de esa raiz. Evitar escrituras parciales o sobrescrituras silenciosas; conservar revisiones y auditoria.
- Validar tipos de datos, fechas, resultados, lista exacta de casos y requisitos del plan antes de modificar informes o consumir aprobaciones.
- Admitir solo artefactos previamente anonimizados; no incluir PAN, CVV, credenciales ni originales sensibles. Redactar texto y citas antes de persistirlos; no afirmar que el runtime puede detectar todos los datos sensibles dentro de imagenes o videos.
- Guardar las huellas de las copias anonimizadas realmente usadas, no solicitar originales sensibles para validar su hash. La identidad del build debe demostrarse con registros tecnicos separados de las capturas.
- No aceptar un JSON redactado libremente como gate superado. El CLI valida el contrato, registra la decision y produce evidencia que el checkpoint comprueba junto con sus artefactos y contexto.

## 4. Unidades de implementacion

### U1. Corregir excepciones de calidad por chat (DEVKIT-01)

1. Reproducir el fallo con una aprobacion obtenida mediante los comandos soportados.
2. Aplicar el contrato de canal a decision apply-exception; preservar comprobaciones de finding abierto, estado, accion, hash y expiracion.
3. Conservar en la excepcion canal, decision humana y cita, sin perder compatibilidad con excepciones terminal existentes. Revisar DecisionStore y el evaluador de findings para que lean ambas representaciones.
4. Ajustar los mensajes request-exception para orientar segun el canal configurado.
5. Reevaluar findings check: la excepcion no resuelve el finding ni oculta otros bloqueantes.

### U2. Corregir catalogo de eventos (DEVKIT-04)

1. Agregar qa_policy_set -> policy al catalogo, sin reescribir eventos existentes.
2. Probar emision desde set_qa_policy, validacion CLI y categoria normalizada.
3. Conservar errores por tipo desconocido, campos ausentes y fechas invalidas/no monotonas.

U2 es independiente y pequena; puede entregarse junto a U1 aunque su prioridad funcional sea P1.

### U3. Registrar smoke manual real (DEVKIT-02)

1. Implementar el contrato comun, la validacion de procedencia del build y la importacion segura de artefactos.
2. Anadir una ruta explicita de solicitud/registro manual en gate smoke, por ejemplo --manual-report y --approval-id. Son nombres propuestos, no comandos ya disponibles. La solicitud debe mostrar el resumen y hash exactos antes de pedir confirmacion.
3. Mantener sin cambios la ruta automatica por mobile.device_smoke.steps. La ruta manual no exige comandos ficticios ni una campana QA ya iniciada.
4. Guardar execution_mode=manual frente a automatic; representar la degradacion de forma separada y visible. Conservar la compatibilidad actual de --accept-degraded, sin convertirlo en una ejecucion manual ni afirmar que se realizo una prueba.
5. Solo generar resultado manual passed si todos los pasos exigidos se ejecutaron con exito, la aprobacion es valida y el build y artefactos coinciden. Datos incompletos bloquean; una ejecucion fallida permanece failed y auditable.
6. Integrar la validacion en el checkpoint de DEV.GATES, no solo en el comando de importacion. No cambiar los demas gates ni autorizar automaticamente el salto de area.

### U4. Atestar QA desde chat (DEVKIT-03)

1. Extender qa attest con solicitud y referencia a aprobacion especifica, conservando click.confirm para terminal. El agente no debe simular stdin ni usar una opcion de autoaceptacion.
2. Reutilizar el contrato y validador de U3 y las comprobaciones actuales de qa.validate_report, evitando duplicacion de semantica de hashes/build.
3. Empezar por una aprobacion por caso. Si se admite un conjunto, cada caso debe llevar su propio esperado, observado, resultado y evidencia en el contenido aprobado; ninguna confirmacion global completa resultados faltantes.
4. Mantener pending_human en los casos incompletos o sin decision valida. Registrar failed cuando la persona confirma una ejecucion fallida, sin transformarla en exito ni finalizar QA.
5. Comprobar build y entorno frente a matriz, environment.json e informe crudo antes de registrar, y volver a verificar integridad en qa execute/checkpoint.
6. Permitir referenciar pruebas previas solo con correspondencia exacta y evidencia suficiente. Registrar ejecucion original e importacion por separado; no atribuirlas a un runner automatico.
7. El smoke de DEV no inicia ni supera la campana QA. Los cuatro casos manuales deben seguir el flujo QA y sus autorizaciones, incluso si reutilizan artefactos validos.

### U5. Procedimiento de historia y plan revisados (DEVKIT-05)

Documentar y probar esta secuencia, con ejemplos de los comandos ya existentes:

1. Conservar la instantanea y el plan aprobados con sus hashes e historial; pausar la operacion si el cambio afecta al alcance autorizado.
2. Ejecutar workitem resolve --previous con --output hacia una nueva revision. Un resultado stale es evidencia del cambio, no una orden de sobrescribir la version anterior ni un error que haya que ocultar.
3. Revisar diferencias, AC, unidades, riesgos y pruebas; crear una nueva revision del plan y ejecutar plan validate y plan render contra la nueva historia.
4. Solicitar y registrar aprobacion humana mediante plan request-approval y el canal configurado cuando corresponda; una aprobacion del plan anterior no autoriza cambios de alcance nuevos, aunque el JSON del plan no hubiera cambiado.
5. Verificar plan_current y la correspondencia de unidades con la nueva revision aprobada, conservando la comparacion vieja/nueva como evidencia de la decision. No comparar indefinidamente contra la instantanea vieja ni reemplazarla para ocultar stale.
6. Probar si el mismo run puede continuar desde su estado actual con las operaciones soportadas. No se ha demostrado una operacion atomica de replanificacion que actualice todos esos enlaces ni un salto de vuelta a INIT desde DEV; no documentarlos como existentes.
7. Si la actualizacion en el mismo run no puede hacerse de forma segura, mantener el run anterior pausado y trazable y arrancar un run sucesor mediante INIT normal, con referencias a ambos historiales y nueva aprobacion. No adoptar pasos como verificados sin evidencia ni borrar el run original.

Esta unidad es documental con prueba de procedimiento. Si la continuidad en el mismo run requiere una nueva operacion de runtime, presentar esa ampliacion para aprobacion separada; no implementarla silenciosamente dentro de DEVKIT-05.

## 5. Componentes afectados y orden

| Unidad | Componentes previstos | Dependencia |
|---|---|---|
| U1 | commands/dev_cmd.py; validador de aprobaciones y almacenamiento/evaluacion de excepciones; tests/test_ola3_development.py. | Ninguna. |
| U2 | runtime/observability.py; tests/test_ola6_observability.py. | Ninguna. |
| U3 | runtime/devsmoke.py, commands/dev_cmd.py; validacion compartida de evidencia/build; runtime/service.py y gates.py donde se compruebe el checkpoint; pruebas de desarrollo y contratos. | Contratos de seccion 3 y validacion de canal de U1. |
| U4 | commands/qa_cmd.py, runtime/qa.py, informes manuales y validacion de checkpoint; tests/test_ola5_qa.py. | Contrato comun de U3. |
| U5 | Guia diaria/troubleshooting, planes 04/05/07/08 y seguimiento maestro solo donde cambie el contrato; prueba de inicializacion/plan vigente. | Prueba del procedimiento actual; no depende del nuevo smoke. |
| Operacion de agentes | skills/global/devkit-run-development y devkit-run-qa; devkit-run-initialization solo donde cambie el procedimiento. Revisar su mecanismo de sincronizacion hacia .github sin duplicacion manual innecesaria. | Comandos y contratos implementados. |

Orden recomendado: U1 y U2 -> contrato comun y U3 -> U4 -> cierre documental y piloto. U5 puede verificarse en paralelo conceptual, sin necesidad de delegacion ni cambios concurrentes.

No crear nuevas configuraciones o esquemas de estado si los existentes permiten resolver el contrato de forma compatible. Si son necesarios, versionarlos y probar lectura de runs antiguos; la ausencia de campos nuevos no debe otorgar aprobacion implicita.

## 6. Matriz de aceptacion y pruebas

| ID | Pruebas obligatorias | Resultado exigido |
|---|---|---|
| DEVKIT-01 | Chat y terminal validos; falta de cita/identidad/fecha, canal inconsistente, pendiente/denegada/caducada, otra accion/estado/run/finding/hash; finding cerrado o inexistente. | Solo la aprobacion exacta es aplicable. Persistir procedencia. |
| DEVKIT-01 | findings check con excepcion valida, con excepcion caducada y con un segundo bloqueante. | Solo el primer caso puede pasar si no queda ningun otro requisito pendiente. Finding aceptado sigue visible y abierto. |
| DEVKIT-02 | Manual valido sin steps automaticos; falta de actor/tiempo/entorno/OS/build/pasos/esperado/observado/aprobacion/evidencia; pasos no ejecutados; resultado failed. | passed solo para la ejecucion completa valida; el resto bloquea o falla segun corresponda. |
| DEVKIT-02 | Codigo/hash de arbol correcto pero sin procedencia del binario; build instalado distinto; artefactos ausentes, manipulados o cambiados tras aprobacion y antes de checkpoint. | No aceptar evidencia ni desbloquear por el hash del arbol o la mera existencia de una captura. |
| DEVKIT-02 | Ruta automatica, not_applicable y degradada existentes; informes manuales/automaticos/degradados. | Compatibilidad y modos claramente diferenciados, sin ejecucion ficticia. |
| DEVKIT-03 | Mismo caso en canal terminal y chat; chat sin entrada terminal; aprobacion ausente/incorrecta/caducada; cambio de build/entorno/caso/resultado/cita o artefactos. | Conservar el flujo terminal y rechazar reutilizacion fuera del contexto exacto. |
| DEVKIT-03 | Cuatro casos con datos parciales; confirmacion global sin resultados individuales; prueba fallida; reutilizacion valida de una prueba previa. | Solo registrar casos completos; los demas siguen pending_human. Failed no pasa QA; conservar tiempos y autor humanos originales. |
| DEVKIT-04 | set_qa_policy -> eventos del servicio -> run events --validate -> normalize; historial previo con qa_policy_set. | Validacion correcta y category=policy sin reescribir el historial. |
| DEVKIT-04 | Tipo desconocido, campos ausentes y fechas invalidas/no monotonas. | Mantener errores existentes. |
| DEVKIT-05 | Historia modificada, nueva salida, validacion y aprobacion revisadas; retencion de instantaneas; procedimiento de continuidad o run sucesor. | No ocultar stale, no editar estado, no reutilizar autorizacion para alcance diferente. Documentar limites reales. |
| Transversal | Reintento identico, fallo durante registro, rutas externas/symlinks, campos mal tipados, aprobacion reutilizada con distinto contenido, evidencias alteradas tras importacion. | Sin duplicacion ni escrituras parciales aceptadas; comprobacion final de integridad y contexto. |
| Transversal | Runs antiguos, excepciones existentes, politica local de unit tests, gates adicionales fallidos y permisos entre areas. | Sin migracion manual ni desbloqueos colaterales. DEV no autoriza QA/INT automaticamente. |

Estrategia de verificacion:

1. Anadir una prueba que reproduzca cada defecto antes de su correccion y ejecutar primero la prueba de la unidad tocada.
2. Reutilizar tests/test_ola3_development.py, test_ola5_qa.py, test_ola6_observability.py y test_ola2_initialization.py; ampliar tests de checkpoints donde se valide el contrato compartido.
3. Ejecutar la suite de cli-tools con `python3 -m pytest tests -q` desde cli-tools y los validadores de skills modificadas segun convenciones del repositorio.
4. Hacer un ensayo CLI extremo a extremo con repositorio/run temporales y artefactos sinteticos, incluido un smoke manual que permite checkpoint solo cuando el resto de gates y autorizaciones son validos.
5. Preparar una instalacion identificable del CLI corregido antes de comprobar el proyecto consumidor; registrar version y procedencia, no solo el HEAD de una copia local modificada.

## 7. Aplicacion posterior al run iOS

Solo despues de implementar, validar y obtener autorizacion operativa:

1. Consultar el run real, aprobaciones y evidencias mediante interfaces soportadas; no editar state.json, decisiones o eventos a mano.
2. Comprobar si ap-0011 sigue vigente y ligada a F-ae7483f641 y al mismo contexto. La solicitud informa de expiracion el 2026-11-12T09:59:09Z; debe comprobarse de nuevo en el momento de uso. Si cambio el contexto o caduco, pedir nueva aprobacion.
3. Revisar las cuatro excepciones de secretos citadas con expiracion el 2026-11-09T14:00:32Z. No renovarlas ni extenderlas automaticamente; usar su procedimiento y autorizacion correspondientes si siguen siendo necesarias.
4. Inventariar los datos existentes del smoke: quien, cuando, entorno, dispositivo/OS, build y su procedencia, pasos/resultados y artefactos anonimizados. Solicitar solo lo que falta; repetir la prueba si no se puede acreditar el build probado.
5. Registrar el smoke manual valido, aplicar la excepcion autorizada y reevaluar los gates. Continuar por checkpoint normal solo si todo pasa; conservar la pausa/autorizacion entre areas.
6. Iniciar QA formal solo cuando corresponda y con autorizacion. Registrar/reutilizar cada una de las cuatro pruebas solo si su atestacion y evidencia son suficientes; no inferir error o limpieza al pausar a partir de capturas generales.
7. Resolver la revision de historia/plan mediante el procedimiento probado de U5 antes de afirmar que el plan sigue vigente.

La disponibilidad de datos reales es una dependencia del desbloqueo, no una razon para relajar el contrato.

## 8. Riesgos y alcance excluido

| Riesgo | Tratamiento |
|---|---|
| Considerar una cita equivalente a identidad autenticada. | Declarar el limite del modelo local y conservar canal/cita sin inventar usuario. |
| Confundir huella de codigo con binario probado. | Procedencia de build e instalacion verificable y distinta de build_sha. |
| Registrar evidencia valida y consumirla despues de su alteracion. | Hashes y contexto revalidados en el punto de consumo/checkpoint. |
| Aprobar un lote y fabricar resultados particulares. | Datos y resultados por caso; aprobacion del contenido exacto; pendientes conservados. |
| Interferir con cambios locales de unit tests u otros contratos. | Baseline completa, cambios pequenos y regresion contra la copia actual. |
| Exponer datos bancarios en citas o medios. | Solo evidencia anonimizada, redaccion de texto y revision humana de medios; sin originales compartidos. |
| Extender DEVKIT-05 hasta una replanificacion general. | Primero demostrar el procedimiento; ampliacion de runtime separada si fuera necesaria. |

Fuera de alcance: modificar la app, usar el run real como fixture, omitir gates, autenticar al usuario del proveedor de chat, implementar atestacion remota del dispositivo, generar pruebas no ejecutadas, cambiar politica de unit tests o qa_waiver, hacer push/merge o continuar automaticamente entre areas.

## 9. Aprobacion solicitada

Se propone aprobar U1 a U5 con los contratos y limites anteriores, en entregas pequenas y verificadas. La implementacion empezaria por U1/U2 y no tocaria el run iOS hasta superar el ensayo temporal.

Decisiones incluidas en la aprobacion:

1. Admitir chat como evidencia de autorizacion dentro del modelo de confianza actual, no como identidad autenticada.
2. Exigir procedencia de build e instalacion para ejecuciones manuales, aunque implique repetir pruebas cuya procedencia no pueda recuperarse.
3. Conservar por defecto aprobacion QA por caso, sin atestacion global que complete resultados.
4. Mantener DEVKIT-05 documental; cualquier nueva operacion de replanificacion del runtime requerira ampliar el plan expresamente.

Autorizar este plan no equivale a aprobar excepciones concretas, atestiguar pruebas de la app ni autorizar el salto a QA o integracion.