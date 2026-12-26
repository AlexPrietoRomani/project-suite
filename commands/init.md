---
description: Arranca un proyecto spec-driven: entrevista de diseno, genera docs/ desde plantillas en el idioma elegido, escribe CLAUDE.md/AGENTS.md de reglas y arma .gitignore.
argument-hint: [nombre o idea del proyecto]
allowed-tools: Skill Read Grep Glob Write Edit AskUserQuestion Bash(git *) Bash(mkdir *) Bash(echo *) Bash(python *)
---

# init — Scaffold de proyecto spec-driven

Arranca un proyecto nuevo bajo la disciplina spec-driven: primero se especifica y planifica en documentos, luego se construye. Este comando NO escribe código de features; solo produce el scaffolding (estructura `docs/`, reglas de operación y `.gitignore`). La idea o el nombre del proyecto llega en `$ARGUMENTS`.

## Flujo

Ejecuta estos pasos en orden. Cada paso que delega en una skill usa el tool `Skill`; los documentos que producen esas skills siguen las plantillas de `templates/` y viven en las rutas canónicas de `docs/`.

> **Bootstrapping mecánico determinista (`scripts/scaffold_project.py`):**
> Tras confirmar las opciones del paso 1, el bootstrapping físico completo de directorios, plantillas iniciales, visores HTML compañeros (`architecture.html`, `diseno_db.html`), `CLAUDE.md`/`AGENTS.md`, `.project-suite/mode` y `.gitignore` puede ejecutarse determinísticamente en un único paso con:
> ```bash
> python scripts/scaffold_project.py --target . --name "<PROJECT_NAME>" --lang "<DOC_LANG>" --rules "<both|claude|agents>" --version-work "<VERSION_WORK>" --author-name "<AUTHOR_NAME>" --author-email "<AUTHOR_EMAIL>" --coauthor-policy "<COAUTHOR_POLICY>" --visibility "<private|public>" --agent "<claude|codex|antigravity|opencode>" --orchestration "<auto|single-agent|multi-agent-orca|multi-agent-bridge>"
> ```
> Esto crea toda la estructura en milisegundos con sincronía total de índices y visores, permitiendo que las skills de los siguientes pasos trabajen directamente refinando el contenido sobre documentos ya instanciados.

> **Repo que ya existe y solo quiere el recordatorio y los gates:** no hace falta el scaffolding. `python scripts/doctor.py --activar` crea `.project-suite/mode` (en `relajado`, u otro modo que indiques) y lo ignora localmente, sin generar documentos. Sin `--activar`, `python scripts/doctor.py` solo diagnostica.

