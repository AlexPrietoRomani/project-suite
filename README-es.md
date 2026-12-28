<h1 align="center">project-suite</h1>

<p align="center">
  <em>Planifica en documentos primero. El código sigue al plan, nunca al revés.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-1.21.2-111111?style=flat-square" alt="Version">
  <img src="https://img.shields.io/badge/npm-@alexprietoromani%2Fproject--suite-CB3837×style=flat-square" alt="paquete npm">
  <img src="https://img.shields.io/badge/works%20with-Claude%20Code%20%7C%20opencode%20%7C%20Antigravity%20%7C%20Codex-111111?style=flat-square" alt="Works with Claude Code, opencode, Antigravity and Codex">
  <img src="https://img.shields.io/badge/skills-25-111111?style=flat-square" alt="25 skills">
  <img src="https://img.shields.io/badge/commands-8-111111?style=flat-square" alt="8 comandos">
  <img src="https://img.shields.io/badge/scripts-25%20stdlib-111111?style=flat-square" alt="25 scripts Python stdlib">
  <img src="https://img.shields.io/badge/license-MIT-111111?style=flat-square" alt="MIT license">
</p>

<p align="center"><a href="README.md">English</a></p>

---

Le pides una feature a un agente sin este plugin: escribe el código directo, marca la tarea como hecha, y tres semanas después nadie recuerda por qué existe esa decisión de arquitectura ni si los tests que dice tener realmente corrieron.

Con project-suite, ese mismo pedido primero se convierte en una Fase con Sub fases y Tareas en un documento — y el checkbox `[X]` solo se marca cuando `verificar-dod` confirma que los tests pasaron.

## Antes / después

**Sin el plugin**, "agrega login social" se convierte directo en código: el agente elige un proveedor, escribe el endpoint, y sigue. Nadie decidió eso, nadie lo documentó, y si el enfoque estaba mal ya hay tres archivos que revertir.

**Con `nueva-fase` + `construir`:**

```
Fase 4 — Autenticación social
  SF4.1 — Integración OAuth (Google + GitHub)
    T4.1.1 — Endpoint de callback OAuth
      AC: redirige con token válido; rechaza state inválido
      Test unitario: valida firma del state parameter
      Test de simulación de usuario: login completo end-to-end
```

El plan se escribe y se aprueba **antes** de que exista una línea de código. `construir` despacha un subagente por Tarea, cada uno cierra con `testear` + `verificar-dod` — y solo entonces el checkbox pasa a `[X]`.

## Cómo funciona

```mermaid
flowchart LR
    INIT["init"]:::cmd --> ESP["especificar (brainstorm-first)"]:::doc
    ESP --> PLAN["planificar"]:::doc
    PLAN --> CONSTR["construir (subagente por Tarea)"]:::loop
    CONSTR --> TEST["testear"]:::loop
    TEST --> DOD["verificar-dod"]:::loop
    DOD --> COH["auditar-coherencia"]:::loop
    COH --> COMMIT["semantic-commit → pull-request"]:::git
    COMMIT --> BIT["bitacora (ante incidente)"]:::doc
    NUEVA["nueva-fase (todo cambio)"]:::cmd -.->|"gate"| PLAN

    classDef cmd fill:#8B5CF6,stroke:#6D28D9,color:#FFFFFF;
    classDef doc fill:#3B82F6,stroke:#1D4ED8,color:#FFFFFF;
    classDef loop fill:#22C55E,stroke:#15803D,color:#06310F;
    classDef git fill:#EAB308,stroke:#A16207,color:#1F2937;
```

1. **`init`** arranca el proyecto: entrevista de diseño tipo brainstorming (una pregunta a la vez, gate de aprobación) → `docs/` desde plantillas → `CLAUDE.md`/`AGENTS.md` con las reglas → `.gitignore`.
2. **`nueva-fase`** es el gate de todo cambio posterior: antes de tocar código, evalúa si la feature necesita una Fase nueva y la redacta con sus Tareas y tests.
3. **`construir`** ejecuta el plan: un subagente por Tarea, contexto acotado, cierra con `testear` (crea y corre los dos niveles de test obligatorios) + `verificar-dod` (el gate real — sin verde, no hay `[X]`).
4. **`auditar-coherencia`** detecta cuando el código se desvía de `architecture.md`/`diseno_db.md`. **`bitacora`** registra incidentes para no repetir el mismo bug dos veces.
5. Todo commit pasa por `semantic-commit`; todo PR, por `pull-request` — nunca push directo, nunca `--no-verify` sin permiso explícito.

Los documentos viven en `docs/` dentro de tu repo (auditables), en el idioma que elijas (`es | en`). Los archivos de trabajo (`docs/task/`, `docs/plan/`, `docs/logs/`, `CLAUDE.md`, `AGENTS.md`) quedan **locales por defecto** — no se versionan salvo que lo pidas al iniciar. Por eso una worktree los recibe por copia y los devuelve con `tablero.py --sync`, no por merge.

### Hooks híbridos (tri-harness)

Desde **1.12.0**, un único motor Node determinista (`hooks/project-suite-guardrails.js`) alimenta los cuatro hooks compartidos por Claude Code (`hooks/hooks.json`), Antigravity (`hooks.json` en la raíz) y OpenCode v1/v2 (`.opencode/plugins/project-suite.mjs`):

- **`SessionStart`:** inyecta el recordatorio ambiental de modo al iniciar la sesión (motor compartido, adaptado por harness).
- **`PreToolUse` — `protectSpecs`:** bloquea escrituras a las specs aprobadas (`description_proyecto.md`, `architecture.md`, `diseno_db.md`) cuando ya existe plan; cuando apruebas un cambio, `especificar` y `/nueva-fase` abren `.project-suite/permiso-specs` por 2 horas. `PROJECT_SUITE_ALLOW_SPEC_EDIT=1` desactiva la guarda.
- **`PostToolUse` — `postEditLint`:** corre `ruff check --no-fix` sobre `.py` (solo lo nuevo respecto de `HEAD`) y `cargo clippy` sobre `.rs`, omitiéndose en silencio si la herramienta no está instalada.
- **`Stop` — `stopGate`:** avisa o bloquea ante tablero o `architecture.html` desactualizados; se configura como `off` / `warn` / `block` en `.project-suite/config.json`, con protección anti-bucle (`stop_hook_active` / `continuationActive`).

