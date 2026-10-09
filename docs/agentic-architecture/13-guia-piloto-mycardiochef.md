# Guía del piloto — mycardiochef

Objetivo: probar la plataforma en una US real sin riesgo, empezando en `shadow` y pasando a `runtime` solo si va bien.

## 0. Antes de empezar
- La ruta indicada (`.../onedrive-IA/mycardiochef`) contiene `code-review/` y `db-ingredients/`, no un repo de aplicación: `devtools stack detect` devolvió 0 módulos y 0 perfiles. **Confirma la ruta del repositorio real** y que es un repo git con `develop`.
- Prerrequisitos: Python 3.11+, `devtools` instalado (`cli-tools/`), token del proveedor exportado como variable de entorno (nunca en ficheros versionados).
- Perfiles soportados hoy: android-compose, android-legacy, ios-swiftui, ios-uikit, python, backend kotlin/spring, kmp, cmp. Si mycardiochef usa otro stack, `stack detect` lo dirá y habrá que añadir un perfil.

## 1. Preparación (solo lectura sobre el código)
```
devtools sync
devtools stack detect --project-dir <repo> --json      # debe dar ≥1 perfil
devtools config migrate --project-dir <repo>            # dry-run: muestra project.yaml propuesto
devtools config migrate --project-dir <repo> --write
devtools config init --write --project-dir <repo>
devtools config set-mode runtime --project-dir <repo>
devtools repo audit                                     # en copilot-devkit: 0 hallazgos
```
Crea `.devkit/environments/dev.yaml` con `provider: gitlab|github`, el proyecto/repo y `token_ref` (nombre de la variable, nunca el valor). Abre `/Users/manelcc/Documents/APPS_ANDROID/mycardiochef` como workspace coordinador y selecciona `devkit-development-lifecycle-orchestrator`. No crees los ficheros manualmente: escribe “¿Qué US hay que hacer ahora?” y el agente detectará que faltan, te mostrará los repositorios hijos, te pedirá aprobación para crear `.devkit/project.yaml` y después te guiará, pregunta a pregunta, para crear `.devkit/environments/default.yaml` con GitLab, `token_env_file: .env.dev` y `token_ref: GITLAB_TOKEN` (sin pedir ni guardar el token). Solo después mostrará cuatro candidatas, resolverá el repo hijo (`ner-gliner`, `middleware`, etc.) y continuará allí. La rama `feature/…` se crea en el repo hijo tras CONTEXT con `run branch`.

## 2. Fase shadow (1.ª US)
- El ciclo legado sigue mandando; el runtime solo registra: `run checkpoint` tras cada fase.
- Al final: `devtools run metrics`, `run trace`, `run events`, y `devtools policy check --run-id <id>`.
- Anota: fases donde el runtime discrepó del ciclo legado y falsos bloqueos.

## 3. Fase runtime (2.ª US)
`devtools config set-mode runtime`. Flujo: INIT → DEV → INT → QA con las skills `devkit-run-*`. Las decisiones humanas (aprobación del plan, LOW/smells, MR) siguen siendo manuales.

## 4. Qué medir
Tiempo por fase, ciclos de corrección, gates fallidos y su causa, bloqueos por política, reintentos de CI, % de escenarios de `devtools eval run` (debe ser 100 %).

## 5. Límites conocidos (no probados)
- Sin emulador, Xcode ni Gradle reales en las pruebas del devkit.
- Gates sin sandbox de SO; la aprobación interactiva del plan no se ha ejercitado con personas.
- Adaptadores GitLab y GitHub verificados con transportes simulados (GitLab también contra un proyecto real en Ola 2 para work items); Azure DevOps no existe.
- Retirar `legacy` exige 2 US reales completas en `runtime`: es el objetivo de este piloto.

## 6. Retorno atrás
`devtools config set-mode legacy` restaura el ciclo anterior. Limpieza de trazas: `devtools run prune --older-than-days 1 --apply` (solo runs terminados).
