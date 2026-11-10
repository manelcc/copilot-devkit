# Guía educativa de implementación manual

## Propósito y tono

La guía acompaña a una persona junior o middle mientras programa. No es un informe de auditoría ni
una lista de funciones: debe poder seguirse en el editor, aprender con ella y saber cómo verificar
el avance. Habla directamente a la persona, con lenguaje claro y términos técnicos explicados en
su contexto. Adapta el lenguaje, IDE y herramientas al proyecto real, no a este ejemplo.

Antes de redactar, inspecciona la arquitectura, los símbolos, los tests y los comandos existentes.
Describe las nuevas clases y funciones como propuestas; no inventes métodos ni ubicaciones existentes.
Si no puedes verificar información imprescindible, bloquea y pide contexto en vez de rellenar huecos.

## Contrato del plan JSON v3

El plan conserva la matriz AC → cambio → test → riesgo y las fichas de QA. Además:

- `tutorial_overview`: `flow` explica el recorrido del cambio; `learning_objectives` y
  `prerequisites` son listas no vacías de textos útiles para el proyecto.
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
- En v3 no uses `instructions`, `declarations` ni `functions` en el paso: el código vive una sola vez
  en las acciones para que las explicaciones, la guía y la aprobación no diverjan.

El validador comprueba estos campos y referencias, no si la explicación enseña bien ni si el código
funciona. Revisa esas cualidades contra el repositorio antes de solicitar aprobación.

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
7. **Seguridad y aprobación:** no incluyas secretos ni datos reales. El tutorial forma parte del
   plan aprobado; si algo no coincide con el código, detenerse y solicitar revisión.

## Ejemplo ilustrativo de un paso Swift

Este ejemplo muestra el formato, no una API de un proyecto real ni un plan completo. Una US real
necesita también el paso para implementar el test `T1`, el resto de la matriz y los criterios de QA.

Ejemplo de `tutorial_overview`:

```json
{
  "flow": "El componente de pantalla consulta Countdown para decidir si la cuenta ha terminado.",
  "learning_objectives": ["Separar una regla de cálculo de la interfaz y entender un Value Object."],
  "prerequisites": ["Abrir en Xcode el proyecto de ejemplo y localizar el target de la aplicación."]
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
        "location": "En Xcode, crea Source/Countdown/Countdown.swift en el grupo Countdown del target App.",
        "instruction": "Añade un archivo Swift llamado Countdown.swift, marca App en Target Membership y escribe su contenido completo.",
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
        "instruction": "Comprueba en el editor la firma de hasFinished y el tipo de retorno.",
        "expected": "La función recibe elapsed de tipo Int y devuelve Bool.",
        "on_failure": "Revisa los dos puntos del parámetro y la flecha antes de Bool."
      }
    ]
  }
}
```

La guía resultante coloca la acción, el código y sus explicaciones juntos; después muestra la
comprobación y el título de `T1`. No muestra únicamente una ficha con metadatos ni requiere deducir
dónde encaja un bloque de código.

## Planes ya aprobados

Los planes v2 aprobados siguen siendo válidos para continuar DEV; al renderizarlos se advierte que
usan el formato anterior. Los nuevos planes y aprobaciones requieren v3. Para mejorar una guía
existente, conserva el plan y la aprobación originales: redacta el v3 como propuesta y solicita
aprobación del contenido nuevo. Renderiza cada revisión en un directorio diferente: la guía y el plan
de pruebas usan nombres fijos y `plan render` los sobrescribe en el directorio de salida. Si el run
ya superó `INIT.PLAN`, no hay una operación general
atómica para volver a planificarlo: consulta el estado y, si no hay una vía soportada, propone pausar
y abrir un run sucesor con trazabilidad; no edites estado ni reutilices la aprobación anterior.