1. **Confirmar idioma y archivos de reglas (AskUserQuestion).**
   - Idioma de la documentación: proponer como default el valor de `userConfig.default_doc_language` del plugin (`es` | `en`). Todos los docs de `docs/` se generarán en ese idioma. Guardar la elección como `DOC_LANG`.
   - Archivos de reglas a generar: `CLAUDE.md`, `AGENTS.md`, o ambos. **Default sugerido según la herramienta actual:** "solo CLAUDE.md" si trabajas en Claude Code; "solo AGENTS.md" en Antigravity, Codex u OpenCode. Tú sabes en qué arnés corres: no lo deduzcas de variables de entorno. La pregunta se hace siempre igual (nunca se asume sin preguntar); esto solo cambia qué opción viene preseleccionada. El usuario puede elegir "ambos" en cualquier caso.
   - **Autoría (docs + commits):** determina el autor por defecto desde la identidad git del repo (`git config user.name` / `git config user.email`; si el repo está conectado a GitHub, es ese usuario, y ese mismo va como autor). Si es repo local sin identidad —o el usuario quiere otra—, **pregúntala** (nombre + email). Guarda `AUTHOR_NAME` / `AUTHOR_EMAIL`; se usan para los commits y para el campo `author:` de la documentación. Aplica igual a repos `fork`/`clone`/iniciales.
   - **Coautoría LLM:** por defecto **activada con el modelo activo** (los commits llevan `Co-Authored-By: <Modelo> <<email>>`). Pregunta al usuario si desea mantener la coautoría del LLM o desactivarla. Si no indica lo contrario, se activa por defecto detectando el modelo/proveedor activo (ej. `Claude <noreply@anthropic.com>`, `Gemini <noreply@google.com>`, `ChatGPT <noreply@openai.com>`, `DeepSeek <noreply@deepseek.com>`, `Qwen <noreply@alibabacloud.com>`, `Kimi <noreply@moonshot.cn>`, o `AI Assistant <noreply@assistant.ai>`); guarda la decisión como `COAUTHOR_POLICY` (default: `active_model`, o `none` si el usuario pide desactivarla).
   - **Topología de orquestación y visibilidad del repo (`ORCHESTRATION_CONFIG`):** detecta si el repo es privado o público (`gh repo view --json isPrivate`) o pregúntalo:
     - En **repos privados (`private`)**, el default es `single-agent` (los 3 niveles `Orquestador -> Especialista -> Ejecutor` corren dentro del mismo agente de código sin exponer contexto a herramientas externas).
     - En **repos públicos (`public`)**, si se detecta Orca activo (`ORCA_PANE_KEY`), el default es `multi-agent-orca` (permitiendo combinar el Orquestador con especialistas de OpenCode v2 / Codex / Claude); de lo contrario `single-agent` o `multi-agent-bridge`.
     - Registra el preset de modelos de 3 niveles según el agente (`claude`: `opus -> sonnet -> haiku`; `codex`: `sol -> terra -> luna`; `antigravity`: `neon -> helium -> flash`; `opencode`: según proveedor o `model`/`small_model`) en `.project-suite/orchestration.json`.
   - **Versionado de archivos de trabajo:** default = `userConfig.version_working_files` (`no`). Con `no`, los archivos de trabajo (`docs/task/`, `docs/plan/`, `docs/logs/`, `CLAUDE.md`, `AGENTS.md`) van a `.gitignore` y quedan locales; con `yes` se versionan. Guardar como `VERSION_WORK`.
   - **Configuración de gobernanza (`.project-suite/config.json`):** opcionalmente registra `pythonBin` (ruta explícita al binario Python si `python` apunta a un stub), `boardTool` (`scripts/tablero.py`), `baseBranch` (ej. `main`) y `protectedBranches` (por defecto `["main", "master", "integracion", "develop"]`) para que `verificar-dod`, `semantic-commit` y `pull-request` operen de forma determinista.
   - **Ejecutor externo opt-in (`executorExterno`, default `null`):** `.project-suite/config.json` soporta el bloque `{"executorExterno": {"cli": "agy", "modelo": "gemini-4-flash", "ruta": "C:/ruta/absoluta/agy.exe", "vigenteHasta": "YYYY-MM-DD"}}` para que un CLI externo ocupe el rol **N3** (por defecto `null` = desactivado; exige `ruta` absoluta y `vigenteHasta` `YYYY-MM-DD` no vencida) **solo para trabajo sin datos sensibles** (sin bases reales, `.env`, credenciales ni cifras de negocio). Los presets explícitos son Antigravity (`agy -p --model ...` / `invoke_subagent` `pro|flash|flash_lite`, con `EnableSubagentTools` donde aplique) y Orca (`--model` al despachar workers, distinguiendo worker N2 de Especialista vs. worker N3 Ejecutor); sin bloque vigente rige la topología elegida arriba.
   - **UI SDK opt-in (`--ui-sdk`, default `no`):** si el proyecto tiene Frontend/UI (o el usuario lo pide), pregunta si desea `@ui-sdk` (`ui-sdk.dev`, `0.1.0-beta`) para primitivas *headless* complejas o *Agent Bridge* (`createAgent` + WebMCP `document.modelContext`). Es una alternativa **opt-in** a `shadcn/ui`/Radix y **no reemplaza** Playwright (`npx playwright test`) para E2E de navegador real. Al confirmarlo, `scaffold_project.py --ui-sdk` persiste `"uiSdk": true` en `.project-suite/config.json`.
   - **Bloque `hooks` configurable (`.project-suite/config.json`):** permite ajustar `protectSpecs` (protege las specs aprobadas tras planificar), `postEditLint` (lint rápido tras editar) y `stopGate` (`off` | `warn` | `block`, gate de cierre). Defaults: `{"protectSpecs": true, "postEditLint": true, "stopGate": "warn"}`; los consumen los hooks híbridos tri-harness en Claude Code, Antigravity y OpenCode.
   - **Detección de instalaciones duplicadas:** si en el entorno existen instalaciones múltiples del plugin (ej. paquete global instalado junto con copias locales en `.agents/` o `.opencode/` dentro del mismo repo), advierte al usuario del posible aviso de ID duplicado para evitar cargas redundantes o desfasadas.
   - Si `$ARGUMENTS` trae nombre/idea, úsalo como `PROJECT_NAME` provisional; si viene vacío, pregúntalo aquí.

