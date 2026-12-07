# Guía educativa de implementación manual

## Propósito y tono

La guía acompaña a una persona junior o middle mientras programa. No es un informe de auditoría ni
una lista de funciones: debe poder seguirse en el editor, aprender con ella y saber cómo verificar
el avance. Habla directamente a la persona, con lenguaje claro y términos técnicos explicados en
su contexto. Adapta el lenguaje, IDE y herramientas al proyecto real, no a este ejemplo.

Antes de redactar, inspecciona la arquitectura, los símbolos, los tests y los comandos existentes.
Describe las nuevas clases y funciones como propuestas; no inventes métodos ni ubicaciones existentes.
Si no puedes verificar información imprescindible, bloquea y pide contexto en vez de rellenar huecos.

## Entorno de desarrollo por módulo

Usa los perfiles y rutas resueltos en `STACK_DETECT`; no deduzcas iOS solo por la extensión Swift.
Para cada módulo iOS afectado (`ios-uikit` o `ios-swiftui`), la guía se implementa en **Xcode por
defecto**, sin pedir una confirmación adicional. Registra el módulo y perfil en
`tutorial_overview.environments` y escribe `ide: "Xcode"` para que la elección figure en el plan
aprobado. Si la persona solicita expresamente otro IDE, registra su nombre en `ide` y adapta las
acciones principales a esa elección. En un repositorio mixto aplica la regla solo a los módulos iOS:
no impongas Xcode a Android, backend o código compartido de KMP/CMP.

Para el recorrido con Xcode:

1. Abre el workspace o proyecto que corresponda. Para cada archivo que haya que crear manualmente en
   el proyecto, indica dónde seleccionarlo en el navegador, `File > New > File` o la opción adecuada,
   nombre, carpeta y target o targets concretos cuando corresponda. Escribe el código de producción
   completo; no incluyas en targets de app los harnesses externos ni archivos de otros módulos.
2. Explica que Xcode mantiene las referencias que procedan y pide comprobar la ubicación,
   `Target Membership` y `Build Phases > Compile Sources` cuando el tipo de proyecto los use. Evita
   registrar dos veces el mismo archivo y no atribuyas a la app un archivo de una extensión o test.
   Los grupos sincronizados con el sistema de archivos y SwiftPM pueden funcionar de otra forma:
   verifica la estructura real antes de prescribir esas comprobaciones.
3. No conviertas en acciones principales las referencias que genera Xcode: no pidas escribir
   `PBXBuildFile`, `PBXFileReference`, `PBXGroup`, `PBXSourcesBuildPhase` ni UUID de registro en
   `project.pbxproj`. Tampoco presentes un script de edición del proyecto como sustituto de crear el
   archivo desde Xcode. Puedes mencionar el diff generado sin exigir que se edite.
4. No supongas que toda configuración es automática. Describe las decisiones necesarias
   (p. ej. ajustes de build o capabilities) mediante la interfaz de Xcode cuando exista; conserva
   comandos de terminal para pruebas y gates que realmente los necesiten. Si el proyecto usa un
   generador o una configuración que no puedes verificar, detente y solicita contexto.

Si aporta valor, añade al final un `tutorial_appendices` para otros IDE con instrucciones específicas
verificadas en el proyecto: cómo incluir un archivo ya creado, cómo comprobar su pertenencia al target
y cómo evitar referencias duplicadas. Es una alternativa, nunca algo que ejecutar después de Xcode.
No inventes UUID, rutas ni secciones del proyecto. Si el IDE alternativo fue solicitado expresamente,
su procedimiento pertenece a los pasos principales y no debes insertar instrucciones predeterminadas
de Xcode que lo contradigan.

## Contrato del plan JSON v3

El plan conserva la matriz AC → cambio → test → riesgo y las fichas de QA. Además:

- `tutorial_overview`: `flow` explica el recorrido del cambio; `learning_objectives` y
  `prerequisites` son listas no vacías de textos útiles para el proyecto.
- `tutorial_overview.environments` es una lista de `{module, profile, ide?}` por módulo afectado.
  `module` es la ruta relativa resuelta por `STACK_DETECT` (`"."` para la raíz), `profile` es un
  perfil registrado e `ide` es el nombre del IDE elegido. En iOS, si se omite `ide`, el renderizador
  usa Xcode; para una nueva guía registra `ide: "Xcode"` explícitamente salvo elección distinta del
  usuario. El campo sigue siendo opcional para poder abrir planes v3 anteriores sin alterarlos.
