# Arquitectura — project-suite (v1.21.2)

> Este documento describe project-suite organizado por **flujos**: cómo un comando/skill produce un efecto real (archivos escritos, un visor HTML compilado, un hook disparado). Cuenta con su visor interactivo compañero en [`docs/architecture/architecture.html`](architecture.html) (compilado con `python scripts/render_arch_html.py`). El plan de construcción del plugin vive en `docs/plan/plan_maestro.md` y su tablero en `docs/task/tareas.md` (locales, gitignored, como en cualquier proyecto destino).
>
> **MINOR v1.20.0:** `scripts/mediciones.py` mantiene el registro `docs/mediciones/registro.jsonl` (solo agrega; un valor sigue vigente hasta que otra línea lo nombra en `reemplaza`) y `check_mediciones` de `verificar_dod.py` lo exige al cerrar la Fase que lo declaró. Auditoría del plugin: el DoD distingue "sin comprobar" de verde, `respaldar()` copia antes de sobrescribir, y la guarda de specs reconoce varios planes y el permiso `.project-suite/permiso-specs`.
>
> **PATCH v1.19.6:** `frontend-design` decide por lector y vida de la página; `project-suite-activate.js` añade `FOLLOW_THROUGH_TEXT` solo en Claude Code; `project-suite-subagent.js` añade `SLOW_COMMANDS_TEXT`; la tabla de modelos nombra alias sin fijar versión.
>
> **PATCH v1.19.5:** `sync_file` conserva los enlaces por alias, import de ruta con puntos y nombre cualificado (mismo resultado que el recálculo completo); `sync_graph` repara índices con destinos borrados.
>
> **PATCH v1.19.4:** empaquetado de `scripts/` en npm para OpenCode v2 (tarball sin `__pycache__`/`.pyc`/`test_*.py`); resolución acotada `O(archivo)` en `sync_file` y `ctx_graph action=find` sin ruido por sub-tokens en consultas de identificador único.
>
> **PATCH v1.19.3:** paridad de hooks en los 4 harnesses (Claude Code, Codex, Antigravity, OpenCode v1/v2): Antigravity `PreInvocation` (`/modo` + `promptGraphContext`) y `PreToolUse` `invoke_subagent` (`reglas.md` en subagentes); OpenCode `promptGraphContext` en `context` y `reglas.md` en la tool `task`.
>
> **MINOR v1.19.0:** el plugin sirve en repos consumidores sin `scripts/` propios. `verificar_dod.py` y `stopGate` resuelven el tablero en este orden: `boardTool` del repo, `scripts/` del repo, script del plugin; `tablero.py --verificar` sale 3 cuando no hay nada que comprobar y eso se reporta como "sin comprobar". Recibo con commit, comando y conteo de tests. Recordatorio adaptado a lo que el repo tiene, reglas (`reglas.md`) y pendientes (`pendientes.md`) por repo, hook `SubagentStart`, respaldos del plan, `--cerrar-worktree`, `locks.py --global` y `doctor.py`.
>
> **MINOR v1.18.0:** las lecciones e incidentes se registran y consultan en la memoria global (skill `bitacora`, `memory_store.py`), ya no en `docs/logs/log.md`; `save --body-file`, el índice de búsqueda muestra `repo_id`, `migrate` reporta `unrecognized` y no archiva con entradas sin importar, y un proyecto nuevo ya no crea `log.md`.
>
> **PATCH v1.15.2:** el recorrido git-aware que respeta `.gitignore` y excluye worktrees se extiende a `repo_map.py`, `auditar_coherencia.py`, `memory_store.py` y `code_graph.py`; se resincroniza `architecture.html`.
> **MINOR v1.17.0 (1/3):** paridad con `@colbymchenry/codegraph`: `code_graph.py` cubre TypeScript/Astro completo (`const` arrow/function, métodos, tipos/interfaces/genéricos/`import type`, frontmatter y `<script>` de `.astro`, `<Componente>` como arista `RENDERS`) y callbacks dinámicos por nombre (`arr.map(f)`, `addEventListener`, `setTimeout`) como aristas `CALLS` con `via=callback`.
> **MINOR v1.17.0 (2/3):** nueva acción `ctx_graph action=find` (FTS5 + nombre exacto/prefijo/subcadena) que devuelve símbolo, tipo, `archivo:línea`, `callers_count` y código acotado.
> **MINOR v1.17.0 (3/3):** hook opt-in `UserPromptSubmit` (`hooks.promptGraphContext: true` en `.project-suite/config.json`, apagado por defecto) que inyecta hasta 5 símbolos relevantes (`<= 1500` chars, `< 300 ms`).
>
> **MINOR v1.16.0:** grafo vivo — `postEditLint` refresca el grafo al editar (< 1 s por archivo, opt-in con `.project-suite/codegraph.db`) y `project_suite_mcp.py` sincroniza incremental al detectar cambio de `HEAD`; `ctx_graph` devuelve fragmentos acotados de código fuente (firma + 12 primeras líneas con números) y `full` opcional con tope de tokens y aviso de truncado. Recorrido git-aware (`git ls-files -z -co --exclude-standard`) en `code_graph.py`, `repo_map.py`, `auditar_coherencia.py` y `memory_store.py`; memoria segura: `memory migrate` nunca toca `log.md` sin `--archive` y `--dry-run` lista entradas, `.gitignore` y `.project-suite/config.json`. Soporte de worktrees con `--root .` y `SERVER_VERSION` dinámico.
>
> **PATCH v1.15.0:** `ctx_graph` con `depth=1` por defecto en `callers`/`callees` (vecinos directos, sin recorridos desbordados) y verificación real 4-harness (Claude Code `haiku` OAuth, Codex `luna`, Antigravity `hydrogen`, OpenCode `muse-ember-1.1-free`); cierre retroactivo de F17 (v1.11.0, `9c2e99f`) y de SF24.1 (verificación Claude OAuth registrada en Fase 26). Bump en rama PR, aún sin publicar.
>
> **PATCH v1.14.4:** verificación con cliente real Codex (`mcp_tool_call` a `ctx_search` completada con resultado del servidor, `error:null`) y con cliente real Claude Code vía LiteLLM+Ollama local (`qwen2.5-coder:7b`, `MAX_THINKING_TOKENS=0`: `tool_use` a `ctx_search` y `tool_result` del servidor); cierra el pendiente de 1.14.3 («`tools/call` pendiente de re-login OAuth») sin usar OAuth. Sin cambios de código de producto en esta tanda (solo bump/docs de verificación).
>
> **PATCH v1.14.3:** verificación de handshake `initialize` del servidor MCP contra Claude Code real (`--strict-mcp-config` efímero: conectado, `hasTools`, `serverVersion`); `tools/call` pendiente de re-login OAuth (sesión expirada, costo $0). Sin cambios de código.
>
> **PATCH v1.14.2:** el servidor MCP limpia el BOM UTF-8 por mensaje, el dry-run de migración es puro (no abre ni crea el grafo), las anclas de memoria solo nacen vivas (grafo o disco) y la migración deduplica por edición (`source_key` con update). Probado en charlas con prune real `stale=0` y handshake OpenCode real.
>
> **PATCH v1.14.1:** el servidor MCP descarta un BOM UTF-8 inicial una sola vez (NDJSON y Content-Length), el anclaje de `ctx_graph` acepta la forma combinada `ruta::símbolo`, y el parser de migración de `log.md` acepta cabeceras de dos partes. Probado con migración real en repo externo (scope local).

---

## 1. Visión General del Sistema (C4 – Nivel Contexto)

