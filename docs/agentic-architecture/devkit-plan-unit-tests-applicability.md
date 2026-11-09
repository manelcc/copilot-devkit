# Plan DevKit: aplicabilidad de unit tests por proyecto

> Estado: aprobado e implementado (cambios locales sin commit); ver 03 §2.1, 05 y 07  
> Incidencia de origen: `INCIDENCIA-DEVKIT-US-002-QA-MANUAL.md`  
> Alcance: configuración del proyecto y runtime agéntico; no cambia el código de las aplicaciones consumidoras.

## 1. Problema

El runtime exige `unit_tests` en `DEV.GATES` y también en ciertos caminos de adopción. En QA, el preflight exige además la evidencia `passed` y el informe nativo conservado. El wizard pregunta si el proyecto tiene tests unitarios, pero hoy esa respuesta no se persiste en la configuración operativa del runtime.

Como resultado, un proyecto sin suite ni comando no puede declarar que ese gate no aplica: queda bloqueado aunque sus demás gates estén satisfechos. Retirar el requisito solo de `DEV.GATES` no basta; se volvería a exigir en QA, adopción o después de rework.

## 2. Decisión propuesta

Añadir una política explícita y conservadora en `.devkit/project.yaml`:

```yaml
testing:
  unit_tests:
    policy: required # required | not_applicable
    reason: "El proyecto no dispone de suite de tests unitarios"
```

- Si falta `testing.unit_tests.policy`, se conserva el comportamiento actual: `required`.
- `not_applicable` requiere un motivo no vacío y debe formar parte de la configuración versionada del proyecto, no de un override libre del agente durante DEV.
- Al crear un run, el runtime congela la política efectiva, su versión y el hash de configuración en el estado/evento del run.
- Una suite obligatoria que falla, no se puede ejecutar o no genera informe válido sigue bloqueando. La configuración no convierte fallos en no aplicabilidad.
- La no aplicabilidad se representa como `not_applicable`, nunca como `passed`; no se crea ni se acepta JUnit ficticio.
- El run conserva visibilidad del gate omitido y el motivo en `run status`, evidencias y checkpoint.

La declaración resuelve la política recurrente de un proyecto. Para cambiar un run ya iniciado, se requiere una operación explícita y auditable ligada a la configuración del proyecto; no se reescriben checkpoints ni se desbloquean los demás gates.

## 3. Alcance funcional

1. Persistir y validar la política `required | not_applicable` en `.devkit/project.yaml`, con motivo obligatorio para `not_applicable`.
2. Hacer que la resolución de gates use una política efectiva por run y que se aplique de forma uniforme a inicio, adopción y rework.
3. Extender el contrato de evidencia/checkpoint para distinguir `not_applicable` de `passed` y `failed`, aceptándolo solo cuando coincide con la política congelada del run.
4. Permitir que `devtools gate run <run> unit_tests --evidence` registre el resultado no aplicable sin intentar ejecutar comandos, sin informe nativo y sin éxito simulado.
5. Adaptar el preflight de `qa plan`: exigir evidencia e informe nativo cuando la política sea `required`; admitir exclusivamente el registro `not_applicable` autorizado cuando no aplique.
6. Hacer que adopción y rework respeten el mismo resolver, sin reintroducir `unit_tests` desde constantes globales.
7. Definir recuperación de runs existentes: compatibilidad por defecto como `required`; permitir aplicar la configuración `not_applicable` mediante una operación explícita, aprobada y registrada, preservando estado, checkpoints, evidencias y cambios locales.
8. Actualizar wizard, skills de INIT/DEV/QA y documentación del runtime para que la respuesta del wizard configure el runtime y los agentes expliquen con precisión el estado del gate.

## 4. Fuera de alcance

- Omitir QA, smoke de dispositivo, análisis estático, build, secretos, clean code o arquitectura.
- Convertir QA manual en evidencia de unit tests.
- Aprobar automáticamente casos manuales, fichas de QA o informes sin artefactos.
- Desactivar tests por una instrucción del agente dentro de un run.
- Resolver en esta misma entrega la inconsistencia independiente de fichas manuales, `qa_waiver` y mensajes/destino del salto de QA.

La inconsistencia de QA manual de la incidencia debería tener una US relacionada, pero separada: necesita decisiones propias sobre atestación, política de fichas manuales y requisitos de evidencia.

## 5. Componentes afectados

| Área | Archivos/componentes a revisar | Cambio esperado |
|---|---|---|
| Configuración | `cli-tools/devtools/runtime/projectconfig.py`, validador de configuración y wizard | Parsear, validar y documentar la política; valor por defecto conservador. |
| Estado y máquina | `cli-tools/devtools/runtime/models.py`, `machine.py` | Guardar snapshot de política y resolver requisitos de gates por run, incluyendo adopción. |
| Ciclo de vida | `cli-tools/devtools/runtime/service.py` | Congelar política al iniciar; aplicarla en adopción, rework y recuperación de runs previos. |
| Gates y CLI | `cli-tools/devtools/runtime/gates.py`, `gaterun.py`, `cli-tools/devtools/commands/dev_cmd.py` | Validar `not_applicable` solo con política coincidente; mostrarlo como no aplicable. |
| QA | `cli-tools/devtools/runtime/qa.py`, `cli-tools/devtools/commands/qa_cmd.py` | No exigir JUnit solo cuando el snapshot autoriza la no aplicabilidad. |
| Contratos | esquemas JSON de estado/evidencia, serialización, eventos y salida de `run status` | Compatibilidad y trazabilidad del nuevo resultado. |
| Documentación operativa | wizard y skills globales de INIT, DEV y QA | Alinear preguntas, comandos y lenguaje; no indicar `passed` para una omisión. |
| Arquitectura | `docs/agentic-architecture/03-plan-policy-security-config.md`, `05-plan-development.md`, `07-plan-qa.md` y tabla de seguimiento del plan maestro | Registrar la decisión, alcance y estado una vez aprobados. |