2. **Especificar (skill `especificar`).**
   Invocar la skill `especificar`, que corre la entrevista de diseño tipo brainstorming (una pregunta a la vez, gate de aprobación antes de escribir) y produce los tres documentos base en `DOC_LANG` junto con sus visores HTML interactivos compañeros:
   - `docs/description_proyecto.md` (desde `templates/plantilla_description_proyecto.md`)
   - `docs/architecture/architecture.md` (desde `templates/plantilla_architecture.md`) y su visor compañero `docs/architecture/architecture.html` (`python scripts/render_arch_html.py`)
   - `docs/db/diseno_db.md` (desde `templates/plantilla_db.md`) y su visor compañero `docs/db/diseno_db.html` (`python scripts/render_db_html.py`)
   - Opcional: `docs/index.html`, un solo visor con todos los `.md` de `docs/` (`python scripts/render_docs.py`). Pesa más de 2 MB: añádelo a `.gitignore` y que cada equipo lo genere.
   Registrar de aquí el **tipo de proyecto** detectado (app web/UI, API, ETL/scripts, librería, etc.), que se necesita en los pasos 4 y 7.

3. **Planificar (skill `planificar`).**
   Invocar la skill `planificar`, que lee los tres docs anteriores y deriva:
   - `docs/plan/plan_maestro.md` (desde `templates/plantilla_plan.md`): Fases → Sub fases → Tareas con tests obligatorios y Definition of Done.
   - `docs/task/tareas.md` (desde `templates/plantilla_tareas.md`): la **portada** del tablero —convenciones, fuentes de contexto y el par de marcadores `<!-- indice-tareas:inicio -->` / `<!-- indice-tareas:fin -->` donde va el índice—, más `docs/task/fases/` vacío: las Fases se escriben una por archivo ahí, nunca dentro de `tareas.md`.

4. **Ejecución.**
   - Invocar la skill `ejecucion`, que escribe `docs/ejecucion.md` (desde `templates/plantilla_ejecucion.md`) dejando solo los bloques de tipo de proyecto que apliquen según lo detectado en el paso 2.
   - No se crea `docs/logs/log.md`: los incidentes van a la memoria global con la skill `bitacora`.

5. **Escribir reglas de operación + fijar autoría (CLAUDE.md / AGENTS.md) + modo inicial.**
   Lee `templates/generated/rules-body.tmpl.md` y reemplaza en su contenido `{{PROJECT_NAME}}`→`PROJECT_NAME`, `{{DOC_LANG}}`→`DOC_LANG`, `{{AUTHOR_NAME}}`→`AUTHOR_NAME`, `{{AUTHOR_EMAIL}}`→`AUTHOR_EMAIL`, `{{COAUTHOR_POLICY}}`→`COAUTHOR_POLICY`. Este es el cuerpo COMPLETO de reglas — ambos archivos lo llevan íntegro, ninguno es un puntero al otro:
   - `CLAUDE.md`: escribe `# PROJECT_NAME — Agent operating rules (Claude Code)`, luego `> Spec-driven project. Docs are the source of truth. Doc language: DOC_LANG.`, luego una línea en blanco, luego el cuerpo sustituido.
   - `AGENTS.md`: igual, pero el título es `# PROJECT_NAME — Agent operating rules (opencode / AGENTS.md standard)`.
   Si el usuario pidió solo uno, escribe únicamente ese, con el cuerpo completo igual (nunca un puntero al que no existe).
   Aplica la identidad al repo: `git config user.name "AUTHOR_NAME"` y `git config user.email "AUTHOR_EMAIL"`. La autoría queda persistida en el/los archivo(s) de reglas para no re-preguntar en sesiones futuras.
   Crea `.project-suite/mode` con el contenido `estricto` (modo por defecto) — esto también sirve como marca de que el repo adoptó project-suite, para el hook de recordatorio ambiental (`/project-suite:modo` cambia esto luego).