- **El indexador respeta `.gitignore` (1.15.1):** dentro de un repo git, `code_graph.py` indexa solo lo que git conoce (`git ls-files -co --exclude-standard`), omitiendo carpetas ignoradas y `.claude/worktrees/`; fuera de git recorre el disco como antes.
- **Recorrido git-aware extendido (1.15.2):** el mismo recorrido git-aware que respeta `.gitignore` y excluye worktrees se extiende ahora a `repo_map.py`, `auditar_coherencia.py`, `memory_store.py` y `code_graph.py`; se resincroniza `architecture.html`.
- **Reindexado completo (1.17.1):** `code_graph.py index --force` / `--rebuild` ignora `mtime`/`sha256` para reconstruir todo, y el indexador se reindexa automáticamente por completo cuando cambia `extractor_version` en `meta`; ahora se indexan las llamadas dentro de template strings, los genéricos de TypeScript se distinguen de las aristas `RENDERS`, y `ctx_graph action=find` ordena por ranking consultas multi-palabra que coinciden con sub-tokens `snake_case`/`camelCase`.
- **Tope de tiempo del hook de contexto por prompt (1.17.2):** para activar el hook opt-in `UserPromptSubmit`, pon `hooks.promptGraphContext: true` y `hooks.promptGraphContextTimeoutMs: 500` en `.project-suite/config.json`; el hook lee directamente `.project-suite/codegraph-prompt-index.json` (sin Python) y se detiene en ese tope de tiempo.

### 1.21.2 — el visor se actualiza sin abrir ventanas en Windows

- Al editar un `.md` o cerrar el turno ya no aparece una consola, tampoco con un entorno virtual: el visor se genera con `pythonw.exe`. Si ese Python no lo trae, se usa `python.exe` como antes.

### 1.21.1 — arreglos del visor, la auditoría, el tablero y la memoria

- **Portada:** separa las diferencias reales, en rojo, de las tablas que no se pueden comprobar: las que se crean desde R, Python o JavaScript, y las que varias bases tienen con el mismo nombre y columnas distintas.
- **Visor:** el menú incluye los títulos dentro de una cita o una lista, en el celular la lista de archivos se pliega al abrir un documento y un diagrama de tablas muy grande abre ajustado al ancho.
- **Auditoría de coherencia:** reconoce la ruta completa de cada script, ya no confunde `.json` con `.js` y dice cuándo no comparó ninguna tabla.
- **`tablero.py --partir`:** revisa todo antes de escribir, acepta `Fase F24` y no cambia los estados.
- **Memoria:** `migrate` lee también `## fecha · producto — título` y no repite incidentes guardados con el título recortado. `memory_store.py delete <L|G><n>` borra una sola entrada, con respaldo previo y `--dry-run`.

### 1.21.0 — un solo visor para toda la documentación

- **`docs/index.html`** (`python scripts/render_docs.py`): una página sin internet con todos los `.md` de `docs/`, para PC y celular. Portada, flujos, tablas, decisiones, documentos y búsqueda.
  Lo que no sigue la plantilla se muestra tal cual y la portada lo dice. No entran los `.md` que git ignora, salvo que los ignore todos.
- **Siempre al día:** si el repo ya tiene ese visor, editar un `.md` o un `.sql` y cerrar el turno lo actualizan en segundo plano, en Claude Code y Antigravity. `verificar-dod` lo pone al día también tras un `git pull`.
- **Documentos y código:** la portada dice qué se comparó, qué difiere en los dos sentidos y qué no se pudo comparar.
- **Aviso de capturas:** si el cambio toca una pantalla, `verificar-dod` avisa cuando faltan las capturas de PC y celular o la nota de qué se miró. No cambia el veredicto. `browser_check.mjs` acepta `--viewport 375x812`.
- Los comandos y visores anteriores siguen funcionando igual.

### 1.20.5 — dos arreglos: cierre con pytest y visor de arquitectura vacío

- El Definition of Done ya no falla en un repo cuyas pruebas pasan cuando una de ellas cambia de carpeta y después importa un módulo de la raíz. Ahora llama a `python -m pytest tests` sin tocar la ruta de módulos. Dos límites conocidos, que en la 1.20.4 no daban FAIL. Si una prueba o un `conftest.py` importa un módulo suelto de `tests/` y existe `tests/__init__.py`, la prueba está en una subcarpeta o usas `--import-mode=importlib`, pytest puede no encontrarlo: el cierre da FAIL y nombra el módulo. Impórtalo como `tests.ayuda` en vez de `ayuda`; si tienes instalado otro paquete llamado `tests`, crea también `tests/__init__.py`. No lo resuelvas poniendo `tests` en `pythonpath`: esa carpeta quedaría delante de tu código y un doble de prueba podría tapar un módulo roto. Si la prueba se omite con `pytest.importorskip` y ese módulo es un archivo de `tests/`, el cierre sigue en PASS, igual que a mano, pero avisa de que puede haber quedado sin correr y dónde; para eso lee las llamadas con el nombre escrito tal cual, así que puede avisar de más o, con `--import-mode=importlib`, no avisar. Si por eso se omiten todas, el cierre da FAIL aunque a mano pytest termine sin error: sin ninguna prueba corrida no es verde. Esa regla ya existía, pero la 1.20.4 sí podía encontrar el módulo y dar PASS. Si la prueba atrapa el `ImportError` y se omite sola, no hay aviso. Y si una prueba cambia de carpeta e importa allí un módulo que se llama igual que uno de la raíz, gana el de la raíz, y uno que solo existe en esa carpeta no se encuentra; si falta el módulo, el cierre lo nombra; si se cargó el otro, no puede reconocerlo. Se corrige en la prueba con `monkeypatch.syspath_prepend(carpeta)`.
- El visor de arquitectura ya no abre vacío si el documento lleva barras invertidas o un cierre de script. Si el tuyo ya está vacío, regenéralo una vez: `--check` solo compara el `.md` y no lo detecta.

### 1.20.4 — un registro para las mediciones y una auditoría del plugin completo

- **Registro de mediciones:** `scripts/mediciones.py` guarda cada valor medido en `docs/mediciones/registro.jsonl`, versionado y solo de agregar. Un valor nuevo reemplaza al vigente de su clave y lo dice; la consulta muestra solo lo vigente. Al cerrar una Fase que declaró `**Mediciones:**`, `verificar_dod.py --tarea F05` exige esos valores. En un repo sin registro no cambia nada.
- **Sin aprobados falsos:** el Definition of Done ya no cierra un repo con código si no reconoce ninguna prueba corrida (`--sin-pruebas "<motivo>"` lo permite y queda en el recibo), ni acepta una evidencia RED de un comando que no corrió ninguna, ni una prueba visual que no sea una inspección real. `mutar.py` dice "sin veredicto" en vez de contar un mutante muerto cuando nada corrió, y restaura el archivo si lo interrumpen.
- **Sin trabajo perdido:** sincronizar dos worktrees de Fase conserva ambos índices, cerrar una worktree conserva sus datos si git se niega, los bloqueos resisten un PID reutilizado, los git hooks instalados ya no bloquean repos sin los scripts del plugin y `memory prune` marca solo lo que de verdad desapareció.
- **Guarda de specs:** protege también repos con varios planes y archivos editados desde una subcarpeta. Un cambio aprobado pasa con `.project-suite/permiso-specs` (2 horas).
- **Identidad de git:** cada subagente recibe el aviso de no correr `git config` en una worktree, donde cambia la identidad de todo el repo.
- **Comandos que funcionan como están escritos:** `init` declara el MCP con la ruta del plugin, `construir` ya no junta opciones excluyentes, y `suite.py html` y `status` miran tu repo en vez del plugin.