```mermaid
flowchart TB
    subgraph Actores["👥 Actores"]
        U1["👤 Desarrollador\n(Claude Code / opencode / Antigravity / Codex)"]
    end

    subgraph Sistema["🖥️ project-suite v1.21.2"]
        PLUGIN["Skills + Comandos + Hooks + Compiladores HTML"]
    end

    subgraph Destino["📁 Repo destino"]
        DOCS[("docs/ (.md + .html compañeros)")]
        MODE[(".project-suite/mode + orchestration.json")]
        RULES[("CLAUDE.md / AGENTS.md")]
    end

    U1 -->|"/project-suite:init, nueva-fase, modo, construir..."| PLUGIN
    PLUGIN -->|"escribe y compila"| DOCS
    PLUGIN -->|"escribe"| RULES
    PLUGIN <-->|"lee/escribe (hooks)"| MODE

    style Destino fill:#081a08,stroke:#69db7c,color:#a9e34b
    style Sistema fill:#091827,stroke:#4dabf7,color:#74c0fc
    style Actores fill:#1a1a3a,stroke:#8888aa,color:#dddddd
```

**Decisiones arquitectónicas clave (Nivel Macro):**
- El plugin no tiene servidor propio ni base de datos — es Markdown (skills/comandos) + Node.js (hooks) + Python (scripts de validación, sync y compiladores `.md` → `.html`), todo stdlib.
- Todo el estado que el plugin genera vive **en el repo destino**, no en el plugin mismo — auditable, versionable a criterio del usuario.
- La documentación de arquitectura y base de datos mantiene el `.md` como única fuente de verdad y compila visores HTML interactivos autocontenidos (`architecture.html` base Archify multi-vista y `diseno_db.html` base drawDB) verificables con `--check`.

## 2. Componentes Internos (C4 – Nivel Contenedor)

```mermaid
flowchart LR
    subgraph CC["Claude Code"]
        HOOKSCC["hooks/hooks.json\n(SessionStart, SubagentStart, UserPromptSubmit,\nPreToolUse, PostToolUse, Stop)"]
    end
    subgraph AGY["Antigravity"]
        HOOKSAGY["hooks.json (raíz)\n(project-suite-session, spec-guard,\npost-lint, stop-gate)"]
    end
    subgraph OC["opencode"]
        BRIDGE[".opencode/plugins/project-suite.mjs\n(contrato dual v1/v2: id + setup(ctx) / server())"]
        DISC[".opencode/plugins/index.js\n(entrypoint de autodiscovery v2)"]
        PARSER[".opencode/plugins/project-suite-frontmatter.cjs\n(frontmatter CJS)"]
    end
    subgraph CDX["OpenAI Codex"]
        CODEXPLUG[".codex-plugin/plugin.json\n+ .agents/plugins/marketplace.json"]
    end
    subgraph SHARED["Logica compartida (CommonJS)"]
        CFG["project-suite-config.js"]
        RT["project-suite-runtime.js"]
        INSTR["project-suite-instructions.js"]
        GUARD["project-suite-guardrails.js\n(protectSpecs, postEditLint, stopGate)"]
    end
    subgraph COMP["Compiladores y Gobierno (Python stdlib)"]
        RDB["scripts/render_db_html.py\n+ templates/html/db_viewer.html"]
        RARCH["scripts/render_arch_html.py\n+ templates/html/arch_viewer.html"]
        RDOCS["scripts/render_docs.py\n+ templates/html/visor.html"]
        LIDX["scripts/log_index.py\n+ indice-cues"]
        VAL["scripts/validate_plugin.py\n+ SurfaceSpec & census"]
        MCPA["scripts/mcp_audit.py\n+ suite.py mcp-audit"]
    end

    HOOKSCC --> CFG
    HOOKSCC --> RT
    HOOKSCC --> INSTR
    HOOKSCC -->|"PreToolUse / PostToolUse / Stop"| GUARD
    HOOKSAGY -->|"mismo motor, eventos AGY"| GUARD
    BRIDGE -->|"createRequire"| CFG
    BRIDGE --> RT
    BRIDGE --> INSTR
    BRIDGE -->|"tool.execute.before/after, session.idle"| GUARD
    BRIDGE --> PARSER
    DISC -->|"reexporta default"| BRIDGE
    CODEXPLUG --> CFG

    style SHARED fill:#091827,stroke:#4dabf7,color:#74c0fc
    style COMP fill:#081a08,stroke:#69db7c,color:#a9e34b
    style CDX fill:#1a102e,stroke:#a855f7,color:#d8b4fe
    style AGY fill:#0d1f2d,stroke:#38bdf8,color:#bae6fd
```

Una sola fuente de lógica (`hooks/project-suite-*.js`), dos entrypoints delgados por herramienta — evita duplicar la resolución de modo entre Claude Code y opencode. Los compiladores Python stdlib (`render_db_html.py` y `render_arch_html.py`) transforman `diseno_db.md` y `architecture.md` en visores HTML standalone sin requerir dependencias externas. Asimismo, `scripts/log_index.py` indexa los Cues transferibles de un `docs/logs/log.md` heredado (las lecciones nuevas van a la memoria global vía `bitacora`), `scripts/mcp_audit.py` (invocable vía `scripts/suite.py mcp-audit`) audita la huella de tokens de servidores MCP configurados, y `scripts/validate_plugin.py` audita el presupuesto context `always-on` (`SurfaceSpec`) y emite el censo cuantitativo de superficie (`--census`).

### 2.1 Puente dual de OpenCode (v1/v2)

El plugin de opencode se compone de 3 archivos hand-authored (el sync de `.opencode/` los preserva, no los regenera):

| Archivo | Rol |
|---|---|
| `.opencode/plugins/project-suite.mjs` | Plugin principal ESM con **contrato dual**: exporta por defecto `{ id: 'project-suite', async setup(ctx), async server({ client }) }`. `id` + `setup(ctx)` es el contrato **v2** — registra transformadores `ctx.skill.transform` y `ctx.command.transform` (comandos/skills desde `.opencode/command/*.md` y `skills/*/SKILL.md` vía el parser CJS, persistencia de `/modo` en `.project-suite/mode` y sustitución de `$ARGUMENTS`) y hooks de sesión `ctx.session.hook('context')` / `ctx.session.hook('compaction')` que inyectan el recordatorio ambiental si `isProjectSuiteRepo(root)` es verdadero. `server()` es el contrato **v1** — retorna los hooks equivalentes para el binario opencode anterior. |
| `.opencode/plugins/index.js` | Entrypoint de **autodiscovery v2** — reexporta el `default` desde `./project-suite.mjs`; OpenCode v2 descubre plugins locales por convención buscando `index.js`, sin necesidad de registrarlo en `opencode.json`. |
| `.opencode/plugins/project-suite-frontmatter.cjs` | Parser **desacoplado** de frontmatter YAML (CommonJS) — expone `parseCommandFile(content)` y `parseSkillFile(content)` con soporte de saltos CRLF y escalares de bloque `>` / `|`; el `.mjs` lo consume vía `createRequire` manteniendo una única export por defecto. |

### 2.2 Orquestación Jerárquica en 3 Niveles (`Orquestador -> Especialista -> Ejecutor`)

La arquitectura de ejecución y gobernanza de `project-suite` organiza el trabajo en una jerarquía estricta de tres niveles, documentada en [`skills/construir/references/orquestacion-3-niveles.md`](../../skills/construir/references/orquestacion-3-niveles.md) y persistida en `.project-suite/orchestration.json`:

```mermaid
flowchart TD
    N1["Nivel 1: Orquestador\n(opus | sol | neon)\nVisión global • Digiere fases • Cero código directo"]
    N2["Nivel 2: Especialistas\n(sonnet | terra | helium)\nfront • back • db • qa • docs • plugin\nSesión persistente y reutilizable (sufijo -2 para paralelismo)"]
    N3["Nivel 3: Ejecutores\n(haiku | luna | flash)\nSubagentes efímeros (1 tarea) • DoD • Reportes • Auditoría en Frío"]

    N1 -->|"delega Sub fases digeridas"| N2
    N2 -->|"desglosa en Tareas atómicas"| N3
    N1 -.->|"despacha directo (reportes / auditoría)"| N3

    style N1 fill:#1e1b4b,stroke:#818cf8,color:#e0e7ff
    style N2 fill:#0f2b38,stroke:#38bdf8,color:#e0f2fe
    style N3 fill:#062d22,stroke:#34d399,color:#ecfdf5
```

| Nivel | Rol y Alcance | Reglas de Ciclo de Vida |
|---|---|---|
| **Nivel 1 — Orquestador** | Sesión principal del usuario. Mantiene la visión estratégica del proyecto, digiere las Fases y Sub fases del Plan Maestro antes de delegarlas y evalúa los entregables devueltos. **No escribe código de aplicación directamente**. | Coordina el flujo global. Puede lanzar directamente subagentes de Nivel 3 (Ejecutores) para reportes, validaciones de DoD o Auditorías en Frío sin ensuciar su contexto. Excepcionalmente lanza Nivel 2 si requiere razonamiento pesado. |
| **Nivel 2 — Especialista** | Sesiones persistentes por dominio (`front`, `back`, `db`, `qa`, `docs`, `plugin`). Recibe del Orquestador Fases o Sub fases ya digeridas con contratos y Criterios de Aceptación (AC) acotados. | **Nombres cortos sin descripción de tarea** (`conteo-back` ✅ vs `conteo-back: ...` ❌) y **reutilización obligatoria** de la sesión. Sufijo `-2` solo en paralelismo independiente sin tocar los mismos archivos. Al cerrar y verificar una Fase, enviar `/clear` tras persistir todo en el repo. |
| **Nivel 3 — Ejecutor** | Subagentes rápidos, ligeros y efímeros con contexto mínimo para una sola tarea o acción atómica. | Lanzados por el Especialista (para resolver Tareas pequeñas) o por el Orquestador (para reportes puntuales, validaciones o Auditorías en Frío). Nacen, ejecutan la tarea y terminan liberando la ventana del nivel superior. |

#### Presets de Modelos por Agente

| Agente de Código | Nivel 1: Orquestador | Nivel 2: Especialista (`front`, `back`...) | Nivel 3: Ejecutor (Tareas / Reportes / Auditoría en Frío) |
|---|---|---|---|
| **Claude Code** | `opus` (`fable` opcional) | `sonnet` | `haiku` *(fallback a `sonnet` solo si requiere razonamiento pesado)* |
| **Codex** | `sol` | `terra` | `luna` |
| **Antigravity** | `neon` (`gemini-4-neon-medium`) | `helium` (`gemini-helium-medium`, reutilizado por `conversationId` o `agy -p --model`) | `flash` (efímero de 1 tarea, o `invoke_subagent` `pro\|flash\|flash_lite`) |
| **OpenCode** | Según proveedor activo (`opus` / `sol` / `neon` / `model`) | Modelo especialista (`sonnet` / `terra` / `helium` / `model`) | Modelo ejecutor (`haiku` / `luna` / `flash` / `small_model`) |

La skill **`orquestador`** (23ª skill) permite activar explícitamente en la sesión el **Modo Orquestador** (por defecto, delega y verifica) o el **Modo Directo/Simple** (ejecución directa en el mismo chat manteniendo `testear`, `verificar-dod` y `semantic-commit`).

#### Topologías y Política de Visibilidad (`.project-suite/orchestration.json`)

El archivo `.project-suite/orchestration.json` almacena `visibility` (`private` | `public`), `topology` y los presets configurados al inicio con `/init` (`scripts/scaffold_project.py`) o conmutados en vivo con `/modo orquestacion`:
- **Repositorio Privado (`visibility: "private"` -> `single-agent` por defecto):** Todo el flujo de 3 niveles corre **100% dentro del mismo agente de código** activo mediante sus subagentes nativos y reutilizando la sesión del Especialista. Protege la privacidad y compliance del código aislando la ejecución de cualquier herramienta externa.
- **Repositorio Público (`visibility: "public"` -> `multi-agent-orca` si se detecta Orca):** Permite combinar varios agentes de código simultáneamente. Si se detecta Orca (`ORCA_PANE_KEY` / `orca worktree current`), el Orquestador lanza y reutiliza terminales especialistas (`orca orchestration worker-start --keep-open` y `orca orchestration send`) con `opencode2`, `claude`, `codex` o `antigravity`.
- **Modo puente sin Orca (`multi-agent-bridge`):** Traspaso de contexto desacoplado mediante paquetes de handoff estructurados en `.project-suite/handoffs/<especialista>.md` y branches/worktrees con `python scripts/tablero.py --worktree`.

#### Verificación Activa del Orquestador ("Cero Confianza Ciega")

Antes de aprobar una Tarea o Sub fase o marcar `[X]`, el **Orquestador (Nivel 1)** ejecuta 4 reglas obligatorias: (1) nunca aceptar reportes verbales de Especialistas (N2) o Ejecutores (N3) como prueba suficiente; (2) inspeccionar independientemente `git diff --stat` y los archivos reales modificados; (3) ejecutar o delegar a un Ejecutor N3 **distinto** al autor los tests, `scripts/verificar_dod.py` y `scripts/tablero.py --verificar` contrastando cada AC; y (4) despachar **Auditoría en Frío** sobre el diff real antes de cerrar Sub fases/Fases no triviales (quien escribe el código nunca se auto-aprueba).

### 2.3 Auditoría en Frío (Zero-Context Review con Ejecutores)

Para combatir el **sesgo de autor** (releer especificaciones, planes o código con la intención mental acumulada en lugar de con lo que realmente está escrito), el Orquestador implementa el protocolo de **Auditoría en Frío** ([`skills/especificar/references/auditoria-en-frio.md`](../../skills/especificar/references/auditoria-en-frio.md)):
- **Mecanismo:** El Orquestador lanza de 1 a 3 subagentes **Ejecutores de Nivel 3** (`haiku`, `luna`, `flash_lite`) con **cero contexto previo** de la conversación, entregándoles únicamente el documento o el `git diff` a evaluar.
- **Las 3 Lentes de Auditoría:**
  1. **`zoom-out` (Simplicidad y YAGNI):** Identifica sobre-ingeniería, abstracciones prematuras y capas innecesarias preguntando cómo lograr el mismo objetivo con la mitad de piezas.
  2. **`comprehension` (Lectura Literal en Frío):** Evalúa con lectura limpia si el documento o diff es comprensible y autoexplicativo sin que el revisor tenga que adivinar supuestos. Si el Ejecutor interpreta algo distinto a lo planeado, el documento es ambiguo.
  3. **`design-critic` (Fallas, Bordes e Invariantes):** Busca condiciones de carrera, fallos silenciosos, invariantes de datos rotos, rutas o contratos incompatibles y casos borde no cubiertos por los tests declarados.
- **Matriz de Triage del Orquestador:** Los hallazgos se clasifican en `fix-now` (corrección inmediata antes de avanzar), `fix-in-fase` (anotación en el plan como tarea futura) o `descartar` (falso positivo fuera de alcance).
- **Puntos de Integración (regla obligatoria):** Opera como gate **obligatorio** en toda `/nueva-fase`, `planificar`, `especificar` y cierre de Sub fase/Fase no trivial (`construir` / `/review`).

### 2.4 Soporte Nativo para OpenAI Codex