## 6. Secuencia de implementación

### Fase A — Contrato de configuración y estado

- Acordar el nombre/campos de configuración y el límite de autoridad: configuración revisada/versionada, no decisión autónoma del agente.
- Añadir parseo y validaciones; probar configuración ausente, `required`, `not_applicable` con/sin motivo y valores inválidos.
- Persistir snapshot y hash de política en runs nuevos; definir comportamiento de runs antiguos sin el campo.

### Fase B — Resolución uniforme de gates

- Introducir un único resolver de aplicabilidad/requisitos consumido por `DEV.GATES`, adopción y rework.
- Añadir el estado de evidencia `not_applicable` y sus reglas de aceptación en checkpoint.
- Hacer que el comando de gate explique y registre la omisión autorizada; impedir que una evidencia declarada por el agente eluda la política.

### Fase C — QA y recuperación

- Adaptar `dev_unit_evidence_problems` para consultar la política congelada del run.
- Diseñar y probar la actualización controlada de runs bloqueados, preservando eventos y evidencia y sin recalcular el resto de gates.
- Verificar que cambiar la configuración del checkout después de iniciar el run no modifica su política congelada.

### Fase D — Skills, documentación y regresión

- Actualizar el wizard y las instrucciones de INIT/DEV/QA.
- Revisar los planes de arquitectura y documentar la semántica de `not_applicable`.
- Añadir evaluaciones del runtime para proyectos con y sin unit tests y para fallos reales.

## 7. Criterios de aceptación

1. Una configuración que no declare política mantiene `unit_tests` obligatorio.
2. Una configuración `required` exige comando, ejecución real, resultado válido y el informe nativo íntegro tanto en DEV como en el preflight de QA.
3. Una configuración `not_applicable` con motivo permite avanzar el gate de unit tests con estado visible `not_applicable`; no existe JUnit generado ni evidencia `passed` de ese gate.
4. `not_applicable` sin motivo o con un valor desconocido falla en `config validate` con un mensaje accionable.
5. Un fallo de tests, la ausencia de comando bajo política `required`, un informe vacío/inválido o un hash alterado siguen bloqueando.
6. Build, análisis estático, `secrets_scan`, `clean_code`, `architecture` y demás gates configurados siguen siendo obligatorios.
7. `qa plan` acepta el snapshot `not_applicable` sin exigir informe JUnit, pero no interpreta una afirmación manual ni una ficha QA como evidencia unitaria.
8. Inicio, adopción y rework producen el mismo resultado para la misma política.
9. Los runs existentes sin snapshot siguen siendo `required` hasta que una operación explícita y aprobada aplique la política del proyecto; la operación conserva checkpoints, eventos, artefactos y cambios locales.
10. El estado del run expone el motivo y la procedencia de la no aplicabilidad, y la configuración posterior no altera un run ya iniciado.

## 8. Plan de pruebas

- Unitarias de configuración: ausencia/default, enums inválidos, motivo obligatorio y normalización.
- Unitarias de state machine/resolver: requisitos `required` y `not_applicable` en DEV, adopción y rework.
- Contrato de checkpoint: `not_applicable` autorizado aceptado; evidencia `not_applicable` no autorizada, `failed` o `passed` sin ejecución real rechazada.
- Gate runner: con política no aplicable no ejecuta subprocesses ni crea reportes; con política requerida mantiene validación JUnit existente.
- QA: preflight acepta solo el snapshot no aplicable y mantiene comprobación de ruta/hash cuando los tests son requeridos.
- CLI/serialización: estado y eventos legibles en runs nuevos y antiguos; migración explícita de un run bloqueado sin pérdida de historial.
- Regresión: proyecto con suite que pasa, suite que falla, proyecto sin suite, comando ausente, informe manipulado y gates no unitarios fallidos.
- Ejecutar la suite de `cli-tools` y el validador de skills/documentación afectadas.

## 9. Riesgos y decisiones pendientes

| Tema | Recomendación | Por qué |
|---|---|---|
| Autoridad para declarar que no aplica | Política versionada revisada por el equipo; congelada al crear el run | Evita que el agente rebaje gates en medio de la ejecución y hace reproducible la decisión. |
| Significado de gate omitido | Resultado explícito `not_applicable`, distinto de `passed` | Preserva semántica y evita informes falsos. |
| Runs ya bloqueados | Aplicación explícita con aprobación/evento, sin reescritura histórica | Permite reanudar sin borrar checkpoints ni relajar otros gates silenciosamente. |
| Cobertura | No sustituir automáticamente unit tests por QA manual/E2E | Son capas diferentes; el plan de pruebas determina la cobertura de producto por separado. |
| Cambio de política a futuro | Los runs nuevos toman la nueva política; los activos conservan snapshot | Evita cambios retroactivos de requisitos. |

## 10. Dependencias y recomendación de entrega

- Dependencia técnica: contrato común de evidencia y validación de checkpoints, porque `not_applicable` no puede limitarse a filtrar un gate de la lista.
- Dependencia de producto: aprobación del esquema de configuración y del procedimiento para desbloquear runs existentes.
- Entrega recomendada: una US para aplicabilidad de unit tests de extremo a extremo; una US vinculada pero independiente para alinear QA manual, smoke y `qa_waiver` según la incidencia.
- No incluir cambios en una app consumidora ni usar el run de la incidencia como entorno de prueba; validar con repositorios temporales y fixtures del CLI.