### 1.19.6 — páginas que se entienden y menos pausas

- `frontend-design` parte de quién lee (gerencia, técnico, uso diario, público) y de cuánto vive la página: conclusión primero, títulos que afirman, figuras para gerencia, tablas y mediciones para técnicos, y el detalle completo plegado.
- En Claude Code, el agente comprueba los avisos de otros agentes en vez de pararse por ellos, y termina todo lo pedido sin aflojar los gates. Los subagentes parten los comandos lentos y los corren a la vez.
- El orquestador aclara qué versión abren los alias `opus` y `sonnet`.

### 1.19.5 — el grafo conserva sus enlaces al editar

- En la 1.19.4, al editar un archivo el grafo perdía las llamadas a sus funciones hechas con alias o con import de ruta con puntos, y `dead-code` las daba por muertas. La actualización por archivo deja ahora los mismos enlaces que rehacer el índice, y un índice dañado por la 1.19.4 se repara solo en la siguiente consulta.

### 1.19.4 — `scripts/` empaquetado en npm

- **v1.19.4:** el paquete npm ahora incluye `scripts/` para OpenCode v2 (tarball limpio: sin `__pycache__`, `.pyc` ni `test_*.py`); `sync_file` resuelve en tiempo acotado `O(archivo)` y `ctx_graph action=find` no devuelve ruido por sub-tokens en consultas de identificador único.

### 1.19.3 — paridad de hooks entre harnesses

- Antigravity recibe los mismos hooks: `PreInvocation` entrega el recordatorio de `/modo` y `promptGraphContext`, y `PreToolUse` sobre `invoke_subagent` inyecta `reglas.md` en los subagentes. OpenCode v1/v2 entrega `promptGraphContext` en los eventos `context` y `reglas.md` en la tool `task`.

### 1.19.2 — fuentes originales en cada encargo y enlaces fiables en el grafo

- Los especialistas y ejecutores reciben las fuentes de la tarea (ruta y sección, o las palabras del usuario), no solo el resumen del Orquestador. Si una fuente contradice el encargo, se detienen y avisan, y la entrega lista las fuentes leídas.
- Grafo de código: una llamada solo se enlaza si algo la respalda (un import, el mismo archivo o un nombre único en ese lenguaje). `lista.append()` o `subprocess.run()` ya no apuntan a una función homónima del repo. Las que podrían ser de varios símbolos salen como `sin confirmar` en `callers` e `impact`, y `dead-code` omite esos nombres. El índice se rehace solo una vez, en la primera consulta.

### 1.19.1 — auditoría de prompts

- **Comandos que funcionan:** las skills llamaban a `browser_check.mjs <url> inspect`; el script espera `inspect <url>`.
- **Sin contradicciones:** dónde vive el tablero, el modelo del ejecutor externo, los cambios pequeños del Orquestador y qué da por bueno `/review` se leen igual en todas partes.
- **Tono más llano:** los standards, `semantic-commit` y `pull-request` conservan todas sus reglas sin gritar; las tools MCP dicen cuándo usarlas.

### 1.19.0 — funciona en repos que no llevan los scripts del plugin

- **Cierre honesto:** `verificar_dod.py` y el gate de cierre comprueban el tablero con la herramienta del repo (`boardTool`) o, si no tiene, con el `tablero.py` del plugin. Lo que no se puede comprobar se nombra (`PASS con N sin comprobar`), nunca cuenta como verde. El recibo guarda commit, árbol limpio, comando, conteo de tests y duración.
- **Recordatorio adaptado al repo:** solo nombra los documentos que existen y dice dónde están los scripts del plugin.
- **Menos ruido:** `ruff` tras editar solo reporta lo que tu cambio añade sobre `HEAD`, y los hooks ignoran archivos de fuera del repo y repos sin project-suite.
- **Reglas del repo:** `.project-suite/reglas.md` llega a cada sesión y, con el hook nuevo `SubagentStart` (Claude Code), a cada subagente. `semantic-commit` obedece una prohibición escrita de coautoría.
- **Pendientes:** las líneas abiertas de `.project-suite/pendientes.md` (`- [ ] 2026-01-31 — texto`) salen al abrir sesión, primero las vencidas.
- **Respaldos:** el plan y el tablero se copian a `.project-suite/respaldos/` antes de cada edición (las últimas 20 por archivo).
- **Worktrees:** heredan modo, configuración y reglas; `tablero.py --cerrar-worktree` quita una solo si no se pierde nada, y nunca borra la rama.
- **`locks.py --global`** da un solo turno a todos los repos de la máquina; `--status` dice quién lo tiene.
- **`doctor.py`** diagnostica un repo; `--activar` enciende project-suite sin crear documentos.
- **La búsqueda en memoria** pasa a coincidencias parciales, y lo dice, cuando ninguna memoria tiene todas las palabras.
- **`delegacion-total`** deja al Orquestador hacer cambios pequeños y claros de 1 o 2 archivos.

- **Modelos por defecto:** Claude orquesta con `opus` (Opus 5.6) y usa `sonnet` (Sonnet 5.6) como especialista; el especialista de Antigravity pasa de `hydrogen` a `helium` (`gemini-helium-medium`).

### 1.18.0 — lecciones e incidentes en la memoria global

- **`bitacora` escribe en la memoria global** (`~/.project-suite/memory.db`) en vez de `docs/logs/log.md`. Los `log.md` existentes quedan como historial de solo lectura; los proyectos nuevos ya no lo crean.
- **CLI de `memory_store.py`:** salida UTF-8 en Windows, `save --body-file`, y `search` muestra el repo de cada resultado (`id | score | kind | hops | repo_id | título`).
- **`migrate` ya no omite en silencio:** reporta `unrecognized` / `unrecognized_titles`, no archiva un log con encabezados sin importar e ignora la entrada de ejemplo de la plantilla.

### 1.17.0 — paridad CodeGraph: cobertura completa de TypeScript/Astro, búsqueda de código y contexto opt-in por prompt

- **Cobertura completa de TypeScript y Astro en `code_graph.py`:** `const` arrow/function, métodos, tipos/interfaces/genéricos/`import type`, frontmatter y `<script>` de `.astro`, y render `<Componente>` como arista `RENDERS`.
- **Callbacks dinámicos básicos pasados por nombre** (`arr.map(f)`, `addEventListener`, `setTimeout`) registrados como aristas `CALLS` con `via=callback`.
- **Nueva acción `ctx_graph action=find`** (FTS5 + nombre exacto/prefijo/subcadena) que devuelve símbolo, tipo, `archivo:línea`, `callers_count` y código acotado.
- **Hook opt-in `UserPromptSubmit`** (`hooks.promptGraphContext: true` en `.project-suite/config.json`, apagado por defecto) que inyecta hasta 5 símbolos relevantes (`<= 1500` chars, `< 300 ms`).