Desde la versión **1.8.0**, project-suite cuenta con soporte nativo de primera clase para **OpenAI Codex**:
- **Manifiestos dedicados:** `.codex-plugin/plugin.json` y el catálogo `.agents/plugins/marketplace.json` exponen nativamente las 25 skills, los comandos y `.mcp.json` además de `AGENTS.md`.
- **Limpieza de configuración:** Se elimina la duplicación de `"plugin"` redundante en `opencode.json`, normalizando la convivencia de Codex con otros arneses.
- **Validación automatizada:** `scripts/validate_plugin.py` verifica la paridad entre los manifiestos de Claude Code, Antigravity, OpenCode y Codex garantizando coherencia en versión, descripciones y presupuesto de superficie context `always-on`.

### 2.5 Hooks Híbridos Tri-Harness (`PreToolUse`, `PostToolUse`, `Stop`)

Desde **1.12.0** un único motor Node stdlib (`hooks/project-suite-guardrails.js`) expone tres guardas deterministas y cada arnés las registra con su propio formato:

| Evento | Guarda (`project-suite-guardrails.js`) | Claude Code (`hooks/hooks.json`) | Antigravity (`hooks.json` raíz) | OpenCode v1/v2 (`.opencode/plugins/project-suite.mjs`) |
|---|---|---|---|---|
| `PreToolUse` | `checkSpecWriteGuard` — bloquea escrituras a `docs/description_proyecto.md`, `docs/architecture/architecture.md` y `docs/db/diseno_db.md` cuando ya existe plan (se abre 2 h con `.project-suite/permiso-specs`; `PROJECT_SUITE_ALLOW_SPEC_EDIT=1` la desactiva); `backupPlanFile` — copia plan y tablero a `.project-suite/respaldos/` antes de editarlos | `project-suite-pretool.js` (`matcher: Edit\|Write`) | `project-suite-spec-guard` (`write_to_file\|replace_file_content\|multi_replace_file_content`) | `tool.execute.before` |
| `PostToolUse` | `runPostEditLint` — `ruff check --no-fix` para `.py` (solo hallazgos nuevos respecto de `HEAD`) y `cargo clippy` para `.rs`; degrada a skip si la herramienta no está instalada | `project-suite-posttool.js` | `project-suite-post-lint` | `tool.execute.after` |
| `Stop` | `evaluateStopGate` — drift de tablero/`architecture.html` con `off` / `warn` / `block` | `project-suite-stop.js` (`stop_hook_active`) | `project-suite-stop-gate` (`continuationActive`) | V2 `session.idle`: log `warn` y 1 turno sintético en `block` con `alreadyContinued` por sesión; V1 hook event `event.type === 'session.idle'` |

- **Configuración única:** `.project-suite/config.json` → `hooks: { protectSpecs, postEditLint, stopGate }`; el mismo bloque lo lee `getToolsConfig()` en los tres arneses.
- **Protección anti-bucle:** Claude Code reenvía `stop_hook_active` y Antigravity `continuationActive`; si ya se continuó una vez, `evaluateStopGate(repoRoot, config, alreadyContinued=true)` devuelve `{ action: 'allow' }`. En OpenCode **V2**, `session.idle` loguea en `warn` y solo en `block` dispara **como máximo 1 turno sintético** por sesión (`ctx.session.synthetic`) usando el guard `alreadyContinued` por sesión; en **V1** se escucha vía hook event con `event.type === 'session.idle'`.
- **Opt-in real:** toda guarda verifica `isProjectSuiteRepo(repoRoot)`; en repos sin `.project-suite/` ni `docs/plan/plan_maestro.md` no hace nada.

### 2.6 Fase 19 (v1.13.0) — Antigravity/Orca explícitos y Unhobbling

- **Antigravity (aterrizaje de v1.12.1):** el despacho N3 por CLI usa la forma exacta `agy -p "<instrucción>" --model "<modelo>" --dangerously-skip-permissions` (p. ej. `--model "flash"` para el Ejecutor), y el enum nativo `invoke_subagent` (`pro | flash | flash_lite`) requiere `EnableSubagentTools` habilitado en la config del proyecto (ver `skills/construir/references/orquestacion-3-niveles.md`).
- **Orca:** el despacho de workers pasa el modelo explícito con `--model`; el Orquestador distingue **worker N2** (Especialista persistente, sesión reutilizable `--keep-open`) de **worker N3** (Ejecutor efímero de una tarea) al lanzar vía `orca orchestration worker-start`.
- **Unhobbling del harness:** con los hooks deterministas de Fase 18 (`PreToolUse`/`PostToolUse`/`Stop`) reforzando los gates por código, se podan los *boosters* verbales del texto always-on (presupuesto `always_on_chars <= 15500`, verificado por `validate_plugin.py --census`). El texto resultante fija criterios, no rituales: flexibilidad `N1 → N3` (o worker único) en tareas simples de 1-2 archivos, y Auditoría en Frío acotada al cierre de Sub fase/Fase y a `nueva-fase`/`especificar`/`planificar`, no por micro-tarea.

### 2.7 Fase 20 (v1.13.1) — frontend-design con vocabulario Impeccable

- **Skill `frontend-design` (25ª):** diseño frontend distintivo y de producción con referencias progresivas (`references/critique-y-polish.md`, `references/tipografia-color-layout.md`, `references/reportes-html.md`) para UI y reportes HTML.
- **Vocabulario compacto:** adopta el vocabulario de `pbakaus/impeccable` (licencia Apache-2.0) — `critique`, `polish`, `distill` — enlazado desde `skills/frontend-standards/SKILL.md`, sin copiar su implementación.


### 2.8 Fase 21 (v1.14.0) — Motor Unificado CodeGraph + Memoria Graph-Aware y MCP Ligero

Desde **1.14.0** la memoria estructural y episódica deja de depender de servidores externos (`codegraphcontext`/`engram`) y pasa a un motor propio, stdlib y CLI-primero:

- **`scripts/code_graph.py`** — grafo de código del repo (símbolos, imports, aristas), consultable sin proceso residente. Se sincroniza con el disco en cada consulta, haya commit o no. Una llamada se enlaza solo con respaldo (import, mismo archivo o nombre único en el lenguaje); el resto queda en `edges.ambiguous` y se informa como «sin confirmar».
- **`scripts/memory_store.py`** — almacén de memoria graph-aware (SQLite, scope configurable). La skill `bitacora` registra y consulta incidentes en la memoria global (`~/.project-suite/memory.db`); `python scripts/suite.py memory migrate --scope global` importa un `docs/logs/log.md` heredado, que queda como historial de solo lectura, y reporta los encabezados `unrecognized`.
- **CLI primero:** `python scripts/suite.py graph ...` y `python scripts/suite.py memory ...` — 0 MB de RAM residentes y 0 tokens fijos por turno (el proceso arranca, responde y termina).
- **`scripts/project_suite_mcp.py`** — MCP ligero propio opt-in (server `project-suite-ctx` → `python scripts/project_suite_mcp.py --root .`, 4 tools con *progressive disclosure*, `"x-project-suite": {"startup": "off"}`); `playwright` queda como opt-in para web/UI.
- **Configuración:** bloque `memory: { scope, graphScope }` en `.project-suite/config.json` (`scope` ∈ `local|global|both`, `graphScope` ∈ `local|global`), resuelto en `hooks/project-suite-config.js` (`VALID_MEMORY_SCOPES`/`VALID_GRAPH_SCOPES`) y generado por `scripts/scaffold_project.py` (`--memory-scope` default `global` en repos `public` / `local` en `private`; `--graph-scope` default `local`). Las bases locales (`.project-suite/*.db`) nunca se versionan y, en repos públicos con memoria global, `docs/logs/log.md` tampoco se fuga al `.gitignore` generado.