- Cada `implementation_steps[]` tiene `id`, `change_id`, `title`, `file`, `target`,
  `operation` (`create` o `modify`), `rationale`, `pattern`, `test_refs` y `tutorial`.
  `depends_on` referencia solo pasos anteriores y `code_language` es opcional. Cada cambio debe
  tener al menos un paso y cada test un título descriptivo.
- `tutorial.outcome` dice qué se conseguirá; `context` explica cómo encaja en el flujo;
  `pattern_explanation` enseña el patrón y su aplicación concreta o explica por qué no hace falta.
- `tutorial.actions` es una lista ordenada de acciones. Cada una tiene `title`, `operation`,
  `location`, `instruction` y `why`. `operation` es `create`, `insert`, `replace`, `remove`,
  `configure`, `inspect` o `run`. La ubicación identifica el archivo, clase y ancla verificada,
  y la instrucción deja claro si el fragmento es un archivo completo o una parte y qué conservar.
- Para `create`, `insert` y `replace`, la acción lleva `symbol` y `code` completo. Las demás
  operaciones pueden incluirlos cuando ayudan; si hay `code`, incluye siempre `symbol` y una lista
  `explanations` con objetos `fragment` y `meaning`. Cada fragmento es una línea o parte exacta del
  código mostrado. `language` permite cambiar el lenguaje del bloque respecto a `code_language`.
- Si ninguna acción contiene código, incluye `tutorial.no_code_reason` explicando por qué no se
  necesita, por ejemplo una configuración realizada en el IDE. No inventes funciones ficticias para
  cambios de configuración o documentación.
- `tutorial.checks` es una lista no vacía de `{instruction, expected, on_failure}`: qué comprobar,
  qué debería suceder y dónde mirar primero si no ocurre. No presentes como ejecutado ningún test.
- `tutorial_appendices` es opcional; si se incluye, es una lista no vacía de objetos con `title`,
  `context` y `actions`. Las acciones usan el mismo contrato que `tutorial.actions` y se muestran
  al final, fuera de los pasos principales. Tanto el entorno declarado como el apéndice forman parte
  del JSON y del hash de aprobación.
- En v3 no uses `instructions`, `declarations` ni `functions` en el paso: el código vive una sola vez
  en las acciones para que las explicaciones, la guía y la aprobación no diverjan.

El validador comprueba estos campos y referencias y rechaza algunos fragmentos explícitos de registros
PBX en acciones de un módulo declarado con Xcode. No interpreta todas las instrucciones en lenguaje
natural ni garantiza que la explicación enseñe bien o que el código funcione. Revisa esas cualidades
y el flujo real del IDE contra el repositorio antes de solicitar aprobación.

## Rúbrica antes de presentar la guía

1. **Orientación:** ¿se entiende el flujo completo, lo que aprenderá y qué necesita abrir o tener?
2. **Pasos pequeños:** ¿cada paso tiene un resultado concreto? Separa responsabilidades y métodos
   diferentes en pasos o acciones; evita agrupar una pantalla completa o varios flujos en un bloque.
3. **Lugar y operación:** ¿se sabe dónde buscar y exactamente qué insertar, reemplazar o retirar,
   sin borrar código existente? En cambios parciales indica anclas reales antes/después.
4. **Código para implementar:** ¿cada función necesaria tiene nombre, firma y cuerpo completos,
   imports y contexto suficientes? ¿Los fragmentos encajan entre sí y respetan la arquitectura y el
   comportamiento existente? No omitas lógica con pseudocódigo, `...` ni «ver función».
5. **Aprendizaje:** ¿explicas qué hacen las líneas o decisiones relevantes y por qué, incluidos los
   conceptos no evidentes? Un nombre de patrón sin explicar su utilidad no es suficiente.
6. **Pruebas:** ¿hay pasos para escribir los tests necesarios, no solo IDs? ¿Las comprobaciones
   tienen resultado esperado y orientación de fallo, y son realizables en ese momento? Si un test
   depende de pasos posteriores, di cuándo ejecutarlo; no inventes comandos o resultados.
7. **Entorno y automatismos:** ¿cada módulo iOS sigue Xcode salvo una elección explícita distinta?
   ¿La creación, ubicación y pertenencia al target se comprueban en la interfaz, sin volver a escribir
   lo que genera Xcode? ¿Un eventual apéndice para otro IDE es alternativo y está al final?
8. **Seguridad y aprobación:** no incluyas secretos ni datos reales. El tutorial forma parte del
   plan aprobado; si algo no coincide con el código, detenerse y solicitar revisión.

## Ejemplo ilustrativo de un paso Swift

Este ejemplo muestra el formato, no una API de un proyecto real ni un plan completo. Una US real
necesita también el paso para implementar el test `T1`, el resto de la matriz y los criterios de QA.

