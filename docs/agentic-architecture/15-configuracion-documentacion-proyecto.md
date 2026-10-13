# Configuración de la documentación del proyecto

El runtime debe conocer una fuente documental oficial para leer contexto antes de planificar y consultar
contratos y convenciones durante la implementación. Esta información se configura en
`.devkit/project.yaml`, bajo `documentation`.

## Repositorio documental

`location` es una ruta relativa al workspace donde está el `project.yaml`. Si la documentación vive en
otro repositorio del coordinador, declara primero el repositorio en `repository.repos`.

```yaml
repository:
  role: coordinator
  repos:
    service-api: services/service-api
    product-docs: product-docs

documentation:
  source: repository
  location: product-docs
  index: README.md
  required: true
```

Para documentación dentro del mismo repositorio, configura, por ejemplo, `location: docs`.

## Wiki disponible en local

Una wiki GitLab también es un repositorio Git independiente. Si ya la tienes clonada dentro del workspace,
configúrala como `repository`: `location` apunta a la carpeta local y `index` al fichero de entrada que
existe realmente en ese checkout. Por ejemplo, si has clonado la wiki en `product-wiki/`:

```yaml
repository:
  role: coordinator
  repos:
    service-api: services/service-api
    product-wiki: product-wiki

documentation:
  source: repository
  location: product-wiki
  index: home.md
  required: true
```

Si el repo consumidor ya es el workspace raíz y la wiki está clonada dentro de `docs/wiki/`, puedes usar
`location: docs/wiki` sin añadirla al mapa de repositorios. En ambos casos usa el nombre exacto del fichero
índice; algunas wikis usan `home.md`, otras `Home.md` o un índice propio.

## Wiki alojada en GitLab

Para una wiki de un proyecto GitLab, se puede registrar su URL de navegación y el nombre de la página inicial:

```yaml
documentation:
  source: wiki
  location: https://gitlab.example.com/group/project/-/wikis/home
  index: home
  required: true
```

Sustituye host, grupo/subgrupos y proyecto por los reales. La URL debe ser HTTP(S) y no debe incluir
credenciales. Usa el mecanismo de autenticación aprobado por el proyecto; no guardes tokens o contraseñas
en `project.yaml`.

Si quieres que los agentes lean la wiki desde disco, clónala junto al proyecto (el remoto Git de una wiki
GitLab suele tener la forma `https://gitlab.example.com/group/project.wiki.git`) y usa el ejemplo de
**Wiki disponible en local**. Para el clone, usa el credential helper/SSH ya aprobado; nunca incrustes
tokens en comandos persistidos, scripts o URLs versionadas.

## Límite actual del runtime

La configuración valida y conserva la ruta o URL, y las instrucciones de los agentes les piden consultar
esa fuente. **No implementa todavía un cliente que descargue automáticamente páginas de wiki remotas ni
una autenticación GitLab para hacerlo.** Para una wiki remota privada, la persona/agente debe poder abrirla
con un mecanismo ya disponible y aprobado; si no, clona el repositorio wiki localmente. La evidencia
`documentation_context` registra la consulta declarada por el agente, no verifica automáticamente el
contenido remoto.

## Contrato de lectura y actualización

- `source`: `repository` o `wiki`.
- `location`: ruta relativa al workspace para `repository`; URL HTTP(S) de navegación para `wiki`.
- `index`: fichero/página de entrada; el agente parte de ahí y sigue solo referencias relevantes para la US.
- `required`: por defecto `true`. Si la fuente es obligatoria y no está disponible, INIT se bloquea y pide
  resolución; no sustituye esa fuente por suposiciones.
- INIT lee el índice y las referencias relevantes antes de cerrar alcance y plan.
- DEV consulta la misma fuente antes de implementar e incluye en el plan los cambios documentales derivados
  de cambios de API, configuración, contratos o uso.
- Los agentes no editan una wiki ni un repositorio documental separado sin autorización expresa.