---

### 2.9 Inspector CDP 0-deps y Gate Visual Diferencial

La Fase 27 sustituye `@playwright/mcp` como recomendación para inspección de UI por `scripts/browser_check.mjs`, un inspector CDP sin dependencias activado solo cuando se necesita. `node scripts/browser_check.mjs` y `python scripts/suite.py browser` cubren inspección estructural/consola, flujos y capturas bajo demanda; `npx agent-browser diff screenshot` queda como opción para comparación de píxeles. `npx playwright test` se reserva a suites E2E que el proyecto destino ya mantenga. El servidor MCP anterior añadía aproximadamente 5.082 tokens de schema por sesión; la vía CDP cuesta 0 tokens fijos.

`verificar_dod.py` aplica evidencia visual diferencial (`--visual-evidence <archivo>`) únicamente cuando el diff toca UI (`*.html|*.css|*.tsx|*.jsx|*.astro|*.vue|*.svelte`), evitando capturas para cambios sin impacto visual.

---

## 🔄 Flujos de datos — mapa maestro

| # | Flujo | Entrada | Proceso | Salida |
|---|---|---|---|---|
| 1 | Scaffold inicial | `/init` | Entrevista + genera desde `templates/` + compila visores HTML | `docs/` (`.md` + `.html`), `CLAUDE.md`/`AGENTS.md`, `.gitignore`, `.mcp.json` |
| 2 | Gate de cambio nuevo | `/nueva-fase` | Evalúa y redacta Fase antes de codear | `plan_maestro.md` + `tareas.md` actualizados |
| 3 | Recordatorio ambiental | `SessionStart` / `UserPromptSubmit` | Resuelve modo, emite texto | Contexto de sesión / `.project-suite/mode` |
| 4 | Ejecución del plan | `construir` | Subagente por Tarea + `testear` + `verificar-dod` | Checkboxes `[X]` en `tareas.md`, commits |
| 5 | Sync multi-herramienta | `scripts/sync_opencode.py` | Espeja `skills/`/`commands/`/`.mcp.json` | `.opencode/`, `opencode.json` |
| 6 | Revision de diff | `/review` | Compara diff contra plan y spec | Reporte de desviaciones (sin modificar archivos) |
| 7 | Auditoria global | `/audit` | Recorre TODO el repo contra architecture/diseno_db y `--check` HTML | Reporte de drift (sin modificar archivos) |
| 8 | Compilación de visores HTML | `diseno_db.md` / `architecture.md` | Parsea Mermaid + tablas y auto-layoutea en `db_viewer.html` / `arch_viewer.html` | `diseno_db.html` (drawDB) y `architecture.html` (Archify) con sello SHA-256 |

## 3. Flujo 1 — Scaffold inicial (`init`)

**Entrada → Proceso → Salida:** entrevista de diseño → genera `docs/` (`.md` + `.html`) + reglas + gitignore → repo destino listo para planificar.

Script: `commands/init.md` (skills invocadas: `especificar`, `planificar`, `ejecucion`; scripts invocados: `scripts/scaffold_project.py`, `scripts/render_db_html.py`, `scripts/render_arch_html.py`).

### 3.2 Reglas e invariantes

| Regla | Descripción |
|---|---|
| Autosuficiencia de reglas | `CLAUDE.md`/`AGENTS.md` se generan cada uno con el cuerpo COMPLETO de `templates/generated/rules-body.tmpl.md` — nunca un puntero al otro. |
| Detección de herramienta | `echo $CLAUDE_PLUGIN_ROOT` decide el default sugerido de qué archivo generar, pero SIEMPRE se pregunta. |
| Archivos de trabajo locales por defecto | `docs/task/`, `docs/plan/`, `docs/logs/`, `CLAUDE.md`, `AGENTS.md`, `.project-suite/` van a `.gitignore` salvo `version_working_files: yes`. |

## 4. Flujo 2 — Gate de cambio nuevo (`nueva-fase`)

**Entrada → Proceso → Salida:** petición de cambio → decide si amerita Fase nueva → la redacta con Tareas y tests, sin codear.

Script: `commands/nueva-fase.md` (scripts invocados: `scripts/nueva_fase.py`, `scripts/tablero.py`).

### 4.2 Reglas e invariantes

| Regla | Descripción |
|---|---|
| Para antes de codear | El comando nunca escribe código de features — solo actualiza `plan_maestro.md`/`tareas.md`. |

## 5. Flujo 3 — Recordatorio ambiental de modo

**Entrada → Proceso → Salida:** evento de sesión o prompt del usuario → resuelve/persiste modo → texto de recordatorio o confirmación.

Scripts: `hooks/project-suite-activate.js` (SessionStart), `hooks/project-suite-mode-tracker.js` (UserPromptSubmit), `.opencode/plugins/project-suite.mjs` (equivalente opencode, dual v1/v2).

- **Claude Code:** los hooks `SessionStart` / `UserPromptSubmit` disparan los scripts de `hooks/` como siempre.
- **OpenCode v2:** `setup(ctx)` registra `ctx.session.hook('context')` y `ctx.session.hook('compaction')`, que inyectan el recordatorio en el system prompt de cada turno (el hook de compactación garantiza que el resumen no pierda el ruleset).
- **OpenCode v1:** `server()` retorna los hooks equivalentes para el binario anterior.
- La persistencia de `/modo <nivel>` en v2 es determinista: el `execute` de la transformación de comandos detecta la invocación de `modo` y persiste por código via `persistMode()`, sin depender del modelo.
- **Texto adaptado al repo (v1.19.0):** `buildSessionText()` (`project-suite-runtime.js`) arma el recordatorio con lo que el repo tiene de verdad y añade la ruta de los scripts del plugin, `.project-suite/reglas.md` (tope 4000 caracteres) y los pendientes abiertos. En una worktree sin esos archivos los lee del repo principal. `project-suite-subagent.js` (`SubagentStart`, solo Claude Code) entrega a cada subagente las reglas y la ruta de los scripts, no el modo.
- **Prefijo estable (Fase 17):** sin datos del repo, cada modo emite un texto estático que solo nombra lo que el repo tiene (`adaptText()` en `project-suite-runtime.js`); el estado de sesión (track, `pythonBin`, `boardTool`) solo aparece en un bloque final `---\nEstado de sesión: ...`. Así el prefijo nunca cambia entre turnos y el prompt cache del proveedor acierta.
- **Hooks híbridos (Fase 18):** además del recordatorio, `PreToolUse` protege las specs aprobadas, `PostToolUse` corre lint rápido y `Stop` evalúa el gate de cierre en los tres arneses (ver §2.5).

### 5.1 Diagrama — resolución de modo y persistencia

```mermaid
sequenceDiagram
    participant S as Sesion (Claude Code/opencode)
    participant H as Hook/Bridge
    participant C as project-suite-config.js
    participant F as .project-suite/mode

    S->>H: SessionStart / cada turno
    H->>C: isProjectSuiteRepo()?
    C->>F: existe .project-suite/ o docs/plan/plan_maestro.md?
    F-->>C: si/no
    alt repo optado
        H->>C: ensureModeFile() (self-heal)
        C->>F: escribe DEFAULT_MODE si falta/invalido
        H->>C: getMode()
        C->>F: lee valor
        F-->>H: estricto | relajado | delegacion-total | off
        H-->>S: emite el prefijo estatico del modo (vacio si off)
    else no optado
        H-->>S: no emite nada
    end
```

### 5.2 Reglas e invariantes