### 1.16.0 — grafo vivo, fragmentos de código fuente, migración segura y soporte de worktrees

- **Recorrido git-aware (`git ls-files -z -co --exclude-standard`):** `code_graph.py`, `repo_map.py`, `auditar_coherencia.py` y `memory_store.py` recorren solo los archivos que git conoce (delimitados por NUL, así que rutas con espacios o saltos de línea sobreviven), omitiendo archivos ignorados por `.gitignore` y otras worktrees; fuera de un repo git, recurren al recorrido del disco.
- **Grafo vivo, automático:** el hook post-edición (`postEditLint`, `< 1s` por archivo, opt-in cuando existe `.project-suite/codegraph.db`) mantiene el grafo fresco al editar, y `project_suite_mcp.py` sincroniza de forma incremental al detectar un cambio de `HEAD` (cambio de rama, pull, rebase).
- **`ctx_graph` devuelve código fuente:** cada resultado trae ahora un fragmento acotado (firma + primeras 12 líneas con números de línea); el parámetro opcional `full` devuelve más, respetando un tope de tokens con aviso de truncado cuando se alcanza.
- **Migración de memoria segura:** `memory_store.py migrate` nunca toca `log.md` sin `--archive`; `--dry-run` lista las entradas que importaría más las entradas de `.gitignore` y el `.project-suite/config.json` que escribiría, así que la migración se puede revisar antes de cambiar nada.
- **Worktrees y versión dinámica:** soporte de worktrees con `--root .` (ver «Usar `project-suite-ctx` desde una worktree git» en Servidores MCP), y el servidor MCP reporta un `SERVER_VERSION` dinámico en lugar de uno fijo.

### 1.15.0 — motor unificado nativo (`code_graph.py` + `memory_store.py`), verificado en 4 harnesses

project-suite trae su propio motor en Python stdlib — sin dependencias externas de `codegraphcontext`/`engram`:

- **`scripts/code_graph.py` + `scripts/memory_store.py`:** grafo de código y memoria graph-aware con SQLite (WAL) + FTS5, CLI-first vía `python scripts/suite.py graph ...` y `python scripts/suite.py memory ...`. `python scripts/suite.py memory migrate` importa un `docs/logs/log.md` existente al almacén.
- **MCP opcional `project-suite-ctx`** (`scripts/project_suite_mcp.py`): 4 tools de *progressive disclosure*, `depth=1` por defecto en `callers`/`callees`, y `"x-project-suite": {"startup": "off"}` (una convención del plugin — opencode lo sincroniza a `enabled: false`, pero **Claude Code no la respeta**, así que el servidor MCP arranca igualmente con la sesión). La vía CLI cuesta 0 tokens fijos por turno.
- **Verificado con clientes reales en los 4 harnesses:** Claude Code OAuth (Haiku + Opus), Codex (Luna `3/3`), Antigravity (Hydrogen + Neon, con tap MCP server-side que prueba el `tools/call`), y OpenCode v2 (Muse Ember 1.1 Free).

Medido en `bench-motor` (misma máquina, fixture determinista; cifras literales de su informe):

| Métrica | project-suite | Rival | Ratio |
|---|---|---|---|
| Tokens-in, Codex — tarea de grafo (TG) | 37.864 | 119.170 (CodeGraphContext) | 3,1× menos |
| Tokens-in, Codex — tarea de memoria (TM) | 43.153 | 78.941 (Engram) | 1,8× menos |
| RAM residente MCP en reposo | 22,6 MB | 263,9 MB (CodeGraphContext) | 11,7× menos |
| Indexación cold, corpus real (`project-suite`) | 0,42 s | 7,61 s (CodeGraphContext) | 18× más rápido |
| Query de memoria in-process | 1,6–1,8 ms | 3,567 ms (Engram MCP) | ~2× más rápido |

**Catálogo en 1.15.0:** 25 skills (incluyendo `frontend-design`, abajo), 8 comandos, 4 hooks tri-harness (`SessionStart`, `PreToolUse`, `PostToolUse`, `Stop`) y 25 scripts Python stdlib bajo `scripts/`.

### 1.15.0 ? inspector CDP y gate visual diferencial

`node scripts/browser_check.mjs` (también `python scripts/suite.py browser`) ofrece inspección CDP, flujos y capturas bajo demanda, sin dependencias. Es 4,7× más barato y usa 37× menos tokens que `@playwright/mcp`; `npx agent-browser diff screenshot` es opcional para diff por píxeles. `verificar_dod.py` solicita `--visual-evidence <archivo>` solo si el diff modifica archivos UI. `npx playwright test` queda para suites E2E propias del proyecto.

## Visores HTML Interactivos Offline (drawDB + Archify)

Las especificaciones no son texto plano muerto. Cada especificación técnica generada con `especificar` compila automáticamente dos visores HTML interactivos y 100% offline compañeros (cero dependencias externas, archivos autocontenidos y verificables con `--check` mediante hash SHA-256):

- **`docs/db/diseno_db.html` (`scripts/render_db_html.py` — estilo drawDB):** Lienzo Entidad-Relación (ER) interactivo con paneo y zoom, inspector de tablas y columnas en tiempo real, definiciones de tipos (SQLite, PostgreSQL, MySQL), significado conceptual de PKs, políticas de escritura y matriz CRUD completa por componente.
- **`docs/architecture/architecture.html` (`scripts/render_arch_html.py` — estilo Archify):** Explorador blueprint multi-vista con soporte para C4 Contexto, C4 Contenedor, mapa maestro de flujos, diagramas de secuencia, invariantes por flujo y buscador interactivo de decisiones arquitectónicas (ADRs).

Ambos visores se compilan determinísticamente usando la biblioteca estándar de Python (`render_db_html.py` y `render_arch_html.py`). Cualquier cambio en el Markdown fuente invalida el hash embebido, permitiendo que CI y los gates (`verificar-dod`, `auditar-coherencia`) detecten drift inmediatamente:

```bash
python scripts/render_db_html.py --check docs/db/diseno_db.md
python scripts/render_arch_html.py --check docs/architecture/architecture.md
```

## Varios planes en un mismo repo (tracks)

Un repo puede tener **varios planes con propósitos distintos** —un pipeline por cartilla, un servicio
por dominio—, cada uno con su propia Fase 0. Cada plan es un **track**.

**Un solo plan** (el caso por defecto, sin ninguna configuración):

```
docs/plan/plan_maestro.md
docs/task/tareas.md          ← portada + índice
docs/task/fases/F00-*.md     ← una Fase por archivo
```

**Varios planes** — una carpeta por track:

```
docs/plan/<track>/plan_maestro.md
docs/task/<track>/tareas.md
docs/task/<track>/fases/F00-*.md
```

