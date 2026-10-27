# Clean Architecture Review - <scope-title>

| Campo | Valor |
|---|---|
| Rama | `<branch>` |
| Rama base | `<base-branch>` |
| Scope | `<working-tree|commits|paths>` |
| Fecha | `<YYYY-MM-DD>` |
| Lenguaje | `<Java|Kotlin|Swift|Python|TypeScript|Mixed>` |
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

## Estado de validacion de reglas (obligatorio)

| Campo | Valor |
|---|---|
| rules_status | `<ok|missing>` |
| missing_rules | `<lista o vacio>` |

---

## Resumen por origen (obligatorio)

| Origin | Count | BLOCKER | CRITICAL | HIGH | MEDIUM | LOW |
|---|---:|---:|---:|---:|---:|---:|
| NEW | `<N>` | `<N>` | `<N>` | `<N>` | `<N>` | `<N>` |
| TOUCHED | `<N>` | `<N>` | `<N>` | `<N>` | `<N>` | `<N>` |
| LEGACY | `<N>` | `<N>` | `<N>` | `<N>` | `<N>` | `<N>` |
| TOTAL | `<N>` | `<N>` | `<N>` | `<N>` | `<N>` | `<N>` |

---

## Resumen ejecutivo

| Severidad | Count | Areas afectadas |
|---|---:|---|
| BLOCKER | `<N>` | `<areas>` |
| CRITICAL | `<N>` | `<areas>` |
| HIGH | `<N>` | `<areas>` |
| MEDIUM | `<N>` | `<areas>` |
| LOW | `<N>` | `<areas>` |

---

## Hallazgos NEW (obligatorio)

### FINDING-XX - <BLOCKER|CRITICAL|HIGH|MEDIUM|LOW>

| Campo | Valor |
|---|---|
| Severity | `<BLOCKER|CRITICAL|HIGH|MEDIUM|LOW>` |
| Rule | `<RULE_ID>` |
| Fichero | `<path>` |
| Linea | `<N-M>` |
| Simbolo | `<symbol>` |
| Origin | `NEW` |
| InChangedLines | `yes` |
| InChangedSymbol | `yes` |
| Reference exists | `<true|false>` |
| References | `<book/web refs or n/a>` |
| Evidencia (hecho verificado) | `<evidence>` |
| Evidencia tecnica ampliada | `<context, metricas, snippet minimo, diff o conteos>` |
| Impacto | `<impact>` |
| Recomendacion | `<actionable-fix>` |

---

## Hallazgos TOUCHED (obligatorio)

### FINDING-XX - <BLOCKER|CRITICAL|HIGH|MEDIUM|LOW>

| Campo | Valor |
|---|---|
| Severity | `<BLOCKER|CRITICAL|HIGH|MEDIUM|LOW>` |
| Rule | `<RULE_ID>` |
| Fichero | `<path>` |
| Linea | `<N-M>` |
| Simbolo | `<symbol>` |
| Origin | `TOUCHED` |
| InChangedLines | `<yes|no>` |
| InChangedSymbol | `yes` |
| Reference exists | `<true|false>` |
| References | `<book/web refs or n/a>` |
| Evidencia (hecho verificado) | `<evidence>` |
| Evidencia tecnica ampliada | `<context, metricas, snippet minimo, diff o conteos>` |
| Impacto | `<impact>` |
| Recomendacion | `<actionable-fix>` |

---

## Hallazgos LEGACY (obligatorio)

### FINDING-XX - <BLOCKER|CRITICAL|HIGH|MEDIUM|LOW>

| Campo | Valor |
|---|---|
| Severity | `<BLOCKER|CRITICAL|HIGH|MEDIUM|LOW>` |
| Rule | `<RULE_ID>` |
| Fichero | `<path>` |
| Linea | `<N-M>` |
| Simbolo | `<symbol>` |
| Origin | `LEGACY` |
| InChangedLines | `no` |
| InChangedSymbol | `no` |
| Reference exists | `<true|false>` |
| References | `<book/web refs or n/a>` |
| Evidencia (hecho verificado) | `<evidence>` |
| Evidencia tecnica ampliada | `<context, metricas, snippet minimo, diff o conteos>` |
| Impacto | `<impact>` |
| Recomendacion | `<actionable-fix>` |

---

## Quality Gate separado (obligatorio)

### Merge Gate (solo NEW + TOUCHED)

| Gate | Estado | Detalle |
|---|---|---|
| NEW BLOCKER/CRITICAL | `<PASS|FAIL>` | `<detail>` |
| NEW HIGH | `<PASS|FAIL>` | `<detail>` |
| TOUCHED BLOCKER/CRITICAL | `<PASS|FAIL>` | `<detail>` |
| TOUCHED HIGH | `<PASS|FAIL>` | `<detail>` |
| TOUCHED MEDIUM/LOW | `<WARN|PASS|FAIL>` | `<detail>` |

**Veredicto Merge Gate:** `<PASS|FAIL>`

### Legacy Gate (solo LEGACY)

| Gate | Estado | Detalle |
|---|---|---|
| LEGACY BLOCKER/CRITICAL/HIGH | `<DEUDA|PASS>` | `<detail>` |

**Veredicto Legacy Gate:** `<no bloquea por si solo / bloquea por riesgo critico justificado>`

## Baseline legacy y excepciones aprobadas (obligatorio en runs)

| Finding ID | Severidad | Estado | Justificacion | Aprobador | Approval ID | Caduca | Baseline -> actual |
|---|---|---|---|---|---|---|---|
| `<F-id|n/a>` | `<HIGH|MEDIUM|n/a>` | `<legacy sin regresion|excepcion aprobada|n/a>` | `<justification|n/a>` | `<user|n/a>` | `<ap-id|n/a>` | `<timestamp|n/a>` | `<metricas base -> actual|n/a>` |

Los findings aceptados permanecen abiertos y visibles. No presentar una excepción como resolución ni omitirla del veredicto.

---

## Quick wins

- `<item 1>`
- `<item 2>`
- `<item 3>`

---

## Plan de remediacion priorizado (obligatorio)

| Prioridad | Hallazgo | Fichero | Esfuerzo estimado |
|---|---|---|---|
| P0 | `<finding>` | `<file>` | `<alto|medio|bajo>` |
| P1 | `<finding>` | `<file>` | `<alto|medio|bajo>` |
| P2 | `<finding>` | `<file>` | `<alto|medio|bajo>` |

---

## Riesgos abiertos

- `<risk 1>`
- `<risk 2>`

---

## Decision final recomendada

- Estado de rama: `<MERGE|NO MERGE>`
- Condiciones de cierre: `<items>`
- Deuda LEGACY: `<issue/plan separado>`

---

*Plantilla oficial de salida para bk-clean-architecture-quality. No inventar estructura alternativa. Si falta dato, indicar `n/a`.*