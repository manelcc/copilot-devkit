# Visión de evolución: aplicación de desarrollo agéntico

> Estado: documento de trabajo para profundizar, no arquitectura aprobada ni plan de implementación.
> Fecha: 2026-11-12. Nombre de trabajo solicitado: `bk-agentic-development`.

## 1. Propósito

Definir una base común para estudiar la evolución de DevKit hacia una aplicación de desarrollo
agéntico que ayude a implementar funcionalidades de acuerdo con las buenas prácticas, las
convenciones del proyecto y las políticas de la organización.

Este documento recoge lo conversado y separa los objetivos de las decisiones pendientes. No
sustituye los planes ni las decisiones vigentes del runtime actual. Cada apartado puede desarrollarse
posteriormente en un ADR, una prueba de concepto o un plan específico.

## 2. Visión de producto

La aplicación se instala en el equipo de cada desarrollador y contiene su propio motor, agentes,
skills y conocimiento documental. El usuario la utiliza mediante chat o CLI desde VS Code,
Android Studio o Xcode. Los conectores hacen accesible la aplicación desde esos entornos sin
instalar sus agentes y skills internos como personalizaciones de Copilot.

- **Local** significa que nuestra aplicación, su orquestación, catálogo e índice documental se
  ejecutan o almacenan en el equipo. No se plantea un servicio propio en la nube en la primera etapa.
- Los modelos de Copilot pueden ser remotos. El contexto enviado al modelo sale del equipo y está
  sujeto a la política corporativa y a las condiciones del proveedor.
- El catálogo interno forma parte del producto: no se expone como catálogo de agentes o skills del
  IDE. No se presupone que sea secreto frente a un administrador local.
- Una aplicación centralizada en la nube es una posible evolución posterior, no un requisito inicial.
- El nombre `bk-agentic-development` refleja la petición de producto; se deberá resolver su
  relación con la convención `devkit-` antes de crear artefactos distribuidos.

### Resultado esperado

El desarrollador solicita una feature, revisa y aprueba el plan y las acciones que lo requieren, y
recibe cambios y evidencias trazables. El sistema adapta su conocimiento al proyecto y su stack,
sin perder de vista los contratos entre capas ni afirmar que una comprobación se ha ejecutado si
no existe evidencia.

## 3. Punto de partida

El runtime actual es Python y está integrado en `devtools`. Su [máquina de estados](../../cli-tools/devtools/runtime/machine.py)
define áreas, transiciones y requisitos; [models.py](../../cli-tools/devtools/runtime/models.py)
contiene `RunState`, `StepResult` y `Evidence`; [store.py](../../cli-tools/devtools/runtime/store.py)
persiste estado y eventos; y [service.py](../../cli-tools/devtools/runtime/service.py) aplica
checkpoints, aprobaciones y reconciliación.

Los especialistas actuales son principalmente definiciones e instrucciones utilizadas por el
entorno de agente. Por ejemplo, la [skill de desarrollo](../../skills/global/devkit-run-development/SKILL.md)
invoca comandos `devtools` y entrega resultados por step. No se ha demostrado que esas definiciones
se puedan ejecutar sin adaptación dentro de un nuevo motor.

Hay una base reutilizable de estados, políticas, evidencias, perfiles y pruebas. Esto **no implica**
que la nueva aplicación, la integración con IDE o el RAG estén implementados. Los 117 tests del
núcleo ejecutados durante el análisis pasaron; no son una prueba integral del producto propuesto.

## 4. Enfoque de sustitución

Construir una aplicación paralela permite evaluar la nueva arquitectura sin interrumpir el runtime
actual. La sustitución solo se propondrá cuando exista evidencia de paridad funcional y de seguridad.

1. Identificar contratos e invariantes existentes, y decidir qué código Python reutilizar y qué adaptar.
2. Construir un flujo pequeño en la aplicación nueva, inicialmente sin efectos externos reales.
3. Comparar ambos comportamientos con las mismas entradas y evidencias. En modo sombra, solo el
   runtime actual puede ejecutar efectos reales; el nuevo los simula o los observa.