Los tracks **son** los directorios bajo `docs/plan/` que contienen un `plan_maestro.md`: no hay
registro que pueda quedar desincronizado del disco. El activo se persiste en `.project-suite/track`.

### El tablero va partido

`tareas.md` es portada e índice; **cada Fase vive en su propio archivo** bajo `fases/`. Un tablero
monolítico llega a decenas de miles de líneas, y entonces abrirlo para mirar una Sub fase carga todo
y dos sesiones que lo editan se pisan. `scripts/tablero.py` mantiene la estructura:

| Flag | Qué hace |
|---|---|
| `--rutas` | Imprime en JSON las rutas del track activo. Es la única fuente de verdad de dónde vive cada cosa. |
| `--tracks` | Lista los tracks del repo. |
| `--indice` | Regenera el índice de la portada leyendo `fases/` y actualiza los roll-ups. |
| `--rollup` | Calcula y actualiza en cascada los checkboxes de Tareas, Subfases y Fases. |
| `--verificar` | Sale con 1 si el índice o los roll-ups quedaron viejos (lo consume `verificar-dod`). |
| `--partir` | Migra un tablero monolítico existente a `fases/`, dejando un `.bak`. |
| `--worktree FNN[/SFx.y]` | Crea rama y worktree para esa Fase o Subfase, con scope acotado y documentos aislados. |
| `--sync` | Devuelve esos documentos al repo principal con roll-up automático, sin pisar cambios externos. |
| `--cerrar-worktree NOMBRE` | Quita una worktree solo si no se pierde nada; nunca borra la rama. |

### Worktree por Fase

`docs/plan/` y `docs/task/` están gitignorados a propósito, así que **git no los lleva** a una
worktree: `/fase F7` los copia, y solo los de esa Fase. Al cerrar cada Sub fase, `--sync` los
devuelve al repo principal — el plan vuelve a main por sync, no por merge, para que una rama larga
no deje a main con un plan mentiroso.

### El plan se corrige solo

Al cerrar cada Sub fase, `construir` contrasta lo aprendido contra las Sub fases pendientes de la
misma Fase y las reescribe si hace falta, insertando las Tareas correctivas **dentro de la Fase en
curso** —nunca como una Fase nueva al final— y marcando cada bloque tocado con
`> ⟳ Ajustado en SF{x.y} — <motivo>`. Siempre avisa; solo pide permiso si el ajuste cambiaría el
entregable global de la Fase.

## Motor CLI Determinista y Gobernanza

`project-suite` no delega las invariantes mecánicas exclusivamente en el criterio del LLM. Incluye herramientas CLI deterministas y sin dependencias externas (100% Python stdlib) bajo `scripts/` para gobernar el repositorio, validar gates de calidad y operar desde la terminal o CI/CD — incluyendo el motor nativo de grafo/memoria:

| Script | Responsabilidad | Comandos / Flags Clave |
|---|---|---|
| `scripts/suite.py` | CLI unificado de gobernanza del proyecto. Punto de entrada único para mantenimiento y verificación. | `status`, `validate`, `sync`, `audit`, `hooks`, `dod`, `mcp-audit`, `graph`, `memory` |
| `scripts/code_graph.py` | Grafo de código nativo (SQLite WAL, solo stdlib). | `index`, `callers`, `callees`, `impact`, `path`, `dead-code` |
| `scripts/memory_store.py` | Almacén de memoria graph-aware (SQLite + FTS5, solo stdlib); importa un `docs/logs/log.md` heredado. | `search`, `detail`, `migrate`, `prune` |
| `scripts/project_suite_mcp.py` | Server MCP ligero opcional `project-suite-ctx` (4 tools, `startup: "off"`). | server stdio, `--root .` |
| `scripts/doctor.py` | Diagnóstico del repo y activación mínima sin scaffolding. | `--activar [modo]` |
| `scripts/scaffold_project.py` | Scaffolder determinista de proyectos spec-driven. Genera plantillas, reglas y configuración. | `--visibility`, `--agent`, `--orchestration`, `--stack`, `--rules` |
| `scripts/nueva_fase.py` | Generador determinista de nuevas Fases. Crea `fases/FNN-slug.md`, actualiza `plan_maestro.md` y regenera el índice sin drift. | `--title`, `--objetivo`, `--subfases` |
| `scripts/verificar_dod.py` | Gate determinista de Definition of Done. Corre tests, sintaxis de Python, sincronía de documentos, tablero y mediciones declaradas, y emite recibos JSONL auditables; cobertura y lint salen como sin comprobar. | `--tarea`, `--test-cmd`, `--tdd`, `--json` (emite en `docs/logs/recibos/`) |
| `scripts/mediciones.py` | Registro único de valores medidos (`docs/mediciones/registro.jsonl`): solo agrega, un valor vigente por clave. | `agregar`, `consultar`, `verificar` |
| `scripts/auditar_coherencia.py` | Auditor estático de drift entre `architecture.md`/`diseno_db.md` y el código/SQL real. | `--strict`, `--fix` |
| `scripts/log_index.py` | Índice de `Cues` transferibles y clasificación `DOM` (dominio) vs `INV` (invariantes) en un `docs/logs/log.md` heredado (base Harness²). | `--resumen`, `--formato json` |
| `scripts/install_hooks.py` | Gestor nativo de Git Hooks (`pre-commit` y `pre-push`) con escáner de secretos y artefactos prohibidos. | `--check`, `--uninstall` |

## Orquestación Jerárquica en 3 Niveles

Project-suite coordina la ejecución mediante una jerarquía de 3 niveles (`Orquestador -> Especialista -> Ejecutor`), gobernada por `.project-suite/orchestration.json`. Desde 1.13.0 el flujo es deliberadamente *unhobbled*: los hooks deterministas refuerzan los gates por código, así que el texto always-on fija criterios, no rituales — se permite el despacho directo `N1 -> N3` (o un worker único) en tareas simples de 1–2 archivos, la Auditoría en Frío se acota al cierre de Sub fase/Fase, un ejecutor N3 externo es opt-in (`executorExterno`, default `null`, solo trabajo no sensible), el despacho Antigravity es nativo (`EnableSubagentTools`, `agy -p --model ...`), los workers de Orca se lanzan con `--model` explícito, y la superficie always-on se mantiene dentro de presupuesto (`always_on_chars = 14295 / 16000`):

```mermaid
flowchart TD
    N1["Nivel 1: Orquestador\n(opus | sol | neon)\nVisión global • Digiere fases • Cero código directo"]
    N2["Nivel 2: Especialistas\n(sonnet | terra | helium)\nfront • back • db • qa • docs • plugin\nSesión persistente (reutilizar chat, -2 para concurrencia)"]
    N3["Nivel 3: Ejecutores\n(haiku | luna | flash)\nSubagentes efímeros • 1 tarea • DoD • Reportes • Auditoría en Frío"]

    N1 -->|"delega Sub fases digeridas"| N2
    N2 -->|"desglosa en Tareas atómicas"| N3
    N1 -.->|"despacha directo (reportes / auditoría)"| N3

    style N1 fill:#1e1b4b,stroke:#818cf8,color:#e0e7ff
    style N2 fill:#0f2b38,stroke:#38bdf8,color:#e0f2fe
    style N3 fill:#062d22,stroke:#34d399,color:#ecfdf5
```

