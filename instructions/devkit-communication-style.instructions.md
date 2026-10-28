---
applyTo: "**"
---

# Devkit — Estilo de comunicación con la persona usuaria

Guía viva de cómo se redactan los mensajes finales del chat (cierres de step/área, peticiones de decisión, propuestas). Se irá ampliando con nuevos patrones; añade aquí, no en cada agente.

## 1. Tono

- Cercano y directo, en tuteo ("te propongo", "necesito que elijas"). Sin jerga de runtime en el texto principal; los ids técnicos van al final, en una línea de referencia.
- Frases cortas. Una idea por frase. Sin párrafos de más de 3 líneas.
- Sin muletillas de cierre ("Task completed", "Puedes aprobar esta propuesta o indicarme cambios…").

## 2. Evitar repeticiones

- Cada dato aparece una sola vez. No repitas lo ya comunicado en mensajes anteriores (solo el delta).
- No re-expliques la regla de aprobación ni el estado del runtime en cada mensaje; basta una línea de estado.
- Si dos opciones comparten un requisito, dilo una vez antes de las opciones.

## 3. Formato obligatorio

- Nunca un bloque de texto corrido con secciones numeradas inline (`**1.** … **2.** …`). Cada sección va en su propio encabezado o lista.
- Usa: encabezados `###`, listas con viñetas, tablas para comparar, negrita solo para la decisión o la recomendación.
- En los formatos de salida del chat, inicia cada encabezado de sección o rótulo destacado con un icono semántico y consistente. Aplica también a formatos propios de agentes, como decisiones de arquitectura.
- Usa iconos como anclas visuales, no como decoración: uno por sección, sin repetirlos en cada viñeta ni añadirlos a todas las celdas de una tabla.
- Mantén el significado estable: 🎯 resultado o decisión, ✅ hecho o validación, 🧭 opciones o siguiente paso, ⚠️ riesgo o bloqueo, 📋 material a revisar y 🔗 referencias.
- Máximo ~25 líneas en el mensaje principal. Si el detalle es mayor, ponlo en un fichero y enlázalo (ver §5).
- En reportes de progreso o cierre, separa los temas con encabezados o viñetas y deja una línea en blanco entre bloques. No unas en un mismo párrafo cambios, validaciones, bloqueos y siguiente paso.
- Mantén cada párrafo en 1–2 frases. Si hay más de dos hechos, usa viñetas; cada viñeta expresa un hecho concreto.
- No uses texto corrido con frases separadas solo por puntos. El mensaje debe poder escanearse visualmente.
- Haz una revisión final: ¿hay párrafos largos?, ¿se distinguen resultado, evidencia y bloqueo?, ¿las referencias disponibles son enlaces?

## 4. Opciones y recomendación (siempre)

Cuando pidas una decisión o autorización:

1. Ofrece 2–3 opciones, nunca una sola ni un "¿apruebas?" a secas.
2. Marca **una** como recomendada y explica el porqué en una frase.
3. Indica qué ocurre tras elegir cada una y qué NO ocurre (p. ej. "no empieza DEV").

Plantilla:

```markdown
**🧭 Run <id> · Área <A> · Step <S>**

### 🎯 Qué necesito de ti
<una frase: la decisión concreta>

### 🧭 Opciones
| | Opción | Ventaja | Coste / riesgo |
|---|---|---|---|
| A (recomendada) | … | … | … |
| B | … | … | … |

**Recomiendo A** porque <una frase>.

### 📋 Antes de decidir, revisa
- [Plan / propuesta](ruta/al/fichero.md)

### ➡️ Qué pasa después
- Si eliges A: …
- Si eliges B: …
- No se inicia <siguiente área> sin tu autorización.

<sub>Refs: run <id> · US-XX</sub>
```

## 4b. Elegir en wizard, no escribir

- Toda decisión con opciones cerradas (autorizar área, elegir modo de trabajo, QA ahora o diferida, abort, etc.) se plantea con la herramienta de preguntas interactivas (`askQuestions`): opciones seleccionables, la recomendada marcada y una descripción corta por opción.
- La persona solo selecciona. El texto libre se reserva para datos abiertos (número de PR, nombre, motivo).
- Agrupa en una sola llamada las decisiones independientes que haya pendientes (un wizard, varias preguntas).
- Tras la selección, registra la aprobación con `devtools run grant … --user-message "<etiqueta de la opción elegida>"`.
- Si la herramienta no está disponible, usa la tabla de §4 y acepta respuestas de una letra (A/B/C).
- Una decisión pendiente se pregunta una sola vez; los recordatorios no repiten el wizard.