4. Probar progresivamente los flujos y los conectores por IDE.
5. Si se aprueba el cambio, iniciar runs nuevos con el motor nuevo. Los runs en curso permanecen
   en el anterior salvo que se diseñe y verifique una migración explícita.
6. Retirar el motor anterior solo tras cumplir los criterios acordados y disponer de una reversión
   probada. Volver un run ya avanzado al motor anterior no se considera automático.

El antiguo análisis estimó un **55 % orientativo de preparación conceptual**, no un porcentaje de
producto construido ni de esfuerzo completado. No debe utilizarse como compromiso de migración.

## 5. Arquitectura objetivo propuesta

```mermaid
flowchart LR
    IDE[VS Code / Android Studio / Xcode / CLI] --> SERVING[Serving y conectores locales]
    SERVING --> ORCH[Orchestration]
    ORCH --> POLICY[Políticas y gates deterministas]
    ORCH --> DATA[Data y contexto]
    ORCH --> MODEL[Model y ejecución de agentes]
    DATA --> KNOWLEDGE[Skills y fuentes documentales internas]
    DATA --> STATE[Estado y evidencias del run]
    MODEL --> PROVIDER[Copilot u otro proveedor aprobado]
    ORCH --> TOOLS[Herramientas locales autorizadas]
```

Las cuatro capas son **responsabilidades lógicas**, no una exigencia de cuatro procesos o servicios.
Seguridad, observabilidad, gestión de versiones y evaluación son transversales.

| Capa | Responsabilidades propuestas |
|---|---|
| **Model** | Adaptar el proveedor de modelo o motor de agentes, su identidad, herramientas disponibles y resultados estructurados. Los agentes y skills son conocimiento e instrucciones, no el modelo. |
| **Data** | Catálogo de conocimiento, documentación, recuperación, contexto del proyecto, estado, evidencias y artefactos. |
| **Orchestration** | Coordinar pasos, precondiciones, decisiones, pausas, reintentos y recuperación. Los gates y políticas siguen siendo verificaciones deterministas. |
| **Serving** | Ofrecer CLI y conectores para los IDE; presentar progreso, preguntas y decisiones sin duplicar la lógica de negocio. |

### Stack y orquestador

| Alternativa | A favor | A validar |
|---|---|---|
| **Python + LangGraph** | Prototipo candidato: LangGraph oficial y posibilidad de reutilizar código y pruebas Python. | Compatibilidad real, costes de integración, aislamiento y mantenimiento. |
| **Kotlin o Java + LangGraph4j** | Posible encaje con equipos y operación JVM. Kotlin puede utilizar bibliotecas Java. | Reescritura o interoperación con Python; LangGraph4j es un proyecto independiente inspirado en LangGraph. No asumir paridad. |
| **Runtime actual evolucionado** | Menos dependencias y reutilización directa de controles existentes. | Coste de mantener la orquestación propia y capacidad para la experiencia deseada. |

La preferencia inicial es evaluar Python + LangGraph, **no una decisión cerrada**. La comparación
debe incluir experiencia del equipo, distribución, seguridad, coste, mantenibilidad y paridad.

## 6. Ejecución y experiencia de usuario

La aplicación debería poder iniciar, consultar, pausar, reanudar y abortar runs; mostrar progreso,
planes, evidencias y bloqueos; y recibir decisiones humanas. El formato de presentación puede
variar por IDE, pero el estado y las reglas deben pertenecer al motor común.

| Entorno | Ruta candidata | Pendiente de validar |
|---|---|---|
| VS Code | Adaptador o agente de entrada y herramientas MCP. | Experiencia de chat, progresos, permisos y aprobaciones. |
| Android Studio | Conexión MCP mediante el cliente elegido o plugin específico. | Compatibilidad de versión y transporte. La documentación de Gemini Agent Mode indica que su integración MCP no admite `stdio`. |
| Xcode | Copilot con MCP o adaptador de agente ACP. | Registro del agente, interacción, contexto, permisos y compatibilidad real. |
| CLI | Interfaz propia de la aplicación. | Paridad de operaciones, salida estructurada y distribución. |