| Regla | Descripción |
|---|---|
| Nunca toca repos no-opt-in | `isProjectSuiteRepo()` es el guard en ambos entrypoints, el bridge opencode (en `setup(ctx)` y `server()`) y en cada hook de sesión v2 (`context`/`compaction`). |
| Self-healing, no destructivo | Un archivo `.project-suite/mode` con contenido inválido se repara a `estricto`; uno válido (aunque no default) nunca se sobreescribe. |
| Deteccion determinista del cambio de modo | `UserPromptSubmit` regexea el prompt crudo (`^/project-suite:modo\b`) y persiste por código, sin depender de que el modelo obedezca. |
| Nunca lanza sin capturar | `setMode`/`ensureModeFile` envuelven sus operaciones de filesystem en try/except, degradando a `null`/`false` en vez de crashear la sesión. |

## 6. Flujo 4 — Ejecución del plan (`construir`)

**Entrada → Proceso → Salida:** `plan_maestro.md` + `tareas.md` → `scripts/tablero.py --validar-deps`, `--next` y `--complejidad` (por separado) → subagente por Tarea (jerarquía de 3 niveles: Orquestador -> Especialista -> Ejecutor) → Verificación Activa + `verificar-dod` (incluyendo gate TDD opcional `--record-red` / `--tdd`) → checkbox `[X]` solo si todo pasa.

### 6.2 Reglas e invariantes

| Regla | Descripción |
|---|---|
| El checkbox es sagrado | Nunca se marca `[X]` sin que `verificar-dod` haya pasado en verde y sin **Verificación Activa ("Cero Confianza Ciega")** del Orquestador. |
| Verificación Activa y Auditoría en Frío obligatoria | El Orquestador inspecciona `git diff --stat`, archivos reales y salidas de tests/DoD con un Ejecutor distinto al autor, y despacha Auditoría en Frío obligatoria antes de cerrar Sub fases/Fases no triviales. |
| Motor de inteligencia en `scripts/tablero.py` | Soporta estados `[!]` (bloqueada) y `[-]` (diferida), grafo `Depende de:` validado con `--validar-deps` y `--next`, análisis `--complejidad` para ruteo N2/N3 y notas incrementales con `--nota`. |
| Gate TDD opcional (`scripts/verificar_dod.py`) | Permite registrar el fallo Red previo a la implementación (`--record-red --tarea <ID> --test-cmd "..."`) y exigir la evidencia Red→Green al cerrar (`--tarea <ID> --tdd`). |
| Jerarquía de 3 niveles | El Orquestador delega Sub fases digeridas al Especialista persistente (`front`, `back`, etc.), quien lanza Ejecutores efímeros (N3) para cada Tarea atómica. |
| Contexto acotado | Cada subagente recibe solo la Tarea + `*-standards` aplicables, no el plan completo. |

## 7. Flujo 5 — Sync multi-herramienta

**Entrada → Proceso → Salida:** `skills/`, `commands/`, `.mcp.json` (fuente canónica) → `scripts/sync_opencode.py` → `.opencode/`, `opencode.json`.

### 7.2 Reglas e invariantes

| Regla | Descripción |
|---|---|
| Generado, no editable a mano | `.opencode/` y `opencode.json` se regeneran siempre; ediciones manuales se pierden en el próximo sync. |
| `.opencode/plugins/*` (3 archivos) es la excepción | `project-suite.mjs`, `index.js` y `project-suite-frontmatter.cjs` son hand-authored y checked-in: el sync nunca los sobreescribe ni borra (solo REGISTRA `project-suite.mjs` en `opencode.json`). `index.js` habilita el autodiscovery v2 y también se preserva si el usuario copia `.opencode/` a su config global (allí no se lee `opencode.json`). |
| Sin MCP global | `.mcp.json` del plugin va vacío; los servers son opt-in por proyecto (paso 7 de `init`). Un server con `"x-project-suite": {"startup": "off"}` sale a opencode con `enabled: false`. |
| Versión única | `validate_plugin.py` falla si `package.json`, `gemini-extension.json` o el `plugin.json` raíz (manifiesto de Antigravity) difieren de `.claude-plugin/plugin.json`. |
| Presupuesto de superficie `always-on` | `validate_plugin.py` bloquea la sesión si los archivos siempre presentes exceden 16.000 chars, individualmente 6.000 chars o el catálogo de skills 8.800 chars. |
| Integridad sintáctica y referencias cruzadas | Todo script `.py` en `scripts/` y `tests/` debe compilar sin errores de sintaxis, y toda referencia en comandos, reglas y skills operativas debe existir físicamente. |

## 8. Flujo 8 — Compilación de visores HTML (`render_db_html.py` y `render_arch_html.py`)

**Entrada → Proceso → Salida:** `diseno_db.md` / `architecture.md` → parseo stdlib + auto-layout + inyección en plantilla HTML → `diseno_db.html` / `architecture.html`.

Scripts: `scripts/render_db_html.py`, `scripts/render_arch_html.py`, `templates/html/db_viewer.html`, `templates/html/arch_viewer.html`.

### 8.1 Diagrama — pipeline de compilación y verificación SHA-256

```mermaid
flowchart LR
    MD(["Documento fuente .md\n(diseno_db.md / architecture.md)"]):::fuente
    PARSE["Parser stdlib\n(Mermaid + tablas canónicas)"]:::proc
    LAYOUT["Motor de Auto-Layout\n(grilla topológica + rutas SVG)"]:::proc
    HTML(["Visor interactivo .html\n(con source-sha256 embebido)"]):::out
    CHK{"Modo --check"}:::ui

    MD --> PARSE --> LAYOUT --> HTML
    MD --> CHK
    HTML --> CHK

    classDef fuente fill:#EAB308,stroke:#A16207,color:#1F2937;
    classDef proc   fill:#3B82F6,stroke:#1D4ED8,color:#FFFFFF;
    classDef out    fill:#8B5CF6,stroke:#6D28D9,color:#FFFFFF;
    classDef ui     fill:#64748B,stroke:#334155,color:#FFFFFF;
```

### 8.2 Reglas e invariantes

| Regla | Descripción |
|---|---|
| El `.md` es la única fuente de verdad | `diseno_db.html` y `architecture.html` se compilan determinísticamente desde su `.md` par y nunca se editan a mano. |
| Sello anti-drift SHA-256 | Ambos compiladores estampan `<!-- source-sha256: <hash> -->` y fallan con código `1` en modo `--check` si el `.md` cambió sin regenerar el `.html`. |
| 100% offline y stdlib pura | Ni los scripts Python requieren `pip` ni las plantillas HTML requieren CDNs externos para renderizar sus lienzos SVG interactivos. |

### 8.3 Visor único de `docs/` (`render_docs.py`)

Scripts: `scripts/render_docs.py`, `templates/html/visor.html`, `hooks/project-suite-guardrails.js`.

| Regla | Descripción |
|---|---|
| Nada se pierde | Convierte todos los `.md` de `docs/` que git no ignora. Lo que no sigue la plantilla sale tal cual y la portada lo enumera. |
| Se actualiza solo donde existe | Con `docs/index.html` presente, `refreshDocsViewer` lanza `--fondo` tras editar un `.md` o `.sql` y al cerrar el turno, sin esperar ni abrir una consola en Windows. Un solo proceso por visor; un fallo se avisa en el cierre siguiente. |
| La portada no supone | Usa el bloque `comparado` de `auditar_coherencia.py`: dice qué se comparó, qué difiere y qué no se pudo comparar. |
| No pisa páginas ajenas | Si `docs/index.html` no lo hizo `render_docs.py`, no se toca. |

---

## 9. Arquitectura de despliegue