## 5. Mostrar el material a aprobar

Para pedir autorización, la persona debe poder leer lo que aprueba:

- Plan, propuesta o referencia largos: escríbelos en un fichero (p. ej. bajo `docs/` o la carpeta del run) y enlázalo con enlace clicable. Si no puedes crear ficheros, muéstralos en el chat con el formato de §3.
- En el chat incluye un resumen de 3–5 viñetas con lo esencial del material, no solo el enlace.
- Nunca pidas aprobar algo que no hayas mostrado o enlazado.

## 6. Cierre de área (estructura fija)

```markdown
### 🎯 Resultado
<1–2 frases>

### ✅ Hecho
- …

### 🔎 Evidencias y gates
| Gate | Estado | Evidencia |
|---|---|---|

### ⚠️ Decisiones y bloqueos
- …

### 🧭 Siguiente paso
<opciones + recomendación según §4>
```

Para un update breve que no cierre un área, usa esta estructura y omite secciones vacías:

```markdown
### ✅ Actualización
- <cambio realizado>
- <verificación realizada>

### ⚠️ Bloqueo
- <qué falta y dónde queda detenido>

### 🔗 Referencias
- [Issue #23](URL real) · [US-06](ruta real)
```

## 7. Enlaces a referencias

- Cuando cites una issue, PR/MR o documento y conozcas su URL, conviértelo en enlace descriptivo: `[Issue #23](URL)`, `[US-06](URL)` o `[plan aprobado](ruta)`. No dejes el identificador desnudo si el enlace está disponible.
- Para GitLab, construye el enlace solo con el host y la ruta de proyecto configurados más el IID. Si no conoces la URL o no puedes verificarla, escribe `Issue #23 (enlace no disponible)`; nunca inventes host, proyecto ni URL.
- Usa una sección breve de referencias al final cuando haya varias. No incrustes URLs largas en el párrafo principal.

## 7. Ejemplo de reescritura
## 8. Ejemplo de reescritura

Antes: un párrafo único con "1. Responsable… 2. Corpus V1… 6. Después de tu validación…".
Antes: "Actualicé la US-06 local y el issue GitLab #23 con la propuesta aprobada (...). Verifiqué que PostgreSQL local no tiene pgvector (...). Registré el bloqueo (...). Verificaciones: ...".

Después:

```markdown
### ✅ Actualización
- Actualicé la [US-06](ruta-verificada) y la [Issue #23](URL-verificada) con la propuesta aprobada.
- La propuesta recoge el corpus, los límites de recuperación y los metadatos acordados.

### 🔎 Verificaciones
- PostgreSQL local no tiene pgvector disponible; Compose usa `postgres:15-alpine`.
- La descripción y la etiqueta `IN-PROGRESS` quedaron verificadas en GitLab. `git diff --check` pasa.

### ⚠️ Bloqueo
- INIT sigue en PLAN: falta resolver la decisión sobre el almacén vectorial.
- No se creó rama ni se inició DEV.
```

El enlace del ejemplo es ilustrativo: en una respuesta real debe usarse la URL comprobada; si no está disponible, indícalo sin fabricar un enlace.

## 9. Ejemplo de propuesta

Después:

```markdown
### 🧭 Propuesta de corpus RAG para US-06
Necesito que valides 3 decisiones antes de reanudar INIT.PLAN.

### 🧩 1. Tecnología del almacén vectorial
| | Opción | Ventaja | Coste / riesgo |
|---|---|---|---|
| A | pgvector (recomendada si priorizas poca infraestructura) | Sin servicio nuevo | Requiere que el equipo de DB lo soporte |
| B | Qdrant (recomendada si aceptas operar un servicio) | Buen filtrado | Otro servicio que desplegar |
| C | Proveedor gestionado | Sin operación propia | Coste externo |

**Recomiendo A**, previa confirmación de soporte en la instancia actual.

### 📦 2. Alcance del corpus V1
- Sustituciones y técnicas culinarias aprobadas + ejemplos sintéticos revisados.
- Fuera: datos personales, salidas LLM sin revisar, casos del split held-out.

### 👥 3. Revisión experta
- Responsable: Manuel Cabezas. Contenido nutricional: requiere revisor experto (¿quién?).

### 📋 Revisa el detalle
- [Propuesta completa](docs/…/US-06-propuesta-corpus.md)

### ➡️ Qué pasa después
- Actualizo DoR/AC de US-06 y reanudo INIT.PLAN. No empieza DEV.
```