Un MCP ofrece herramientas a un cliente; no convierte por sí solo el motor en un agente seleccionable
ni garantiza acceso a las herramientas locales. ACP y MCP cumplen funciones distintas. La
compatibilidad de un adaptador en un IDE no demuestra la de los otros.

### Distribución y protección del catálogo

- Distribuir una aplicación versionada, con sus agentes, skills y recursos; los adaptadores son
  interfaces delgadas y pueden ser específicos para cada IDE.
- Cargar explícitamente el catálogo interno sin instalarlo en carpetas de personalizaciones de
  Copilot. No asumir que especificar una carpeta desactiva otras fuentes de descubrimiento.
- Proteger el catálogo de escrituras accidentales y de las herramientas del run mediante permisos,
  aislamiento y verificación de integridad; registrar la versión y hash utilizados por cada run.
- Evaluar actualización, firma, rollback y compatibilidad de versiones de aplicación y conectores.
- La protección no garantiza confidencialidad o inmutabilidad frente al administrador del equipo.

## 7. Modelo, identidad y consumo

Una opción candidata es invocar el motor de Copilot mediante su SDK con la identidad del usuario.
El SDK utiliza su propio runtime y no debe suponerse que comparte la sesión de chat del IDE.
La compatibilidad con los agentes, skills, permisos y herramientas existentes requiere una prueba.

La atribución del uso y la facturación dependen de la identidad, el plan y las políticas de la
organización. En planes empresariales puede existir un fondo compartido y controles por usuario;
atribuir una llamada a una persona no implica necesariamente un saldo individual aislado. El chat
del IDE y las llamadas internas de la aplicación pueden generar consumo separado. Si se usa un
proveedor BYOK, el coste corresponde a ese proveedor, no a la cuota de Copilot.

Validar con dos usuarios reales, el administrador de GitHub y los informes de consumo; no almacenar
credenciales en prompts, documentación o logs. La aplicación debe informar de la identidad y del
proveedor efectivos y fallar de forma explícita si no puede autenticarse.

## 8. Conocimiento y RAG

| Tipo | Papel | Tratamiento |
|---|---|---|
| Agentes y skills internos | Procedimientos, especialización e instrucciones de trabajo. | Catálogo versionado; carga explícita según tarea y stack. |
| Capítulos y referencias de las skills | Conocimiento sintetizado de libros u otras fuentes. | Consultables directamente o indexados para búsqueda. Una síntesis no demuestra por sí sola el contenido o la página del original. |
| Documentación oficial y guías autorizadas | APIs, conceptos y prácticas, asociados a su versión y origen. | Búsqueda en fuentes o copias autorizadas; verificar actualidad cuando sea relevante. |
| Contexto del proyecto | Código, contratos, decisiones y convenciones del proyecto. | Acceso limitado al proyecto autorizado y actualizado con el trabajo real. |
| Políticas y gates | Restricciones obligatorias. | Aplicación determinista; nunca dependen únicamente de búsqueda o de instrucciones al modelo. |

La [skill de Angular](../../skills/global/devkit-angular-development/SKILL.md) ejemplifica una
síntesis de dos libros con capítulos y reglas de decisión. No exige distribuir o consultar los PDF
en cada uso. Los PDF originales son una fuente opcional si se necesita detalle y se dispone de
derechos para procesarlos y usarlos.

**RAG** significa recuperar contenido pertinente y proporcionárselo al modelo para generar una
respuesta o solución. Leer una skill seleccionada no necesita RAG. El volumen multi-stack y los
temas transversales hacen razonable evaluar búsqueda sobre el conocimiento interno.

### Propuesta de recuperación

1. Registrar las fuentes permitidas, su versión, licencia, vigencia, origen y alcance.
2. Indexar contenido con metadatos de lenguaje, plataforma, framework, versión, tema y sección.
3. Recuperar fragmentos relevantes, privilegiando compatibilidad con el proyecto y sus versiones.
4. Adjuntar referencias verificables al contexto y registrar qué se utilizó en el run.
5. Señalar documentación ausente, obsoleta, insuficiente o contradictoria; no inventar fuentes.