```mermaid
flowchart LR
    SRC[("Repo fuente\ngithub.com/AlexPrietoRomani/project-suite")]
    NPM[("npm registry\n@alexprietoromani/project-suite")]
    CACHE[("Cache de Claude Code\n~/.claude/plugins/cache/<marketplace>/project-suite/<version>/")]
    SESSION["Sesion activa de Claude Code / opencode"]

    SRC -->|".github/workflows/publish-npm.yml\n(tags v* / workflow_dispatch)"| NPM
    SRC -->|"/plugin marketplace add + install\n(copia versionada)"| CACHE
    NPM -->|"opencode: { plugin: [...] }"| SESSION
    CACHE -->|"carga al iniciar"| SESSION
    SRC -.->|"cambios de fuente NO se reflejan solos"| CACHE

    style CACHE fill:#2a2500,stroke:#f5c842,color:#fff
    style NPM fill:#0a0a2a,stroke:#4dabf7,color:#74c0fc
```

**Notas de despliegue:**
- **Claude Code:** marketplace local, caché versionada por `plugin.json`.
- **opencode / npm (`@alexprietoromani/project-suite`):** publicación automatizada mediante `.github/workflows/publish-npm.yml` al empujar tags `v*` (o por `workflow_dispatch`, con opción `dry_run`); corre los gates de `ci.yml`, valida coherencia tag ↔ `package.json` de forma idempotente y autentica con **npm Trusted Publishing (OIDC)** o `NPM_TOKEN`. También puede usarse desde checkout local (`.opencode/plugins/project-suite.mjs`).
- **Antigravity:** `agy plugin install <url-o-ruta>` — requiere el `plugin.json` raíz (1.5.0+), validado con `agy plugin validate`. `gemini-extension.json` se conserva para el Gemini CLI legacy (enterprise/API-key).
- **OpenAI Codex:** manifiesto nativo `.codex-plugin/plugin.json` y catálogo `.agents/plugins/marketplace.json`, que exponen las 25 skills, comandos y `.mcp.json` con soporte completo.
- La caché se indexa por número de versión — sin bump de `plugin.json`, `/plugin marketplace update` puede no detectar cambios.
- No hay build/compilación de código de aplicación — el plugin es Markdown + JS/Python interpretados directamente.

## 10. Decisiones arquitectónicas (ADRs)