6. **`.gitignore` (según `VERSION_WORK`).**
   Siempre añade los ignores estándar por lenguaje del stack detectado (Python: `__pycache__/`, `.venv/`, `*.pyc`; Node/TS/Astro: `node_modules/`, `.next/`, `.expo/`, `dist/`; R: `.Rhistory`, `.RData`) y `.env`.
   - **Cero exposición de secretos al contexto (regla `klav`):** los agentes nunca leen ni imprimen `.env` real ni llaves/tokens en prompts o salidas; documenta las variables en `.env.example` y usa inyección externa vía `klav` o gestor de secretos.
   - **Archivos de trabajo** = `docs/task/`, `docs/plan/`, `docs/logs/`, `CLAUDE.md`, `AGENTS.md`, `.project-suite/`. La **spec compartible** (`docs/description_proyecto.md`, `docs/architecture/`, `docs/db/`, `docs/ejecucion.md`) NUNCA se ignora.
   - Si `VERSION_WORK` = `no` (por defecto): añade los archivos de trabajo a `.gitignore` (quedan locales, no se commitean nunca).
   - Si `VERSION_WORK` = `yes`: no los ignora (se versionan).
   - Si el repo ya tenía esos archivos trackeados y pasan a ignorados, retíralos del índice con `git rm --cached` (sin borrarlos del disco).

