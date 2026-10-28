# Overview: devkit-android-xml-conventions

```mermaid
flowchart LR
  Y[".devkit/project.yaml<br/>conventions.android.ui"] --> C["INIT: context build"]
  S[".github/skills/&lt;proyecto&gt;-android-conventions"] --> C
  C --> P["PLAN: convenciones aplicables"]
  P --> D["DEV: implementar layouts"]
  D --> G["gate conventions"]
  G -->|incumplimiento high/medium| D
  G -->|ok| N["DEV.READY"]
```

Las reglas verificables viven en `project.yaml` (protegido: el agente no puede relajarlas); la prosa y los
ejemplos, en la skill de proyecto.