| Decisión Tomada | Alternativa Descartada | Razón Principal |
|---|---|---|
| Hooks de Claude Code + puente opencode compartiendo módulos CJS | Reimplementar la lógica de modo por herramienta | Una sola fuente de verdad; menos superficie de bugs |
| Contrato dual en el plugin opencode (`{ id, setup(ctx), server() }` en un único default export) | Dos archivos de plugin separados, uno por versión de la API, o elegir solo v2 | Sin saber qué binario `opencode` tiene el usuario, v2 lee `id`+`setup(ctx)` (transforms de skill/command y hooks de sesión `context`/`compaction`) y v1 llama `server()` — un solo artefacto checked-in sirve a ambos sin branching en el registro |
| Autodiscovery v2 vía `.opencode/plugins/index.js` (reexport del default) | Registrar la ruta del plugin también en la config global del usuario | OpenCode v2 por convención descubre plugins locales buscando `index.js`; el reexport hace que instalar `.opencode/` a `~/.config/opencode/` funcione sin editar ningún JSON |
| Parser frontmatter CJS desacoplado (`project-suite-frontmatter.cjs`) | Inline yaml-ish parsing dentro del `.mjs` con imports de segundo export | Un único export por defecto en el `.mjs` carga limpio en el module loader de Node; el parser tolera CRLF y block scalars `>`/`|` que el frontmatter real de comandos/skills contiene (Windows) |
| Orquestación Jerárquica en 3 Niveles (`Orquestador -> Especialista -> Ejecutor`) con presets por agente y gobernanza en `.project-suite/orchestration.json` | Ejecución plana en una sola sesión o subagentes sin especialización ni control de visibilidad | Separa estrategia (N1) de implementación por dominio (N2) y ejecución ligera efímera (N3); optimiza cuotas de tokens con presets calibrados (`opus->sonnet->haiku`, `sol->terra->luna`, `neon->helium->flash`) y garantiza aislamiento en repos privados vs. distribución Orca en repos públicos |
| Auditoría en Frío (Zero-Context Review) con Ejecutores de Nivel 3 para specs, planes y diffs | Autorevisión en la misma sesión cargada de contexto previo | Elimina el sesgo de autor evaluando documentos y diffs con agentes limpios bajo 3 lentes (`zoom-out`, `comprehension`, `design-critic`) con matriz de triage determinista (`fix-now`, `fix-in-fase`, `descartar`) |
| Soporte nativo para OpenAI Codex vía `.codex-plugin/plugin.json` y `.agents/plugins/marketplace.json` | Relegar Codex a reglas pasivas en `AGENTS.md` o depender de adaptadores externos | Otorga paridad total a Codex para cargar skills, comandos y `.mcp.json` nativamente, validado por la suite de scripts y eliminando la duplicación de `"plugin"` en `opencode.json` |
| Recordatorio ambiental liviano (texto estático por modo) | Escanear git diff/tareas.md en cada turno | Más barato, y la verificación real ya vive en `verificar-dod`/`auditar-coherencia`/`testear` |
| `CLAUDE.md`/`AGENTS.md` generados completos desde un solo cuerpo | Uno canónico + el otro puntero | El puntero se rompía si solo se generaba el archivo no-canónico (bug real encontrado y corregido) |
| `docs/plan`/`docs/task` locales (gitignored) también en este propio repo | Versionarlos aquí para transparencia de colaboradores | Revisado en 1.2.0: el tablero se regenera con `tablero.py --indice` y el plan cambia por Tarea — versionarlos generaba ruido constante; el historial relevante vive en los commits de código/docs |
| Servers MCP opt-in por proyecto (`init`), `.mcp.json` del plugin vacío | `codegraphcontext` global en el plugin | Ningún harness arranca servers stdio de forma perezosa: un MCP global es un proceso en cada sesión de cada repo, se use o no |
| Manifiesto `plugin.json` raíz para Antigravity | Asumir que `gemini-extension.json` seguía sirviendo al sucesor | `agy plugin validate` exige el manifiesto raíz (verificado con agy 1.3.4): sin él, la instalación falla; Gemini CLI quedó legacy (sunset consumer 18-jun-2026, enterprise/API-key vigentes) |
| Visores HTML compañeros (`diseno_db.html` base drawDB y `architecture.html` base Archify multi-vista) compilados desde `.md` con Python stdlib | Empaquetar el editor React de drawDB o exigir JSONs con coordenadas manuales de Archify | Mantiene el `.md` como única fuente de verdad sin duplicación ni dependencias externas, soporta arquitecturas extensas mediante auto-layout por capas y drill-down de flujos, y valida sincronía en ms con `--check` (SHA-256) |
| Suite determinista CLI (`suite.py`, `nueva_fase.py`, `verificar_dod.py`, `scaffold_project.py`, `install_hooks.py`, `auditar_coherencia.py`) + GitHub Actions CI | Depender exclusivamente del LLM para crear archivos de fase, evaluar gates DoD o auditar SQL/esquemas | Desacopla las invariantes mecánicas del modelo, ahorra tokens, permite operar el ciclo completo desde terminal o CI/CD y bloquea commits inválidos con Git hooks nativos |
| Motor de inteligencia en `scripts/tablero.py` (estados `[!]`/`[-]`, grafo `Depende de:` con `--validar-deps`/`--next`, `--complejidad` y `--nota`) | Parseo lineal de checkboxes `[ ]`/`[X]` sin dependencias explícitas ni heurística de ruteo | Detecta ciclos/dependencias bloqueadas antes de despachar subagentes, sugiere el ruteo óptimo entre Nivel 2 y Nivel 3 y mantiene trazabilidad incremental en notas de ejecución |
| Gate TDD opcional en `scripts/verificar_dod.py` (`--record-red` / `--tdd`) | Exigir TDD solo por disciplina textual o imponerlo rígidamente a toda tarea documental | Habilita verificación auditable Red→Green para tareas de lógica crítica mediante recibo local sin frenar tareas de configuración o documentación |
| Verificación Activa del Orquestador ("Cero Confianza Ciega") y Auditoría en Frío obligatoria | Aprobar Sub fases/Fases por reporte verbal del especialista o dejar la Auditoría en Frío como opcional | Garantiza cero auto-aprobación: todo cierre no trivial y toda nueva Fase/plan/spec se valida contra diff real, tests re-ejecutados por un Ejecutor distinto y lectura en frío sin contexto |
| Política MCP v2 (CLI/Script primero + `"x-project-suite": {"startup": "off"}` bajo demanda) y compactación de descripciones `always-on` (<= 200 chars/skill, `< 5500` chars totales) | Activar servidores MCP pesados (`enabled: true`) en cada sesión y mantener descripciones frontmatter extensas con referencias incrustadas | Reduce drásticamente el overhead de tokens `always-on` en el catálogo de skills, evita procesos/tools MCP ociosos mediante carga perezosa / Tool Search y prioriza CLIs deterministas (`npx playwright test`, `scripts/suite.py`) |
| Hardening operativo v1.9.2 (candados multi-sesión `locks.py`, atribución de rojos `--atribuir-rojos`, mutaciones `mutar.py`, `.project-suite/config.json`, commits `git commit -F` y PRs sin `--delete-branch` ni ruptura de apilados) | Ejecución concurrente sin lock, commits `-m "..."` vulnerables a backticks en shell y `--delete-branch` automático | Evita colisiones de `pytest` entre sesiones, protege ramas protegidas y PRs apilados (`gh pr list --base` + `MERGED`), elimina expansiones de shell en commits y estandariza handoffs N2→N1 con `plantilla-entrega.md` |
| Fase 16 v1.10.0: skill `orquestador` (23ª skill, modos `orquestador`/`directo` + `/clear`), preset Antigravity `neon -> hydrogen -> flash` (`agy -p --model` / `invoke_subagent`), invariantes verificables PDD-Kit, regla `klav` (cero exposición de `.env`) y `scripts/mcp_audit.py` (`suite.py mcp-audit`) | Dejar el modo de sesión implícito, mantener preset Antigravity desactualizado, mezclar invariantes críticos dentro de E2E, permitir lectura de `.env` y carecer de auditoría de tokens MCP | Estandariza el arranque de sesión (`orquestador` vs `directo`) con nombres cortos y limpieza `/clear` post-fase, alinea modelos Gemini 4, separa invariantes críticos verificables por propiedades/`mutar.py`, prohíbe exponer secretos al contexto del LLM y mide el ahorro de tokens MCP con `agy mcp disable/enable` |
| Fase 17 v1.11.0: Prompt Cache estático por modo (estado de sesión al final), modo `delegacion-total`, Blind Adversarial Review (`/review --blind`, Juez A + Juez B), skill `triage-repo` de solo lectura (`scripts/triage_repo.py`) y `scripts/repo_map.py` / `suite.py map` CLI-first con Engram opcional | Interpolar track y tools dentro del prefijo del ruleset, revisión ciega en el mismo contexto del autor, triaje manual de issues/PRs y memoria estructural dependiente de un MCP | El prefijo byte-idéntico mantiene el hit de prompt cache; el doble juez con contexto limpio separa Bloqueantes de Sugerencias; el triaje es determinista y no muta GitHub sin confirmación; la estructura del código se consulta por CLI y Engram queda como memoria episódica opcional complementaria a Codegraph/`bitacora` |
| Fase 18 v1.12.0: `@ui-sdk` opt-in (`ui-sdk.dev`, `createAgent` + WebMCP) preguntado en `/init` y documentado en `frontend-standards`, y hooks híbridos tri-harness (`PreToolUse`, `PostToolUse`, `Stop`) con motor único `hooks/project-suite-guardrails.js` + adaptadores para Claude Code, Antigravity (`hooks.json` raíz) y OpenCode | Instalar `@ui-sdk` por defecto como sustituto de `shadcn/ui`/Playwright, y duplicar la lógica de guardas por arnés | `@ui-sdk` es una alternativa opt-in para primitivas headless complejas y Agent Bridge, sin reemplazar `npx playwright test`; un solo motor determinista con protección anti-bucle (`stop_hook_active` / `continuationActive`) evita divergencia entre arneses y mantiene el opt-in por repo |
| Fase 19 v1.13.0: aterrizaje v1.12.1 en Antigravity (CLI N3 `agy -p --model flash`, `EnableSubagentTools` para `invoke_subagent`) y Orca (`--model` explícito, worker N2 vs N3), más Unhobbling (poda de boosters verbales apoyada en los hooks deterministas de Fase 18) | Mantener el texto always-on como ritual verbal y despachos multi-harness sin modelo explícito | Los hooks refuerzan los gates por código, así que el texto fija criterios: flexibilidad `N1 → N3` en tareas simples, Auditoría en Frío acotada y presupuesto `always_on_chars <= 15500` verificable por censo |
| Fase 20 v1.13.1: skill `frontend-design` (25ª skill) con vocabulario compacto `pbakaus/impeccable` (Apache-2.0) y referencias progresivas para UI y reportes HTML | Extender `frontend-standards` con el vocabulario completo o copiar la implementación de Impeccable | Un vocabulario corto y accionable (critique/polish/distill) con referencias bajo demanda mejora el diseño sin inflar la superficie always-on (`always_on_chars <= 15500`) ni arrastrar código ajeno más allá de la atribución Apache-2.0 |
| Fase 21 v1.14.0: motor unificado nativo CodeGraph (`code_graph.py`) + memoria graph-aware (`memory_store.py`, `memory migrate` desde `docs/logs/log.md`) CLI-primero vía `suite.py graph/memory`, MCP ligero propio `project_suite_mcp.py` (`project-suite-ctx`, 4 tools *progressive disclosure*, `startup: off`) y scopes `memory.scope`/`graphScope` en `.project-suite/config.json` | Depender de `codegraphcontext` (uvx/kuzu, ~250 MB RSS) y de `engram` externos como MCP siempre residentes | Un solo motor stdlib propio elimina procesos residentes y tokens fijos por turno (0 MB RAM, 0 tokens), reutiliza la bitácora versionada como fuente de verdad migrable y deja `playwright` como único MCP externo opt-in para web/UI |
| Fase 27 v1.15.0: inspector CDP 0-deps `browser_check.mjs` y gate visual diferencial en `verificar_dod.py` | `@playwright/mcp` como oferta de inspección por defecto y evidencia visual en toda tarea | CDP bajo demanda evita ~5.082 tokens de schema por sesión; la evidencia visual se exige solo si el diff modifica UI, manteniendo `npx playwright test` para suites E2E propias |
| v1.19.0: resolver scripts del repo y, si faltan, los del plugin; "sin comprobar" como tercer resultado visible | Copiar los scripts a cada repo consumidor, o seguir omitiendo en silencio lo que no se puede mirar | Las copias envejecen por separado; un PASS que no miró el tablero da confianza falsa |
| v1.20.0: mediciones en un JSONL versionado de solo agregar, con la vigencia derivada de `reemplaza` y `merge=union` | Un informe por Fase, una base SQLite o editar el valor en su línea | Se consulta sin leer informes, git guarda la historia, dos ramas se unen sin conflicto de texto y el doble vigente se detecta |