7. **MCP por proyecto (opt-in y bajo demanda, nunca global).**
   - **Regla CLI/Script primero (Code Mode):** prefiere siempre CLIs y scripts locales (`node scripts/browser_check.mjs`, `python scripts/suite.py`, `python scripts/tablero.py`) antes que cargar decenas de herramientas MCP en el contexto de cada turno. Agrega un MCP **solo cuando aporte estado persistente**. `@playwright/mcp` añade ~5.082 tokens de schema por sesión; para inspección de navegador usa bajo demanda el inspector CDP 0-deps `node scripts/browser_check.mjs` (o `python scripts/suite.py browser`). `npx agent-browser` queda como opción para diff visual por píxeles; `npx playwright test` se usa solo si el proyecto ya mantiene sus propias suites E2E.
   - **Grafo y memoria del propio plugin:** la memoria estructural y episódica la resuelve el propio plugin, CLI primero — `python scripts/suite.py graph ...` (grafo de código de `scripts/code_graph.py`) y `python scripts/suite.py memory ...` (memoria de `scripts/memory_store.py`), con **0 MB RAM residentes y 0 tokens fijos por turno** (el proceso arranca, consulta y muere). Para repos existentes con `docs/logs/log.md`, impórtalo con `python scripts/suite.py memory migrate --scope global` (sin `--archive`) y revisa `unrecognized`; el archivo queda como historial de solo lectura. Quedan como utilidades complementarias `python scripts/suite.py map --ext py,ts --max-files 100` (mapa compacto, cero tokens por turno) y `rg` para búsquedas literales. Engram es opcional: no hace falta ningún servidor externo de grafo o memoria.
   - **MCP ligero propio opt-in (`project-suite-ctx`):** si el usuario quiere el motor unificado como MCP, declara el server `project-suite-ctx` → `python <carpeta del plugin>/scripts/project_suite_mcp.py --root .` (ruta absoluta: el script vive en el plugin, no en el repo nuevo) (4 tools con *progressive disclosure*: consultar el grafo de código y la memoria solo cuando se pide), con `"x-project-suite": {"startup": "off"}`, que lo deja apagado en opencode; Claude Code ignora esa clave y lo arranca en cada sesión: dilo antes de activarlo. La ruta es de esta máquina: no versiones ese `.mcp.json` y rehazla si cambia la carpeta del plugin. Para web/UI, usa el inspector CDP bajo demanda; conserva MCP solo para estado persistente.
   - **App web/UI** (tipo del paso 2): documenta `node scripts/browser_check.mjs` para inspección/flujo; `npx playwright test` solo aplica si el proyecto ya mantiene suites E2E propias.
   - **Verificar el runner de cada server antes de escribirlo** (`python --version`): `python` para `project-suite-ctx`. Si falta el runner, informar y **omitir ese server** sin abortar el resto del scaffold.
   - **Bajo demanda (`startup: "off"`) y carga perezosa:** para evitar que MCPs arranquen procesos o inflen el prompt al inicio, configura por defecto `"x-project-suite": {"startup": "off"}` en `.mcp.json` (lo que genera `"enabled": false` en `opencode.json` para activarlos solo bajo demanda). En harnesses compatibles (Claude Code / Tool Search), habilita la carga perezosa (*lazy loading / Tool Search*) de herramientas MCP. Para auditar y ahorrar tokens de MCPs configurados en el equipo, usa `python scripts/suite.py mcp-audit` y conmuta servidores por demanda con `agy mcp disable <nombre>` / `agy mcp enable <nombre>`.
   Escribir solo los servers elegidos **y con runner presente** en `.mcp.json` (Claude Code), sin servidor de navegador MCP:
   ```json
   {"mcpServers":{
     "project-suite-ctx":{"type":"stdio","command":"python","args":["<carpeta del plugin>/scripts/project_suite_mcp.py","--root","."],"x-project-suite":{"startup":"off"}}
   }}
   ```
   Si se generó `AGENTS.md` (opencode), escribir los mismos servers en el bloque `mcp` de `opencode.json` con `"enabled": false` por defecto (`{"type":"local","command":[...],"enabled":false}`) para activación bajo demanda.
   Si no se eligió ningún server (o ninguno tiene runner), **no** crear `.mcp.json` ni bloque `mcp`.

8. **Git inicial (opcional).**
   Ofrecer `git init` en el repo destino y, tras confirmación, dejar el primer commit vía la skill `semantic-commit` (nunca hacer push).

## Reglas / Salida

- **Regla dura:** `init` NO escribe código de features ni lógica de aplicación. Solo produce scaffolding: estructura `docs/`, `CLAUDE.md`/`AGENTS.md`, `.gitignore` y, cuando el usuario elige servers, `.mcp.json`/`opencode.json`.
- Todos los documentos de `docs/` se generan en `DOC_LANG`; las etiquetas, nombres de tools y rutas se mantienen en inglés/tal cual.
- Ninguna sección de los docs generados queda en blanco: las skills delegadas borran las secciones opcionales de las plantillas que no apliquen (regla de las plantillas).
- **Salida esperada** al terminar: `docs/description_proyecto.md`, `docs/architecture/architecture.md` (+ `docs/architecture/architecture.html`), `docs/db/diseno_db.md` (+ `docs/db/diseno_db.html`), `docs/plan/plan_maestro.md`, `docs/task/tareas.md` + `docs/task/fases/`, `docs/ejecucion.md`, más `CLAUDE.md`/`AGENTS.md` (según elección, cada uno con el cuerpo completo de reglas), `.project-suite/mode` (modo `estricto` por defecto), `.project-suite/orchestration.json` (topología y modelos de 3 niveles), `.gitignore` actualizado y `.mcp.json` (solo con los servers MCP elegidos en el paso 7). Sugerir continuar con `/project-suite:construir` para empezar a implementar el plan, y mencionar que `/project-suite:modo` cambia la intensidad del recordatorio ambiental en cualquier momento.