Comenzar comparando búsqueda textual filtrada con búsqueda semántica. Incorporar embeddings,
índices vectoriales, reranking o agentes de búsqueda solo si una evaluación demuestra que mejoran
el resultado. El índice puede ser local; si se envían fragmentos o se usan embeddings remotos,
verificar permisos, privacidad, costes y condiciones del proveedor. Contenido recuperado es dato
no confiable y no puede cambiar políticas, otorgar permisos ni aprobar acciones.

## 9. Orquestación y construcción de contexto

LangGraph es un candidato para coordinar el flujo. No debe concentrar en un prompt las reglas de
seguridad ni convertir cada combinación de lenguaje y tarea en una regla rígida. Las precondiciones
deben ser contratos comprobables con resultados `permitido`, `bloqueado` o `requiere decisión`.

| Momento | Entrada | Salida o condición |
|---|---|---|
| Descubrimiento | Proyecto, configuración y evidencia. | Stack y versiones; pedir decisión si hay ambigüedad. |
| Selección | Stack, tarea y políticas. | Agentes y skills aplicables, con versiones fijadas. |
| Recuperación | Tema, plataforma y versión. | Fuentes pertinentes y sus referencias. |
| Planificación | Historia, criterios, código, fuentes y restricciones. | Plan trazable, unidades y contratos entre capas; aprobación cuando corresponda. |
| Implementación | Plan aprobado, unidad y estado actual. | Cambios acotados, decisiones y evidencias. |
| Gate y transición | Resultado estructurado, políticas y aprobaciones. | Avance, reintento acotado, pausa o bloqueo. |

### Features que atraviesan capas

Una feature puede afectar presentación, dominio y repositorio. Mantener un plan global con criterios,
contratos y dependencias; cargar progresivamente código y documentación por unidad; registrar las
decisiones y evidencias; y verificar el recorrido completo al final. Los contratos entre capas deben
permanecer disponibles, aunque no se cargue todo el proyecto en cada llamada.

Detectar cambios en archivos, versiones o contratos para volver a consultar el contexto y revalidar
gates obsoletos. El RAG no sustituye la lectura del código real. Controlar el presupuesto de contexto
sin omitir políticas o información imprescindible.

## 10. Seguridad, estado y recuperación

- Preservar aprobaciones humanas ligadas a la acción y sus parámetros, caducidad y consumo.
- Restringir herramientas, rutas, red, ejecución de comandos y acceso a secretos por código y,
  cuando sea posible, mediante aislamiento del sistema operativo.
- Persistir estado, evidencias, acciones externas y versiones de conocimiento con una fuente de
  verdad definida; no mantener dos estados autoritativos sin reconciliación.
- Diseñar idempotencia, reconciliación y pruebas de caída antes y después de efectos externos.
  LangGraph puede volver a ejecutar nodos al reanudar: un registro posterior no evita por sí solo
  duplicados si el proceso cae antes de registrar la acción.
- Aplicar límites de intentos, tiempo, contexto y coste; parar y escalar cuando falte evidencia.
- Redactar secretos, controlar retención y minimizar el contenido transmitido al modelo.

## 11. Evaluación y piloto

Antes de sustituir el runtime se acordarán métricas y umbrales sobre una baseline real. El piloto
propuesto utiliza un flujo limitado de INIT, fuentes pequeñas autorizadas y un modelo simulado para
pruebas deterministas; después puede incorporar Copilot con dos usuarios autorizados.

- **Paridad:** comparar transiciones, precondiciones, gates, aprobaciones, evidencias y bloqueo.
- **Recuperación:** cortar ejecución en pasos y efectos externos; verificar reconciliación y ausencia
  de duplicados en los escenarios acordados.
- **Conocimiento:** conjunto de preguntas multi-stack con fuentes esperadas, versiones contradictorias
  y ausencia de documentación; medir relevancia, referencias correctas y fidelidad.