- **Nivel 1 — Orquestador:** Sesión principal del usuario. Mantiene la visión estratégica del proyecto, digiere las Fases/Sub fases antes de delegar y valida los entregables. No escribe código de aplicación directamente. Despacha Ejecutores de Nivel 3 para reportes rápidos, validaciones de DoD o Auditorías en Frío sin ensuciar su contexto.
- **Nivel 2 — Especialistas (`front`, `back`, `db`, `qa`, `docs`, `plugin`):** Sesiones persistentes por dominio que reciben Sub fases digeridas con contratos y Criterios de Aceptación (AC) acotados. Siempre reutiliza el mismo chat/sesión; solo instancia `{especialista}-2` al paralelizar tareas simultáneas del mismo dominio.
- **Nivel 3 — Ejecutores:** Subagentes rápidos, ligeros y efímeros con contexto mínimo para una sola tarea o acción atómica. Lanzados por Especialistas (para tareas pequeñas) o por el Orquestador (para reportes, DoD, Auditorías en Frío y —desde 1.13.0— despacho directo `N1 -> N3` en tareas simples de 1–2 archivos).

### Tabla de modelos por arnés

| Agente de Código | Nivel 1: Orquestador | Nivel 2: Especialista (`front`, `back`...) | Nivel 3: Ejecutor (Tareas / Reportes / Auditoría en Frío) |
|---|---|---|---|
| **Claude Code** | `opus` (Opus 5.6; `fable` opcional) | `sonnet` (Sonnet 5.6) | `haiku` *(fallback a `sonnet` para razonamiento pesado)* |
| **Codex** | `sol` | `terra` | `luna` |
| **Antigravity** | `neon` (`gemini-4-neon-medium`) | `helium` (`gemini-helium-medium`, reutilizado por `conversationId` o `agy -p --model`) | `flash` (efímero de 1 tarea, o `invoke_subagent` `pro\|flash\|flash_lite`) |
| **OpenCode** | Proveedor activo (`opus` / `sol` / `neon` / `model`) | Modelo de dominio (`sonnet` / `terra` / `helium` / `model`) | Modelo ligero (`haiku` / `luna` / `flash` / `small_model`) |

### Repositorios Privados vs. Públicos (`.project-suite/orchestration.json`)

La topología y visibilidad se configuran al iniciar con `/init` o se conmutan en vivo con `/modo orquestacion`:
- **Repositorio Privado (`visibility: "private"` -> `single-agent` por defecto):** Todo el flujo de 3 niveles corre 100% dentro del mismo agente de código activo mediante sus subagentes nativos y reutilización de sesión. Nunca invoca herramientas externas, garantizando total privacidad y compliance.
- **Repositorio Público (`visibility: "public"` -> `multi-agent-orca` si se detecta Orca):** Permite orquestar múltiples agentes de terminal (`opencode2`, `claude`, `codex`, `antigravity`) en paneles persistentes mediante `orca orchestration worker-start --keep-open` y `orca orchestration send`.
- **Modo puente sin Orca (`multi-agent-bridge`):** El contexto pasa entre agentes mediante paquetes de handoff estructurados en `.project-suite/handoffs/<especialista>.md` y branches/worktrees (`tablero.py --worktree`).

### Auditoría en Frío (Zero-Context Review)

Todo autor acumula contexto implícito y sufre de sesgo de autor: relee lo que intentó escribir en vez de lo que realmente está redactado. Antes de aprobar especificaciones (`especificar`), planes maestros (`planificar` / `/nueva-fase`) o diffs de código (`/review`), el Orquestador lanza de 1 a 3 **Ejecutores de Nivel 3** en frío (cero historial de conversación) evaluando el material bajo 3 lentes especializadas:
1. **`zoom-out` (Simplicidad y YAGNI):** Caza sobre-ingeniería, abstracciones prematuras y pregunta cómo lograr el objetivo con la mitad de piezas.
2. **`comprehension` (Lectura Literal en Frío):** Evalúa si el documento o diff es autoexplicativo sin que el revisor tenga que adivinar supuestos. Si el Ejecutor interpreta algo distinto, el documento es ambiguo y debe aclararse.
3. **`design-critic` (Fallas, Bordes e Invariantes):** Busca condiciones de carrera, fallos silenciosos, invariantes rotos y vacíos de cobertura en pruebas.

Los hallazgos se clasifican mediante la matriz de triage del Orquestador en `fix-now` (corrección inmediata antes de continuar), `fix-in-fase` (anotación en el plan como tarea futura) o `descartar` (falso positivo fuera de alcance).

## Comandos

| Comando | Qué hace |
|---|---|
| `/init [idea]` | Arranca un proyecto: entrevista de diseño → `docs/` → reglas → `.gitignore` → autoría. |
| `/nueva-fase [cambio]` | Gate spec-driven: evalúa si un cambio amerita una nueva Fase y la redacta **antes** de codear. |
| `/modo [estricto\|relajado\|delegacion-total\|off]`<br>`/modo orquestacion [single-agent\|orca\|bridge\|private\|public]` | Cambia la intensidad del recordatorio ambiental o conmuta la topología de orquestación y visibilidad en vivo. |
| `/track [slug \| nuevo <slug>]` | Lista, cambia o crea los planes (tracks) del repo. |
| `/fase <FNN \| SFx.y>` | Abre worktree y rama para una Fase o Subfase, con scope acotado y documentos aislados. |
| `/review [commit] [--blind]` | Revisa el diff actual contra el plan: detecta código sin planificar o que contradice la spec. `--blind` añade 2 jueces con contexto limpio (riesgo, estándares). |
| `/audit` | Audita TODO el repo contra `architecture.md` y `diseno_db.md`: detecta drift global. |
| `/help` | Referencia rápida de comandos y skills. |

## Skills (25)

**Documentos:** `especificar` (description + architecture + diseño DB), `planificar` (plan maestro + tareas), `bitacora` (log de incidentes), `ejecucion` (guía de arranque/deploy).

**El loop de calidad:** `testear` (crea y corre tests unitarios + simulación de usuario), `verificar-dod` (gate de Definition-of-Done con recibos auditables en `docs/logs/recibos/`), `auditar-coherencia` (drift docs↔código), `construir` (ejecuta el plan por subagentes, uno por Tarea).

**Estándares de arquitectura y lenguaje:** `frontend-standards`, `frontend-design` (diseño distintivo de producción con el vocabulario compacto de `pbakaus/impeccable`, Apache-2.0 — `critique`, `polish`, `distill` — referencias progresivas para crítica/pulido de UI, tipografía/color/layout y reportes HTML offline), `backend-standards`, `python`, `r`, `rust`, `astro`, `sql`, `ts`, `webapp`.

