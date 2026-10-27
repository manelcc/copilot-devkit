# Clean Code Review - <scope-title>

| Campo | Valor |
|---|---|
| Rama | `<branch>` |
| Scope | `<working-tree|commits|paths>` |
| Fecha | `<YYYY-MM-DD>` |
| Lenguaje | `<Kotlin|Java|Swift|Python|TypeScript|Mixed>` |
| Ficheros analizados | `<N>` |
| Hallazgos totales | `<N>` |

---

## Politica de clasificacion aplicada (obligatoria)

- `NEW`: problema creado en lineas nuevas/modificadas en esta rama.
- `TOUCHED`: problema preexistente en simbolo tocado por la rama (mantenido o empeorado).
- `LEGACY`: problema heredado fuera del cambio efectivo de la rama.

Campos obligatorios por hallazgo:

- `Origin`: `NEW | TOUCHED | LEGACY`
- `InChangedLines`: `yes | no`
- `InChangedSymbol`: `yes | no`

---

## Resumen por origen (obligatorio)

| Origin | Count | HIGH | MEDIUM | LOW |
|---|---:|---:|---:|---:|
| NEW | `<N>` | `<N>` | `<N>` | `<N>` |
| TOUCHED | `<N>` | `<N>` | `<N>` | `<N>` |
| LEGACY | `<N>` | `<N>` | `<N>` | `<N>` |
| TOTAL | `<N>` | `<N>` | `<N>` | `<N>` |

---

## Resumen ejecutivo

| Severidad | Count | Simbolos / areas afectadas |
|---|---:|---|
| HIGH | `<N>` | `<symbols>` |
| MEDIUM | `<N>` | `<symbols>` |
| LOW | `<N>` | `<symbols>` |

---

## Hallazgos NEW (obligatorio)

### FINDING-XX - <HIGH|MEDIUM|LOW>

| Campo | Valor |
|---|---|
| Severity | `<HIGH|MEDIUM|LOW>` |
| Rule | `<CC-XX|CC-KT-XXX|CC-JV-XXX|CC-SW-XXX|CC-PY-XXX>` |
| Fichero | `<path>` |
| Linea | `<N-M>` |
| Simbolo | `<symbol>` |
| Origin | `NEW` |
| InChangedLines | `yes` |
| InChangedSymbol | `yes` |
| Evidencia (hecho verificado) | `<evidence>` |
| Evidencia tecnica ampliada | `<context, metricas, snippet minimo, diff o conteos>` |
| Impacto | `<impact>` |
| Recomendacion | `<actionable-fix>` |
| Referencias | `<book/web refs or n/a>` |

---

## Hallazgos TOUCHED (obligatorio)

### FINDING-XX - <HIGH|MEDIUM|LOW>

| Campo | Valor |
|---|---|
| Severity | `<HIGH|MEDIUM|LOW>` |
| Rule | `<rule-id>` |
| Fichero | `<path>` |
| Linea | `<N-M>` |
| Simbolo | `<symbol>` |
| Origin | `TOUCHED` |
| InChangedLines | `<yes|no>` |
| InChangedSymbol | `yes` |
| Evidencia (hecho verificado) | `<evidence>` |
| Evidencia tecnica ampliada | `<context, metricas, snippet minimo, diff o conteos>` |
| Impacto | `<impact>` |
| Recomendacion | `<actionable-fix>` |
| Referencias | `<book/web refs or n/a>` |

---

## Hallazgos LEGACY (obligatorio)

### FINDING-XX - <HIGH|MEDIUM|LOW>

| Campo | Valor |
|---|---|
| Severity | `<HIGH|MEDIUM|LOW>` |
| Rule | `<rule-id>` |
| Fichero | `<path>` |
| Linea | `<N-M>` |
| Simbolo | `<symbol>` |
| Origin | `LEGACY` |
| InChangedLines | `no` |
| InChangedSymbol | `no` |
| Evidencia (hecho verificado) | `<evidence>` |
| Evidencia tecnica ampliada | `<context, metricas, snippet minimo, diff o conteos>` |
| Impacto | `<impact>` |
| Recomendacion | `<actionable-fix>` |
| Referencias | `<book/web refs or n/a>` |

---

## Quality Gate separado (obligatorio)

### Merge Gate (solo NEW + TOUCHED)

| Gate | Estado | Detalle |
|---|---|---|
| NEW HIGH | `<PASS|FAIL>` | `<detail>` |
| NEW MEDIUM | `<PASS|FAIL>` | `<detail>` |
| TOUCHED HIGH | `<PASS|FAIL>` | `<detail>` |
| TOUCHED LOW/MEDIUM | `<WARN|PASS|FAIL>` | `<detail>` |

**Veredicto Merge Gate:** `<PASS|FAIL>`

### Legacy Gate (solo LEGACY)

| Gate | Estado | Detalle |
|---|---|---|
| LEGACY HIGH | `<DEUDA|PASS>` | `<detail>` |

**Veredicto Legacy Gate:** `<no bloquea por si solo / bloquea por riesgo critico justificado>`

## Baseline legacy y excepciones aprobadas (obligatorio en runs)

| Finding ID | Severidad | Estado | Justificacion | Aprobador | Approval ID | Caduca | Baseline -> actual |
|---|---|---|---|---|---|---|---|
| `<F-id|n/a>` | `<HIGH|MEDIUM|n/a>` | `<legacy sin regresion|excepcion aprobada|n/a>` | `<justification|n/a>` | `<user|n/a>` | `<ap-id|n/a>` | `<timestamp|n/a>` | `<metricas base -> actual|n/a>` |

Los findings aceptados permanecen abiertos y visibles. No presentar una excepción como resolución ni omitirla del veredicto.

---

## Plan de remediacion priorizado (obligatorio)

| Prioridad | Hallazgo | Fichero | Esfuerzo estimado |
|---|---|---|---|
| P0 | `<finding>` | `<file>` | `<alto|medio|bajo>` |
| P1 | `<finding>` | `<file>` | `<alto|medio|bajo>` |
| P2 | `<finding>` | `<file>` | `<alto|medio|bajo>` |

---

## Decision final recomendada

- Estado de rama: `<MERGE|NO MERGE>`
- Condiciones de cierre: `<items>`
- Deuda LEGACY: `<issue/plan separado>`

---

## Trazabilidad

- Base de comparacion: `<base branch>`
- Regla de trazabilidad: cada finding debe mapear a evidencia verificable en diff/codigo.

---

*Plantilla oficial de salida para bk-clean-code-guardian. No inventar estructura alternativa. Si falta dato, indicar `n/a`.*