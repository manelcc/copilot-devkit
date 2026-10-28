---
name: devkit-android-xml-conventions
description: >
  Convenciones de UI para layouts XML en Android Legacy: ConstraintLayout como estructura por defecto y
  sustitución de vistas estándar por los widgets propios del proyecto, leídas de `conventions.android.ui`
  en `.devkit/project.yaml` y de la skill de proyecto referenciada.
triggers:
  - "layout xml android"
  - "convenciones ui android"
  - "constraintlayout en lugar de linearlayout"
  - "widget propio del proyecto textview"
  - "gate ui_conventions"
non_triggers:
  - "jetpack compose"
  - "ios o backend"
  - "patrones de arquitectura android (usar devkit-android-xml-java-patterns)"
---

# Android XML Conventions

## Purpose

Que el área DEV construya layouts XML según las reglas del equipo y del proyecto, y que esas reglas se
verifiquen con un gate en lugar de depender de la memoria del agente.

## When to use

- Se crea o modifica un `res/layout*/**/*.xml` en un proyecto Android Legacy.
- Se redacta el plan de una US que toca pantallas XML.
- Se configura una convención nueva de un proyecto (p. ej. `BKTextView` en lugar de `TextView`).

## When NOT to use

- UI en Jetpack Compose.
- Decisiones de arquitectura o patrones (usar `devkit-android-xml-java-patterns`).

## Inputs

- `.devkit/project.yaml` → `conventions.android.ui` (reglas verificables).
- Skill de proyecto `.github/skills/<skill>/SKILL.md` (motivos, ejemplos, excepciones), si `skill` está definido.

## Steps

1. INIT: `devtools context build` incluye `conventions` y la skill de proyecto en el contexto.
2. PLAN: lista en el plan las convenciones que aplican a cada cambio de layout.
3. DEV: construye con la estructura preferida:
   - raíz y contenedores en `ConstraintLayout`; filas horizontales con cadenas (`chain`) o `Barrier`/`Flow`, no con `LinearLayout`;
   - evita anidar contenedores; aplana con restricciones;
   - usa el sustituto de `widget_map` en cada vista afectada.
4. DEV.GATES: ejecuta `devtools gate conventions <run> --evidence`; es requisito de `DEV.GATES` cuando el proyecto declara `conventions.android.ui`. Un incumplimiento `high` o `medium` vuelve al bucle de corrección; una excepción se declara en `layout.allow_in` (rutas) o se decide como D.5.
5. Precedencia: política y seguridad, convenciones del proyecto, convenciones de plataforma (esta skill), skill oficial.

## Expected outputs

- Layouts que cumplen las reglas, o excepciones justificadas y registradas.
- `artifacts/gates/ui_conventions.json` con fichero, línea y regla de cada incumplimiento.

## Validation

- `devtools gate conventions` termina en 0 sobre el diff del run.
- Solo se revisan líneas añadidas: el código legacy no tocado no bloquea.

## Examples

Configuración en `.devkit/project.yaml`:

```yaml
conventions:
  android:
    ui:
      layout:
        preferred_root: androidx.constraintlayout.widget.ConstraintLayout
        discouraged: [LinearLayout, RelativeLayout]
        allow_in: ["**/item_*.xml"]
      widget_map:
        TextView: com.bankinter.architecture.dsl.utils.BKTextView
      severity: high            # high|medium bloquean; low solo informa
      skill: bankinter-android-conventions
```

Un `LinearLayout` horizontal con tres textos se reescribe como `ConstraintLayout` con los `BKTextView` encadenados
horizontalmente (`app:layout_constraintHorizontal_chainStyle="packed"`).