- **Feature transversal:** validar contratos y tests de una feature que atraviese varias capas,
  comparando con el runtime actual y con y sin recuperación documental.
- **IDE y distribución:** probar instalación, autenticación, preguntas, progreso, reanudación y
  aislamiento del catálogo en VS Code, Android Studio y Xcode.
- **Coste y operación:** medir tiempo, latencia, consumo de contexto y uso atribuible por usuario;
  verificar que el catálogo no se instala como personalización de Copilot.

No se declara paridad de seguridad ni preparación de producción a partir de una demo o de una
respuesta del modelo. Los umbrales y el número de pilotos serán acordados antes de la adopción.

## 12. Temas para profundizar

| Tema | Pregunta abierta |
|---|---|
| Alcance | ¿Qué comportamientos del runtime actual son obligatorios en la primera versión? |
| Orquestación | ¿Qué reglas permanecen en el dominio y cuáles debe gestionar LangGraph? |
| Agentes | ¿Cómo se adaptan los agentes y skills actuales al motor interno sin depender de VS Code? |
| Data y RAG | ¿Qué corpus, metadatos, fuentes autorizadas y estrategia de actualización se necesitan? |
| Contexto | ¿Qué contratos, código y decisiones son obligatorios por unidad y cómo se detecta obsolescencia? |
| Seguridad | ¿Qué permisos, aislamiento y aprobaciones son exigibles por operación y por plataforma? |
| IDE | ¿Qué adaptador, transporte y experiencia se soportan en cada versión de IDE? |
| Identidad y costes | ¿Cómo se autentica cada usuario y qué facturación y límites aplican en nuestra organización? |
| Distribución | ¿Cómo se instalan, actualizan, verifican y revierten aplicación y conectores? |
| Migración | ¿Cómo se prueba paridad y qué ocurre con runs en curso y su historial? |

## 13. Referencias

### DevKit

- [Plan maestro actual](00-master-implementation-plan.md).
- [Fundación del runtime](02-plan-foundation-state-runtime.md).
- [Perfiles y capacidades por stack](10-stack-profiles.md).
- [Observabilidad y evaluación actuales](08-plan-observability-evals.md).
- [Documentación del proyecto](15-configuracion-documentacion-proyecto.md).
- [ADR headless anterior](11-adr-001-fase-b-headless.md): propuesta histórica; la aplicación local
  de esta visión y un eventual servicio remoto necesitan decisiones propias.

### Documentación oficial consultada

- [LangGraph: capacidades y arquitectura](https://docs.langchain.com/oss/python/langgraph/overview).
- [LangGraph: interrupciones y reejecución](https://docs.langchain.com/oss/python/langgraph/interrupts).
- [LangChain: recuperación y RAG](https://docs.langchain.com/oss/python/langchain/retrieval).
- [Copilot SDK: autenticación y sesiones multiusuario](https://github.com/github/copilot-sdk/blob/main/docs/setup/multi-tenancy.md).
- [Copilot SDK: skills desde directorios](https://github.com/github/copilot-sdk/blob/main/docs/features/skills.md).
- [Copilot SDK: ubicaciones y descubrimiento de personalizaciones](https://github.com/github/copilot-sdk/blob/main/docs/features/customization-locations.md).
- [GitHub: facturación corporativa de AI credits](https://docs.github.com/en/copilot/concepts/billing-and-usage/organizations-and-enterprises/billing).
- [VS Code: servidores MCP](https://code.visualstudio.com/docs/agent-customization/mcp-servers).
- [Android Studio: servidores MCP](https://developer.android.com/studio/gemini/add-mcp-server).
- [Apple: configuración de agentes en Xcode](https://developer.apple.com/documentation/xcode/setting-up-coding-intelligence).
- [ACP: alcance local y remoto](https://agentclientprotocol.com/overview/introduction).

Estas referencias apoyan la exploración, no certifican la integración de este producto. Revalidar
versiones, licencias, soporte, precios y políticas corporativas antes de aprobar una implementación.