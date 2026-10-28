# 17 — Convenciones de UI por proyecto (Android Legacy)

Cómo hacer que el agente construya layouts XML según las reglas de un proyecto (por ejemplo, `ConstraintLayout` en lugar de `LinearLayout` y `BKTextView` en lugar de `TextView` en Bankinter) y que se verifiquen con un gate.

## 1. Cómo funciona

| Pieza | Dónde | Función |
|---|---|---|
| `conventions.android.ui` | `.devkit/project.yaml` | Reglas verificables por máquina |
| Skill de proyecto | `.github/skills/<skill>/SKILL.md` | Motivos, ejemplos y excepciones para el agente |
| Skill de plataforma | `devkit-android-xml-conventions` (`devtools sync`) | Reglas comunes a todo Android Legacy |
| Gate `ui_conventions` | `devtools gate conventions` | Revisa las líneas añadidas de `res/layout*/**.xml` |

Con `conventions.android.ui` presente:
- `devtools context build` incluye las reglas y la skill de proyecto en el contexto de INIT.
- `ui_conventions` pasa a ser requisito de `DEV.GATES`: el run no avanza a `DEV.READY` sin evidencia aprobada de ese gate.
- Un incumplimiento `high` o `medium` bloquea; `low` solo informa.

Sin la sección, nada cambia para el proyecto.

## 2. Pasos de adopción

1. **CLI actualizado:** `pip install -e <DEVKIT>/cli-tools` y comprueba que `devtools gate --help` lista `conventions`.
2. **Sincronizar:** `devtools sync --dry-run` y después `devtools sync` para traer la skill `devkit-android-xml-conventions`.
3. **Declarar las reglas** en `.devkit/project.yaml` (ver §3).
4. **Crear la skill de proyecto** en `.github/skills/<skill>/` (ver §4) con el mismo nombre que `skill:`.
5. **Verificar:**
   ```bash
   devtools context build --project-dir .          # aparecen "conventions" y la skill en sources
   devtools gate conventions <run-id> --project-dir .
   ```
6. **Commit:** `project.yaml` y la skill se versionan. El agente no puede editar `project.yaml` sin aprobación (ruta protegida).

## 3. Esquema

```yaml
conventions:
  android:
    ui:
      layout:
        preferred_root: androidx.constraintlayout.widget.ConstraintLayout
        discouraged: [LinearLayout, RelativeLayout, FrameLayout]
        allow_in: ["**/item_*.xml"]       # excepciones por ruta (glob)
      widget_map:                         # vista estándar: sustituto del proyecto
        TextView: com.bankinter.architecture.dsl.utils.BKTextView
      severity: high                      # high|medium bloquean; low solo informa
      skill: bankinter-android-conventions
```

| Clave | Obligatoria | Notas |
|---|---|---|
| `layout.preferred_root` | No | Solo se usa en el mensaje de sugerencia |
| `layout.discouraged` | No | Etiquetas XML que no deben aparecer en líneas añadidas |
| `layout.allow_in` | No | Globs de rutas exentas |
| `widget_map` | No | `Vista: Sustituto`; la vista original se marca como incumplimiento |
| `severity` | No (`high`) | `high`, `medium` o `low` |
| `skill` | No | Slug kebab-case de la skill de proyecto |

Una configuración inválida (tipos o severidad desconocida) falla al cargar `project.yaml` con un mensaje accionable.

## 4. Skill de proyecto (plantilla)

`.github/skills/<skill>/SKILL.md`, con `references/overview.md` que incluya un diagrama Mermaid (lo exige `devkit-validate-skill.sh`):

```markdown
---
name: bankinter-android-conventions
description: Convenciones de UI XML del proyecto Bankinter Android.
triggers:
  - "layout xml bankinter"
  - "BKTextView"
non_triggers:
  - "compose"
---

# Convenciones Android Bankinter

## Purpose
## When to use
## When NOT to use
## Inputs
## Steps
1. Estructura con ConstraintLayout; filas horizontales con chains/Barrier, no LinearLayout.
2. Usa BKTextView (com.bankinter.architecture.dsl.utils) en lugar de TextView.
## Expected outputs
## Validation
`devtools gate conventions` sin incumplimientos.
## Examples
Antes: LinearLayout horizontal con tres textos. Después: ConstraintLayout con tres BKTextView encadenados.
```

Incluye el ejemplo real del equipo (antes y después) y las excepciones conocidas.

## 5. Excepciones y límites

- Una excepción puntual se añade a `layout.allow_in` (cambio en `project.yaml`, con aprobación) o se registra como decisión D.5.
- Solo se revisan las líneas añadidas: el código legacy sin tocar no bloquea.
- El gate detecta etiquetas literales (`<LinearLayout`, `<TextView`); no resuelve estilos ni `<include>`.
- No sustituye la revisión de calidad (`clean_code`, `architecture`); la complementa.

## 6. Mantenimiento

Si una corrección se repite en revisiones, LEARN puede proponer ampliar las reglas o la skill (`promote_skill`, con aprobación humana).
