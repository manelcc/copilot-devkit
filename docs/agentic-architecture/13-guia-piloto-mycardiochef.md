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
Crea `.devkit/environments/dev.yaml` con `provider: gitlab|github`, el proyecto/repo y `token_ref` (nombre de la variable, nunca el valor). Abre `/Users/manelcc/Documents/APPS_ANDROID/mycardiochef` como workspace coordinador y selecciona `devkit-development-lifecycle-orchestrator`. No crees los ficheros manualmente: escribe “¿Qué US hay que hacer ahora?” y el agente detectará que faltan, te mostrará los repositorios hijos, te pedirá aprobación para crear `.devkit/project.yaml` y después te guiará, pregunta a pregunta, para crear `.devkit/environments/default.yaml` con GitLab, `token_env_file: .env.dev` y `token_ref: GITLAB_TOKEN` (sin pedir ni guardar el token). Después mostrará cuatro candidatas. Si la historia afecta a un solo repo, continúa en el hijo y crea la rama tras CONTEXT con `run branch`; si afecta a varios, permanece en el coordinador y sigue la sección 7.

## 2. Fase shadow (1.ª US)
- El ciclo legado sigue mandando; el runtime solo registra: `run checkpoint` tras cada fase.
- Al final: `devtools run metrics`, `run trace`, `run events`, y `devtools policy check --run-id <id>`.
- Anota: fases donde el runtime discrepó del ciclo legado y falsos bloqueos.

## 3. Fase runtime (2.ª US)
`devtools config set-mode runtime`. Flujo: INIT → DEV → QA → LEARN → INT con las skills `devkit-run-*`. Las decisiones humanas (aprobación del plan, LOW/smells, MR) siguen siendo manuales.

## 4. Qué medir
Tiempo por fase, ciclos de corrección, gates fallidos y su causa, bloqueos por política, reintentos de CI, % de escenarios de `devtools eval run` (debe ser 100 %).

## 5. Límites conocidos (no probados)
- Sin emulador, Xcode ni Gradle reales en las pruebas del devkit.
- Gates sin sandbox de SO; la aprobación interactiva del plan no se ha ejercitado con personas.
- Adaptadores GitLab y GitHub verificados con transportes simulados (GitLab también contra un proyecto real en Ola 2 para work items); Azure DevOps no existe.
- Retirar `legacy` exige 2 US reales completas en `runtime`: es el objetivo de este piloto.

## 6. Retorno atrás
`devtools config set-mode legacy` restaura el ciclo anterior. Limpieza de trazas: `devtools run prune --older-than-days 1 --apply` (solo runs terminados).

## 7. Una historia en varios repositorios

Este flujo es opt-in y comienza un **run nuevo** en el workspace coordinador. No transforma ni reescribe runs existentes: mantener US-FIX-01 pausada y, si se quiere trasladar una historia, crear y revalidar un plan en un run nuevo. Cada repositorio debe estar declarado en `repository.repos` del `.devkit/project.yaml` del coordinador, ser un Git distinto y tener la rama base local indicada con `--base`. Los comandos se ejecutan sin desplegar servicios; push y merge son acciones posteriores que requieren decisión humana.

Antes de probarlo, instala o actualiza el CLI desde una versión de DevKit que incluya esta funcionalidad y comprueba `devtools multirepo --help`. Sincroniza también los agentes y skills; `devtools sync` por sí solo no actualiza la instalación del CLI.

Ejemplo **ilustrativo** de configuración del coordinador; ajusta las rutas y casos a los repositorios reales:

```yaml
repository:
  role: coordinator
  repos:
    middleware: middleware
    ner-gliner: ../ner-gliner
qa:
  approved_frameworks:
    integration: pytest
  commands:
    - id: qa-middleware
      case_id: TC-AC-1
      repo_id: middleware
      argv: [python3, -m, pytest, tests/test_contract.py]
```

Configura en cada repositorio sus `baseline.commands` y los gates necesarios en su propio `.devkit/project.yaml`; los comandos se ejecutan en el worktree correspondiente. Añade un `qa.commands` por caso automático y usa el `repo_id` del repo donde debe ejecutarse.

1. Inicia en el coordinador, seleccionando solo los repositorios afectados:
   ```sh
   devtools run --project-dir <coordinador> start --us <id> --multi-repo \
     --repo <repo-1> --repo <repo-2> --base develop --json
   devtools run --project-dir <coordinador> repository list <run>
   ```
   El estado congela la ruta, identidad Git, rama base y SHA base por repositorio. `--base` es el valor por defecto; cada repo puede declarar otra rama local en `repository.base_branch`.
2. **Antes de `INIT.DISCOVER`**, solicita y obtiene una autorización distinta para cada rama. Repite para todos los repositorios, sustituyendo `<aprobacion>` por el id devuelto; `grant` solo registra la cita literal de un sí humano previo y `approve` requiere terminal interactivo:
   ```sh
   devtools run --project-dir <coordinador> repository request-branch <run> <repo-1> --branch feature/<nombre>
   devtools run --project-dir <coordinador> grant <run> <aprobacion> --user-message "<sí literal>"
   devtools run --project-dir <coordinador> repository create-branch <run> <repo-1> \
     --branch feature/<nombre> --approval-id <aprobacion>
   ```
   Se crea un worktree aislado sobre el SHA congelado, sin cambiar el checkout original. Las ramas protegidas se rechazan. No borres worktrees ni ramas para «arreglar» una interrupción; consulta `run status` y `repository list` y repite la operación pendiente con la misma autorización.