**Empaquetadas:** `orquestador` (modo de sesión Orquestador vs. Directo/Simple), `generar-diagramas` (Mermaid), `semantic-commit`, `pull-request`, `triage-repo`, `caveman`, `visualizar-datos`.

## Instalación

### Claude Code

```
/plugin marketplace add AlexPrietoRomani/project-suite
/plugin install project-suite@project-suite-marketplace
```

(Envía los dos comandos como prompts separados)

La app de escritorio no tiene `/plugin`. Instálalo desde la UI: Customize → el + junto a personal plugins → Create plugin and add marketplace → Add from repository → pega la URL del repo.

Pregunta al instalar: idioma de documentación por defecto (`es | en`) y si versionar los archivos de trabajo (`version_working_files`, por defecto **no**).

### opencode

El plugin trae un **contrato dual**: carga nativamente en **OpenCode v2** y **OpenCode v1** —el mismo paquete, sin configuración extra.

**OpenCode v2:**

```json
{ "plugins": ["@alexprietoromani/project-suite"] }
```

en `opencode.json` (o `cli.json`), o desde CLI: `opencode plugin add @alexprietoromani/project-suite`.

**OpenCode v1:**

```json
{ "plugin": ["@alexprietoromani/project-suite"] }
```

Un único default export (`.opencode/plugins/project-suite.mjs`) sirve a ambas APIs: v2 lee `id` + `setup(ctx)` (transforms de skill/command vía `ctx.skill.transform` / `ctx.command.transform`, hooks de sesión vía `ctx.session.hook('context' | 'compaction')` que inyectan el recordatorio ambiental de modo), v1 llama `server()`.

**Desde checkout local:**

El repo trae un árbol generado desde la misma fuente:

- `.opencode/skills/` — las 25 skills (SKILL.md nativo de opencode)
- `.opencode/command/` — `/init`, `/nueva-fase`, `/modo`, `/track`, `/fase`, `/review`, `/audit`, `/help`
- `.opencode/plugins/project-suite.mjs` — el plugin de contrato dual (v1 `server()` + v2 `setup(ctx)`)
- `.opencode/plugins/index.js` — entrypoint de autodiscovery para OpenCode v2 (reexporta el plugin; v2 descubre los plugins locales por convención, sin registro en ningún JSON)
- `.opencode/plugins/project-suite-frontmatter.cjs` — parser frontmatter CJS desacoplado (CRLF + escalares de bloque YAML) que usa el `.mjs`
- `opencode.json` — registra el plugin; sin servers MCP (ver [Servidores MCP](#servidores-mcp))

Abre opencode dentro del repo (lee `.opencode/` + `opencode.json`), o copia `.opencode/*` a `~/.config/opencode/` — ahí el autodiscovery funciona vía `index.js`, sin editar nada.

> `.opencode/` y `opencode.json` son **generados**, no los edites a mano. Tras tocar `skills/`, `commands/` o `.mcp.json`: `python scripts/sync_opencode.py`. Verifica con `python scripts/validate_plugin.py`.

> **Aviso sobre `Duplicate plugin ID: project-suite`:** Si tienes instalado `@alexprietoromani/project-suite` globalmente en OpenCode y ejecutas `opencode` *dentro del propio repositorio de desarrollo de `project-suite`*, OpenCode emitirá un aviso indicando que tanto el plugin global como la carpeta local `.opencode/plugins/` comparten el ID `project-suite`. Este aviso es completamente benigno y solo ocurre al desarrollar el propio plugin; en cualquier proyecto de usuario solo se carga el plugin global.

### Antigravity CLI

Antigravity CLI (`agy`) es el sucesor de Gemini CLI —un agente de terminal nuevo, escrito en Go, no un renombre:

```
agy plugin install https://github.com/AlexPrietoRomani/project-suite
```

La raíz del plugin trae un manifiesto `plugin.json`; `agy plugin validate` procesa las 25 skills y convierte los 8 comandos en skills (se escriben en el chat, ej. `/review` como mensaje, en vez de seleccionarlos de un menú de slash). Desde **1.12.0** el `hooks.json` raíz cablea los hooks híbridos para Antigravity (`SessionStart`, `PreToolUse`, `PostToolUse`, `Stop`) mediante `hooks/project-suite-agy-hook.js`, compartiendo el mismo motor de guardas que Claude Code y OpenCode.

### OpenAI Codex

project-suite ofrece soporte nativo de primera clase para OpenAI Codex:

- **Manifiestos:** `.codex-plugin/plugin.json` expone nativamente las 25 skills (`skills/`), los 8 comandos (`commands/`) y `.mcp.json`. El catálogo `.agents/plugins/marketplace.json` permite el autodescubrimiento e instalación local.
- **Reglas e instrucciones:** Consume nativamente `AGENTS.md` para las directrices de gobernanza e instrucciones de sesión.
- **Orquestación:** Totalmente integrado con la jerarquía en 3 niveles usando los presets de Codex (`sol` Orquestador -> `terra` Especialista -> `luna` Ejecutor).

Estructura de `.codex-plugin/plugin.json`:

```json
{
  "name": "project-suite",
  "version": "1.21.2",
  "description": "Spec-driven project scaffolder and governor",
  "skills": "./skills/",
  "commands": "./commands/",
  "mcpServers": "./.mcp.json"
}
```

Codex reconoce y carga los comandos (`/init`, `/nueva-fase`, `/modo`, `/track`, `/fase`, `/review`, `/audit`, `/help`) y las skills directamente en el espacio de trabajo.

### Gemini CLI (legacy — enterprise y API keys)

Google discontinuó Gemini CLI para consumidores el **18 de junio de 2026**; lo reemplazó Antigravity CLI. La extensión sigue funcionando para licencias Gemini Code Assist Standard/Enterprise y API keys pagas de Gemini:

```
gemini extensions install https://github.com/AlexPrietoRomani/project-suite
```

Carga las reglas como contexto siempre activo cada sesión y registra los comandos `/init`, `/nueva-fase`, `/modo`, `/track`, `/fase`, `/review`, `/audit`, `/help`. Las skills se cargan cuando la tarea lo requiere. El adaptador de Gemini no incluye un `hooks/hooks.json` raíz: Gemini auto-carga esa ruta, y los hooks de lifecycle de project-suite usan los nombres de eventos de Claude Code.

## Servidores MCP

**El plugin no empaqueta ningún server MCP por defecto** (`.mcp.json` viene vacío). Cada server MCP es un proceso que arranca al iniciar la sesión, se use o no: ni Claude Code, ni opencode, ni Antigravity tienen arranque perezoso para servers locales (stdio). Por eso `init` los escribe solo en el repo que los va a usar — y por eso el motor nativo es CLI-first, con MCP como superficie opt-in:

| Server | Alcance | Por qué |
|---|---|---|
| `project-suite-ctx` | Por proyecto, opt-in | Nuestro MCP ligero sobre `code_graph.py`/`memory_store.py` (`scripts/project_suite_mcp.py`, 4 tools de *progressive disclosure*, `depth=1` en `callers`/`callees`), declarado con `"x-project-suite": {"startup": "off"}` — una convención del plugin que **Claude Code no respeta** (el servidor arranca igualmente con la sesión; opencode lo sincroniza a `enabled: false`, así que allí no arranca hasta que se le pide). Reemplaza el antiguo esquema externo de `codegraphcontext`/`engram` (comparación medida en la sección 1.15.0 de arriba). |
| Inspecci?n de navegador | Bajo demanda | `browser_check.mjs` ofrece inspecci?n CDP; no se ofrece Playwright MCP. |
| `context7` | *No se empaqueta* | Usa el server global que ya tengas; un segundo causa desconexiones. |

`init` verifica el runner de cada server (`python` para `project-suite-ctx`) antes de escribirlo y pinea versiones para reproducibilidad; si falta un runner, omite ese server sin abortar el scaffold.

#### Usar `project-suite-ctx` desde una worktree git

Si trabajas con sesiones dentro de worktrees de Claude Code (`.claude/worktrees/<x>`), registra `project-suite-ctx` en scope **project** (`.mcp.json` en el repo, compartido por todas las worktrees de ese repo) o en scope **user** (disponible en todos tus repos) — y usa `--root .` en lugar de una raíz fija:

```json
{
  "mcpServers": {
    "project-suite-ctx": {
      "type": "stdio",
      "command": "python",
      "args": ["C:/.../project-suite/scripts/project_suite_mcp.py", "--root", "."]
    }
  }
}
```

`.` se resuelve relativo al directorio de trabajo de la sesión, así que el servidor sirve la worktree en la que la sesión realmente está — su propio checkout, grafo y memoria — en lugar de apuntar siempre a la worktree principal. La ruta del script es absoluta porque vive en el plugin, no en tu repo; es de esta máquina, así que deja ese `.mcp.json` fuera de git o usa scope user. `--root .` es lo que hace que un único registro funcione sin cambios en el árbol principal y en cada `.claude/worktrees/<x>`.

### ¿Y las skills?

Las skills **no** consumen RAM ni contexto completo: en todos los harnesses solo el nombre y la descripción entran al arranque, y el `SKILL.md` se lee al invocarla. Lo único que pesa siempre es ese listado.

### Apagar un MCP que no usas

| Harness | Un server, sin desinstalar | Por repo |
|---|---|---|
| Claude Code | `/mcp` → seleccionar el server → *Disable* (se guarda por proyecto, efecto inmediato) | Plugin entero: `"enabledPlugins": {"<plugin>@<marketplace>": false}` en `.claude/settings.local.json` |
| opencode | `"enabled": false` en el bloque `mcp` de `opencode.json` — **aplica al reiniciar la sesión** | El mismo flag en el `opencode.json` del repo; o habilitarlo solo en el agente que lo use |
| Antigravity CLI | `agy mcp disable <name>` — **aplica al reiniciar la sesión** | Plugin entero: `agy plugin disable project-suite` |
| Gemini CLI (legacy) | `gemini mcp disable <name>` | `"mcp": {"excluded": ["<name>"]}` en `.gemini/settings.json` |

**Para mantenedores:** un server en el `.mcp.json` del plugin con `"x-project-suite": {"startup": "off"}` se sincroniza a opencode con `enabled: false` (configurado pero apagado). Claude Code ignora por completo la clave `x-`: `"startup": "off"` es una convención del plugin que no respeta, así que el servidor MCP arranca igualmente con la sesión.

## Autoría

`init` fija el autor de docs y commits desde tu identidad git (el usuario de GitHub conectado, si lo hay) o preguntándolo en repos locales — y lo persiste en `CLAUDE.md`/`AGENTS.md` para no volver a preguntar. **Coautoría LLM activada por defecto**: los commits registran `Co-Authored-By: <Modelo> <<email>>` según el asistente o modelo activo (Claude, Gemini, ChatGPT, DeepSeek, Qwen, Kimi, etc.), a menos que el usuario elija desactivarla en el arranque o en la sección de autoría.

## Publicar en npm

Para que `opencode` pueda resolver `@alexprietoromani/project-suite` desde el registry (igual que ponytail con `@dietrichgebert/ponytail`):

```bash
# 1. Login (una vez)
npm login

# 2. Publicar
npm publish --access public
```

Después, cualquier usuario puede instalar con:

```json
{ "plugin": ["@alexprietoromani/project-suite"] }
```

Si el paquete es privado, usa un registry interno y cambia `publishConfig.access` a `"restricted"` en `package.json`.

## Agentes soportados

| Agente | Estado | Instalación |
|---|---|---|
| Claude Code | ✅ Completo | `/plugin marketplace add AlexPrietoRomani/project-suite` |
| opencode | ✅ Completo | v2: `{ "plugins": [...] }` en `opencode.json`/`cli.json` o `opencode plugin add`; v1: `{ "plugin": [...] }` |
| Antigravity CLI | ✅ Completo | `agy plugin install https://github.com/AlexPrietoRomani/project-suite` |
| Codex | ✅ Completo | Soporte nativo vía `.codex-plugin/plugin.json` y `.agents/plugins/marketplace.json` (expone las 25 skills, comandos, `.mcp.json` y `AGENTS.md`) |
| Gemini CLI | ⚠️ Legacy (enterprise / API keys) | `gemini extensions install https://github.com/AlexPrietoRomani/project-suite` |
| Cursor / Windsurf | 🔜 Próximamente | Requiere `.cursor/rules/` y `.windsurf/rules/` |

## FAQ

**¿Puedo saltarme la planificación para algo trivial?**
El diseño no lo impide, pero la disciplina del plugin es "planifica primero" incluso para cambios chicos — el costo de una Fase de una Tarea es bajo comparado con el de código sin rastro de por qué existe.

**¿Qué pasa si `verificar-dod` falla?**
`construir` para esa rama, no marca el checkbox, y reporta qué item del DoD no pasó (test rojo, lint con warnings, cambio de DB sin documentar). Tú decides: corregir o replanificar.

**¿Por qué los docs de trabajo (`plan/`, `task/`, `logs/`) no se versionan por defecto?**
Son estado de proceso, no el contrato compartible del proyecto. La spec (`description`, `architecture`, `db`, `ejecucion`) sí se versiona siempre. Si trabajas en equipo y quieres compartir el plan, cambia `version_working_files` a `yes`.

## Método

6 plantillas encadenadas (`templates/`): `description_proyecto` → `architecture` → `diseno_db` → `plan_maestro` → `tareas` → `ejecucion`. Es una versión domain-specific, anclada a documentos, del flujo de `superpowers` (brainstorming → writing-plans → subagent-driven-development → TDD → verification).

## Licencia

MIT.