Ejemplo de `tutorial_overview`:

```json
{
  "flow": "El componente de pantalla consulta Countdown para decidir si la cuenta ha terminado.",
  "learning_objectives": ["Separar una regla de cálculo de la interfaz y entender un Value Object."],
  "prerequisites": ["Abrir en Xcode el proyecto de ejemplo y localizar el target de la aplicación."],
  "environments": [{"module": ".", "profile": "ios-uikit", "ide": "Xcode"}]
}
```

Ejemplo de un elemento de `implementation_steps`:

```json
{
  "id": "P1",
  "change_id": "C1",
  "title": "Crear el cálculo de fin de la cuenta",
  "file": "Source/Countdown/Countdown.swift",
  "target": "Countdown",
  "operation": "create",
  "rationale": "Separar el cálculo de la interfaz permite probarlo sin una pantalla.",
  "pattern": "Value Object.",
  "code_language": "swift",
  "depends_on": [],
  "test_refs": ["T1"],
  "tutorial": {
    "outcome": "Tendrás un tipo que indica cuándo termina una cuenta.",
    "context": "El componente que controla la pantalla consultará este tipo para decidir qué mostrar.",
    "pattern_explanation": "Un Value Object agrupa un valor y sus reglas; aquí guarda la duración y calcula si se ha alcanzado.",
    "actions": [
      {
        "title": "Crear el tipo y su consulta",
        "operation": "create",
        "location": "En el navegador de Xcode, selecciona el grupo Countdown.",
        "instruction": "Usa File > New > File para crear Countdown.swift en Source/Countdown, selecciona el target App y escribe su contenido completo. Xcode mantiene las referencias del proyecto.",
        "why": "Así el cálculo no depende del ciclo de vida de una vista.",
        "symbol": "Countdown.hasFinished(elapsed:)",
        "code": "struct Countdown {\n    let duration: Int\n\n    func hasFinished(elapsed: Int) -> Bool {\n        elapsed >= duration\n    }\n}",
        "explanations": [
          {"fragment": "struct Countdown", "meaning": "Declara un tipo por valor para agrupar la duración y su regla."},
          {"fragment": "let duration: Int", "meaning": "Guarda la duración sin permitir modificarla después de crear el valor."},
          {"fragment": "elapsed >= duration", "meaning": "Devuelve true cuando el tiempo transcurrido alcanza o supera la duración."}
        ]
      }
    ],
    "checks": [
      {
        "instruction": "Comprueba la firma y que el archivo pertenece al target App en Xcode.",
        "expected": "La función recibe elapsed de tipo Int y devuelve Bool; el archivo está una sola vez en el target App.",
        "on_failure": "Revisa la firma, la ruta y Target Membership; no añadas otra referencia."
      }
    ]
  }
}
```

La guía resultante coloca la acción, el código y sus explicaciones juntos; después muestra la
comprobación y el título de `T1`. No muestra únicamente una ficha con metadatos ni requiere deducir
dónde encaja un bloque de código.

Ejemplo opcional de apéndice, que solo debe incluirse si corresponde al proyecto:

```json
{
  "tutorial_appendices": [
    {
      "title": "Uso de otro IDE",
      "context": "Solo si no se utiliza Xcode; no repitas el registro realizado desde Xcode.",
      "actions": [
        {
          "title": "Comprobar la inclusión del archivo",
          "operation": "inspect",
          "location": "En el IDE alternativo y la configuración del proyecto.",
          "instruction": "Comprueba que el archivo existente está incluido una sola vez en el target correcto.",
          "why": "Crear el archivo en disco no garantiza que el proyecto lo compile."
        }
      ]
    }
  ]
}
```

## Planes ya aprobados

Los planes v2 aprobados siguen siendo válidos para continuar DEV; al renderizarlos se advierte que
usan el formato anterior. Los nuevos planes y aprobaciones requieren v3. Para mejorar una guía
existente, conserva el plan y la aprobación originales: redacta el v3 como propuesta y solicita
aprobación del contenido nuevo. Renderiza cada revisión en un directorio diferente: la guía y el plan
de pruebas usan nombres fijos y `plan render` los sobrescribe en el directorio de salida. Si el run
ya superó `INIT.PLAN`, no hay una operación general
atómica para volver a planificarlo: consulta el estado y, si no hay una vía soportada, propone pausar
y abrir un run sucesor con trazabilidad; no edites estado ni reutilices la aprobación anterior.
Los planes v3 anteriores sin `environments` ni apéndices conservan su renderizado; para cambiar su
guía, crea una nueva revisión con el entorno declarado y vuelve a solicitar aprobación.