3. En los steps de INIT, ejecuta `devtools multirepo gate <run> <gate> --repo <id> --project-dir <coordinador>` para cada repositorio y adjunta `devtools multirepo aggregate <run> <gate> --project-dir <coordinador>` al checkpoint. Corresponden `project_inventory` a DISCOVER, `stack_detection` a STACK_DETECT, `capability_manifest` a CAPABILITIES, `baseline_report` a BASELINE y `project_context` a CONTEXT. Resuelve un stack ambiguo con `--resolve <módulo>=<perfil>` al ejecutar `stack_detection`. CONFIG y el work item se validan en el coordinador; CONTEXT también exige la evidencia independiente de la documentación configurada.
4. El plan aprobado debe indicar `repo_id` en cada `changes[]`. Enumera **todos** los archivos literales afectados en `changes[].files`; si hay `implementation_steps`, usa `files[]` cuando el paso cubra más de un archivo e incluye su `file` principal. La unión de las rutas de los pasos de cada cambio debe coincidir con `changes[].files`; todos los repositorios necesitan unidades. Conserva espacios y caracteres Unicode tal cual. Valida y solicita la aprobación del plan con los comandos habituales de `plan`; el hash cubre el plan completo.
5. En `DEV.PREPARE`, inicializa primero `devtools unit init <run> --plan <plan.json> --project-dir <coordinador>` y después ejecuta `devtools gate plan-current`. Implementa cada unidad en el `checkout` de su `repo_id` y marca `devtools unit set <run> <unidad> --status done --project-dir <coordinador>`. Un cambio posterior invalida su hash.
6. Ejecuta los gates exigidos por `run next` **en todos los repositorios**, por ejemplo:
   ```sh
   devtools multirepo gate <run> unit_tests --repo <repo-1> --project-dir <coordinador>
   devtools multirepo gate <run> unit_tests --repo <repo-2> --project-dir <coordinador>
   devtools multirepo aggregate <run> unit_tests --project-dir <coordinador>
   ```
   Repite para `scope`, `no_quality_relaxation`, `build`, `static_analysis`, `secrets_scan`, `clean_code` y `architecture`, y cualquier otro gate requerido. Las auditorías reciben `--findings <informe.json>` por repo; `multirepo decision` registra las decisiones de hallazgos de ese repo. Adjunta cada JSON agregado al `StepResult` correspondiente. Los tests `not_applicable` solo se omiten cuando la política congelada de ese repositorio lo declara; el agregado muestra los estados individuales.
7. QA usa `devtools qa tree-hash <run> --project-dir <coordinador>` como hash conjunto. Para `qa run-configured`, cada entrada de `qa.commands` del coordinador debe tener `repo_id`: el comando y sus informes se resuelven desde ese worktree. El informe y sus evidencias se invalidan si cambia cualquier repositorio. Al volver a DEV con `run rework`, se conserva una copia de QA en `qa-history/<hash>` antes de repetir las pruebas; el artefacto queda asociado al checkpoint de rework y su hash se verifica antes de avanzar.
8. LEARN es obligatorio. Para cada repo, ejecuta `devtools multirepo signals <run> --repo <id> --project-dir <coordinador>`, prepara candidatos y clasificación JSON separados (ambos pueden ser `[]`) y valida sus gates `knowledge_candidates` y `knowledge_classification` con `--input`. Valida luego `docs_synced` y `skill_validated` por repo. Tras cada gate usa `multirepo aggregate` y adjunta el JSON al checkpoint; `LEARN.READY` requiere aprobación para entrar en INT. La skill `devkit-run-learning` detalla los formatos y ubicaciones. Las docs locales deben estar planificadas e incluidas en el diff antes de QA; si un archivo planificado cambia después, usa `run rework` desde LEARN y repite unidades, gates y QA.
9. En INT, ejecuta `devtools multirepo commit`, `push`, `mr` y `ci` con `--repo <id>` para cada repo y, tras cada etapa, adjunta la evidencia de `devtools multirepo aggregate <run> commit_recorded|push_recorded|mr_recorded|ci_green`. Cada MR/PR usa el proveedor y entorno configurados en el repo correspondiente, y debe coincidir con su remoto. Para fusionar, usa `multirepo request-merge`, espera una aprobación humana **por repositorio** y ejecuta `multirepo merge --approval-id <id>`; agrega `merge_verified` cuando todas estén verificadas. Si la US procede de GitLab, mueve la US a TESTING con `devtools backlog testing` después de que se hayan fusionado todas.

**Límites actuales:** no se migran runs ni se adoptan áreas existentes. Cada repo necesita un stack detectable o una resolución explícita para sus módulos existentes; el bootstrap `--target-profile` de un repo vacío no está disponible en esta vía. En multirrepo, los desbloqueos de rutas protegidas, excepciones de seguridad/calidad HIGH/MEDIUM, atestaciones QA manuales, reparación automática de CI, instalación automática y promoción de skills no están disponibles; si son necesarios, bloquea y escala, no uses los comandos monorrepo para saltar las guardas. Los submódulos y tipos de archivo especiales no son compatibles con el hash. Los adaptadores remotos deben validarse con la configuración real antes de utilizarlos.
