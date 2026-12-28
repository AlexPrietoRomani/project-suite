<h1 align="center">project-suite</h1>

<p align="center">
  <em>Plan in documents first. Code follows the plan, never the other way around.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-1.21.2-111111?style=flat-square" alt="Version">
  <img src="https://img.shields.io/badge/npm-@alexprietoromani%2Fproject--suite-CB3837×style=flat-square" alt="npm package">
  <img src="https://img.shields.io/badge/works%20with-Claude%20Code%20%7C%20opencode%20%7C%20Antigravity%20%7C%20Codex-111111?style=flat-square" alt="Works with Claude Code, opencode, Antigravity and Codex">
  <img src="https://img.shields.io/badge/skills-25-111111?style=flat-square" alt="25 skills">
  <img src="https://img.shields.io/badge/commands-8-111111?style=flat-square" alt="8 commands">
  <img src="https://img.shields.io/badge/scripts-25%20stdlib-111111?style=flat-square" alt="25 Python stdlib scripts">
  <img src="https://img.shields.io/badge/license-MIT-111111?style=flat-square" alt="MIT license">
</p>

<p align="center"><a href="README-es.md">Español</a></p>

---

Ask an agent for a feature without this plugin: it writes the code directly, marks the task as done, and three weeks later nobody remembers why that architecture decision exists or whether the tests it claims to have actually ran.

With project-suite, that same request first becomes a Fase with Sub fases and Tareas in a document — and the `[X]` checkbox is only ticked when `verificar-dod` confirms the tests passed.

## Before / after

**Without the plugin**, "add social login" turns straight into code: the agent picks a provider, writes the endpoint, moves on. Nobody decided that, nobody documented it, and if the approach was wrong there are already three files to revert.

**With `nueva-fase` + `construir`:**

```
Fase 4 — Social authentication
  SF4.1 — OAuth integration (Google + GitHub)
    T4.1.1 — OAuth callback endpoint
      AC: redirects with a valid token; rejects invalid state
      Unit test: validates the state parameter signature
      User-simulation test: full end-to-end login
```

The plan is written and approved **before** a single line of code exists. `construir` dispatches one subagent per Tarea, each closing with `testear` + `verificar-dod` — only then does the checkbox flip to `[X]`.

## How it works

```mermaid
flowchart LR
    INIT["init"]:::cmd --> ESP["especificar (brainstorm-first)"]:::doc
    ESP --> PLAN["planificar"]:::doc
    PLAN --> CONSTR["construir (subagent per Tarea)"]:::loop
    CONSTR --> TEST["testear"]:::loop
    TEST --> DOD["verificar-dod"]:::loop
    DOD --> COH["auditar-coherencia"]:::loop
    COH --> COMMIT["semantic-commit → pull-request"]:::git
    COMMIT --> BIT["bitacora (on incident)"]:::doc
    NUEVA["nueva-fase (every change)"]:::cmd -.->|"gate"| PLAN

    classDef cmd fill:#8B5CF6,stroke:#6D28D9,color:#FFFFFF;
    classDef doc fill:#3B82F6,stroke:#1D4ED8,color:#FFFFFF;
    classDef loop fill:#22C55E,stroke:#15803D,color:#06310F;
    classDef git fill:#EAB308,stroke:#A16207,color:#1F2937;
```

1. **`init`** bootstraps the project: a brainstorming-style design interview (one question at a time, approval gate) → `docs/` from templates → `CLAUDE.md`/`AGENTS.md` with the rules → `.gitignore`.
2. **`nueva-fase`** is the gate for every later change: before touching code, it decides whether the feature needs a new Fase and drafts it with its Tareas and tests.
3. **`construir`** executes the plan: one subagent per Tarea, bounded context, closing with `testear` (creates and runs the two mandatory test levels) + `verificar-dod` (the real gate — no green, no `[X]`).
4. **`auditar-coherencia`** detects when code drifts from `architecture.md`/`diseno_db.md`. **`bitacora`** logs incidents so the same bug is never fixed twice.
5. Every commit goes through `semantic-commit`; every PR through `pull-request` — never a direct push, never `--no-verify` without explicit permission.

Documents live in `docs/` inside your repo (auditable), in the language you choose (`es | en`). Working files (`docs/task/`, `docs/plan/`, `docs/logs/`, `CLAUDE.md`, `AGENTS.md`) stay **local by default** — they are not versioned unless you ask for it at setup. That is why a worktree receives them by copy and hands them back with `tablero.py --sync`, not by merge.

### Hybrid hooks (tri-harness)

Since **1.12.0**, one deterministic Node engine (`hooks/project-suite-guardrails.js`) powers the four hooks shared by Claude Code (`hooks/hooks.json`), Antigravity (`hooks.json` at the repo root) and OpenCode v1/v2 (`.opencode/plugins/project-suite.mjs`):

- **`SessionStart`:** injects the ambient mode reminder at session start (shared engine, adapted per harness).
- **`PreToolUse` — `protectSpecs`:** blocks edits to approved specs (`description_proyecto.md`, `architecture.md`, `diseno_db.md`) once a plan exists; once you approve a change, `especificar` and `/nueva-fase` open `.project-suite/permiso-specs` for 2 hours. `PROJECT_SUITE_ALLOW_SPEC_EDIT=1` disables the guard.
- **`PostToolUse` — `postEditLint`:** runs `ruff check --no-fix` on `.py` (only findings new since `HEAD`) and `cargo clippy` on `.rs`, skipping silently when the tool is not installed.
- **`Stop` — `stopGate`:** warns or blocks on a stale board or `architecture.html`; configured as `off` / `warn` / `block` in `.project-suite/config.json`, with anti-loop protection (`stop_hook_active` / `continuationActive`).

- **Indexer honours `.gitignore` (1.15.1):** inside a git repo `code_graph.py` indexes only files git knows (`git ls-files -co --exclude-standard`), skipping gitignored folders and `.claude/worktrees/`; outside git it falls back to a directory walk.
- **Git-aware walk extended (1.15.2):** the same git-aware traversal that respects `.gitignore` and excludes worktrees now extends to `repo_map.py`, `auditar_coherencia.py`, `memory_store.py` and `code_graph.py`; `architecture.html` is resynchronized.
- **Full reindex (1.17.1):** `code_graph.py index --force` / `--rebuild` ignores `mtime`/`sha256` for a complete rebuild, and the indexer auto-reindexes fully when `extractor_version` in `meta` changes; calls inside template strings are now indexed, TypeScript generics are distinguished from `RENDERS` edges, and `ctx_graph action=find` ranks multi-word queries matching `snake_case`/`camelCase` sub-tokens.
- **Prompt-graph hook timeout (1.17.2):** to activate the opt-in `UserPromptSubmit` hook, set `hooks.promptGraphContext: true` and `hooks.promptGraphContextTimeoutMs: 500` in `.project-suite/config.json`; the hook reads `.project-suite/codegraph-prompt-index.json` directly (no Python) and stops at that time cap.

### 1.21.2 — the viewer updates without opening windows on Windows

- Editing a `.md` or ending the turn no longer shows a console, virtual environments included: the viewer is built with `pythonw.exe`. If that Python does not ship it, `python.exe` is used as before.

### 1.21.1 — fixes to the viewer, the audit, the board and the memory

- **Cover:** separates real differences, in red, from tables that cannot be checked: those created from R, Python or JavaScript, and those that several databases hold under the same name with different columns.
- **Viewer:** the menu includes headings inside a quote or a list, on phones the file list folds when a document opens, and a very large table diagram opens fitted to the width.
- **Coherence audit:** recognizes the full path of each script, no longer mistakes `.json` for `.js`, and says when it compared no tables.
- **`tablero.py --partir`:** checks everything before writing, accepts `Fase F24` and leaves the states unchanged.
- **Memory:** `migrate` also reads `## date · product — title` and does not repeat incidents saved with a shortened title. `memory_store.py delete <L|G><n>` deletes a single entry, with a prior backup and `--dry-run`.

### 1.21.0 — one viewer for all the documentation

- **`docs/index.html`** (`python scripts/render_docs.py`): one offline page with every `.md` in `docs/`, for desktop and phone. Cover, flows, tables, decisions, documents and search.
  Content that does not follow the template is shown as is, and the cover says so. `.md` files ignored by git are left out, unless git ignores all of them.
- **Always current:** once a repo has that viewer, editing a `.md` or `.sql` and ending the turn refresh it in the background, in Claude Code and Antigravity. `verificar-dod` also refreshes it after a `git pull`.
- **Docs and code:** the cover says what was compared, what differs in either direction and what could not be compared.
- **Screenshot notice:** when a change touches a screen, `verificar-dod` warns if the desktop and phone captures or the review note are missing. The verdict does not change. `browser_check.mjs` accepts `--viewport 375x812`.
- The previous commands and viewers keep working as before.

### 1.20.5 — two fixes: closing with pytest and the empty architecture viewer

- The Definition of Done no longer fails a repo whose tests pass when one of them changes directory and then imports a module from the root. It now runs plain `python -m pytest tests`, without touching the module path. Two known limits, neither of which failed in 1.20.4. If a test or a `conftest.py` imports a loose module from `tests/` and `tests/__init__.py` exists, the test sits in a subfolder, or you use `--import-mode=importlib`, pytest may not find it: closing gives FAIL and names the module. Import it as `tests.helper` instead of `helper`; if another package named `tests` is installed, also create `tests/__init__.py`. Do not solve it by putting `tests` in `pythonpath`: that folder would come ahead of your code, and a test double could hide a broken module. If the test is skipped by `pytest.importorskip` and that module is a file in `tests/`, closing still gives PASS, as by hand, but warns that it may not have run and where; it reads the calls with the name written literally, so it may warn when nothing is wrong or, with `--import-mode=importlib`, not warn. If that skips every test, closing gives FAIL even though pytest by hand ends without error: with no test run, it is not green. That rule already existed, but 1.20.4 could find the module and give PASS. If the test catches the `ImportError` and skips itself, there is no warning. And if a test changes directory and imports a module there that shares its name with one in the root, the root one wins, and one that exists only in that folder is not found; if the module is missing, closing names it; if the other one was loaded, it cannot tell. Fix it in the test with `monkeypatch.syspath_prepend(folder)`.
- The architecture viewer no longer opens empty when the document contains backslashes or a closing script tag. If yours is already empty, regenerate it once: `--check` only compares the `.md` and does not notice.

### 1.20.4 — one registry for measurements, and an audit of the whole plugin

- **Measurements registry:** `scripts/mediciones.py` keeps every measured value in `docs/mediciones/registro.jsonl`, versioned and append-only. A new value replaces the live one for its key and says so; queries show only what is live. When a Fase that declared `**Mediciones:**` closes, `verificar_dod.py --tarea F05` requires those values. Repos without the registry see no change.
- **No more false passes:** the Definition of Done no longer closes a repo with code when no test was recognised (`--sin-pruebas "<reason>"` allows it and is kept in the receipt), nor accepts a RED proof from a command that never ran a test, or a visual proof that is not a real inspection. `mutar.py` reports "no verdict" instead of a killed mutant when nothing ran, and restores the file if it is interrupted.
- **No lost work:** syncing two Fase worktrees keeps both indexes, closing a worktree keeps its data if git refuses, locks survive reused PIDs, installed git hooks no longer block repos that lack the plugin's scripts, and `memory prune` marks only what really disappeared.
- **Spec guard:** it now protects repos with several plans and files edited from a subfolder. An approved change passes with `.project-suite/permiso-specs` (2 hours).
- **Git identity:** every subagent is told not to run `git config` inside a worktree, where it changes the identity of the whole repo.
- **Commands that work as written:** `init` declares the MCP with the plugin's path, `construir` no longer combines options that exclude each other, and `suite.py html` and `status` look at your repo instead of the plugin.

### 1.19.6 — pages people understand, and fewer pauses

- `frontend-design` starts from who reads the page (management, technical, daily use, public) and how long it lives: conclusion first, titles that state a point, figures for management, tables and measurements for technical readers, and full detail folded away.
- In Claude Code, the agent checks notes left by other agents instead of stopping because of them, and finishes everything asked without loosening the gates. Subagents split slow commands and run the parts at the same time.
- The orchestrator now says which version the `opus` and `sonnet` aliases open.

### 1.19.5 — the graph keeps its links after an edit

- In 1.19.4, editing a file made the code graph lose calls to its functions made through an alias or a dotted import, and `dead-code` reported them as unused. The per-file update now gives the same links as a full rebuild, and an index damaged by 1.19.4 repairs itself on the next query.

### 1.19.4 — `scripts/` shipped in the npm package

- **v1.19.4:** the npm package now ships `scripts/` for OpenCode v2 (clean tarball: no `__pycache__`, `.pyc` or `test_*.py`); `sync_file` resolves in bounded `O(file)` time, and `ctx_graph action=find` returns no sub-token noise for single-identifier queries.

### 1.19.3 — hook parity across harnesses

- Antigravity gets the same hooks: `PreInvocation` delivers the `/modo` reminder and `promptGraphContext`, and `PreToolUse` on `invoke_subagent` injects `reglas.md` into subagents. OpenCode v1/v2 delivers `promptGraphContext` on `context` events and `reglas.md` on the `task` tool.

### 1.19.2 — original sources in every delegation, reliable graph links

- Specialists and executors now receive the sources of a task (path and section, or the user's own words), not only the Orchestrator's summary. If a source contradicts the assignment they stop and report it, and the delivery lists the sources read.
- Code graph: a call is linked only when something backs it (an import, the same file, or a name that is unique in that language). `list.append()` or `subprocess.run()` no longer point at a same-named function in your repo. Calls that could match several symbols are reported as unconfirmed (`sin confirmar`) in `callers` and `impact`, and `dead-code` skips those names. The index rebuilds itself once, on the first query.

### 1.19.1 — prompt audit

- **Commands that work:** the skills called `browser_check.mjs <url> inspect`; the script expects `inspect <url>`.
- **No contradictions:** board location, external executor model, small edits by the Orchestrator and what `/review` counts as OK now read the same everywhere.
- **Plainer tone:** standards, `semantic-commit` and `pull-request` keep every rule without the shouting; the MCP tools say when to use them.

### 1.19.0 — works in repos that do not carry the plugin's scripts

- **Honest close:** `verificar_dod.py` and the stop gate check the board with the repo's own tool (`boardTool`) or, if it has none, with the plugin's `tablero.py`. What cannot be checked is named (`PASS con N sin comprobar`), never counted as green. The receipt records commit, clean tree, command, test counts and duration.
- **Reminder adapted to the repo:** it names only the documents that exist and says where the plugin's scripts are.
- **Less noise:** post-edit `ruff` reports only findings your change adds over `HEAD`, and hooks ignore files outside the repo and repos without project-suite.
- **Repo rules:** `.project-suite/reglas.md` reaches every session and, through the new `SubagentStart` hook (Claude Code), every subagent. `semantic-commit` obeys a written ban on co-authorship.
- **Pending items:** open lines of `.project-suite/pendientes.md` (`- [ ] 2026-01-31 — text`) show at session start, overdue first.
- **Backups:** plan and board files are copied to `.project-suite/respaldos/` before each edit (last 20 per file).
- **Worktrees:** they inherit mode, config and rules; `tablero.py --cerrar-worktree` removes one only when nothing would be lost, and never deletes the branch.
- **`locks.py --global`** gives one turn across every repo on the machine; `--status` says who holds it.
- **`doctor.py`** diagnoses a repo; `--activar` turns project-suite on without creating documents.
- **Memory search** falls back to partial matches, and says so, when no memory has every word.
- **`delegacion-total`** lets the Orchestrator make small, clear changes of 1-2 files.

- **Default models:** Claude uses `opus` (Opus 5.6) to orchestrate and `sonnet` (Sonnet 5.6) as specialist; the Antigravity specialist is now `helium` (`gemini-helium-medium`) instead of `hydrogen`.

### 1.18.0 — lessons and incidents live in global memory

- **`bitacora` writes to global memory** (`~/.project-suite/memory.db`) instead of `docs/logs/log.md`. Existing `log.md` files stay as read-only history; new projects no longer get one.
- **`memory_store.py` CLI:** UTF-8 output on Windows, `save --body-file`, and `search` shows the repo of each hit (`id | score | kind | hops | repo_id | title`).
- **`migrate` no longer skips silently:** it reports `unrecognized` / `unrecognized_titles`, never archives a log with unimported headings, and ignores the template's sample entry.

### 1.17.0 — CodeGraph parity: full TypeScript/Astro coverage, code search and opt-in prompt context

- **Full TypeScript and Astro coverage in `code_graph.py`:** `const` arrow/function declarations, methods, types/interfaces/generics/`import type`, `.astro` frontmatter and `<script>`, and a rendered `<Component>` recorded as a `RENDERS` edge.
- **Basic dynamic callbacks passed by name** (`arr.map(f)`, `addEventListener`, `setTimeout`) are registered as `CALLS` edges with `via=callback`.
- **New `ctx_graph action=find`** (FTS5 + exact/prefix/substring name) returns symbol, type, `file:line`, `callers_count` and bounded code.
- **Opt-in `UserPromptSubmit` hook** (`hooks.promptGraphContext: true` in `.project-suite/config.json`, off by default) injects up to 5 relevant symbols (`<= 1500` chars, `< 300 ms`).

### 1.16.0 — live graph, source snippets, safe migration and worktree support

- **Git-aware traversal (`git ls-files -z -co --exclude-standard`):** `code_graph.py`, `repo_map.py`, `auditar_coherencia.py` and `memory_store.py` walk only files git knows (NUL-delimited, so paths with spaces or newlines survive), skipping gitignored files and other worktrees; outside a git repo they fall back to a directory walk.
- **Live graph, automatically:** the post-edit hook (`postEditLint`, `< 1s` per file, opt-in when `.project-suite/codegraph.db` exists) keeps the graph fresh as you edit, and `project_suite_mcp.py` incrementally syncs when it detects a `HEAD` change (branch switch, pull, rebase).
- **`ctx_graph` returns source:** each result now carries a bounded source snippet (signature + first 12 lines with line numbers); the optional `full` parameter returns more, respecting a token cap with a truncation notice when it is hit.
- **Safe memory migration:** `memory_store.py migrate` never touches `log.md` without `--archive`; `--dry-run` lists the entries it would import plus the `.gitignore` entries and `.project-suite/config.json` it would write, so a migration is reviewable before it changes anything.
- **Worktrees and dynamic version:** worktree support via `--root .` (see "Using `project-suite-ctx` from a git worktree" under MCP servers), and the MCP server reports a dynamic `SERVER_VERSION` instead of a hardcoded one.

### 1.15.0 — unified native engine (`code_graph.py` + `memory_store.py`), verified on 4 harnesses

project-suite ships its own engine in Python stdlib — no external `codegraphcontext`/`engram` dependencies:

- **`scripts/code_graph.py` + `scripts/memory_store.py`:** SQLite (WAL) + FTS5 code graph and graph-aware memory, CLI-first via `python scripts/suite.py graph ...` and `python scripts/suite.py memory ...`. `python scripts/suite.py memory migrate` imports an existing `docs/logs/log.md` into the store.
- **Optional MCP `project-suite-ctx`** (`scripts/project_suite_mcp.py`): 4 progressive-disclosure tools, `depth=1` by default in `callers`/`callees`, and `"x-project-suite": {"startup": "off"}` (a plugin convention — opencode syncs it to `enabled: false`, but **Claude Code does not honour it**, so the MCP server still starts with the session there). The CLI path costs 0 fixed tokens per turn.
- **Verified with real clients on all 4 harnesses:** Claude Code OAuth (Haiku + Opus), Codex (Luna `3/3`), Antigravity (Hydrogen + Neon, with a server-side MCP tap proving `tools/call`), and OpenCode v2 (Muse Ember 1.1 Free).

Measured in `bench-motor` (same machine, deterministic fixture; figures verbatim from its report):

| Metric | project-suite | Rival | Ratio |
|---|---|---|---|
| Tokens-in, Codex — graph task (TG) | 37.864 | 119.170 (CodeGraphContext) | 3,1× less |
| Tokens-in, Codex — memory task (TM) | 43.153 | 78.941 (Engram) | 1,8× less |
| MCP resident RAM at idle | 22,6 MB | 263,9 MB (CodeGraphContext) | 11,7× less |
| Cold indexing, real corpus (`project-suite`) | 0,42 s | 7,61 s (CodeGraphContext) | 18× faster |
| In-process memory query | 1,6–1,8 ms | 3,567 ms (Engram MCP) | ~2× faster |

**Catalog at 1.15.0:** 25 skills (including `frontend-design`, below), 8 commands, 4 tri-harness hooks (`SessionStart`, `PreToolUse`, `PostToolUse`, `Stop`), and 25 Python-stdlib scripts under `scripts/`.

### 1.15.0 ? CDP browser inspector and differential visual gate

`node scripts/browser_check.mjs` (also `python scripts/suite.py browser`) provides zero-dependency CDP inspection, flows, and on-demand screenshots. It is 4.7× cheaper and uses 37× fewer tokens than `@playwright/mcp`; `npx agent-browser diff screenshot` is optional for pixel diffs. `verificar_dod.py` requests `--visual-evidence <file>` only when the diff changes UI files. `npx playwright test` remains for project-owned E2E suites.

## Interactive Offline HTML Viewers (drawDB + Archify)

Specifications are not static dead text. Every technical specification generated with `especificar` automatically compiles into two interactive, 100% offline companion HTML viewers (zero external dependencies, self-contained single files verifiable with `--check` via SHA-256 integrity hash):

- **`docs/db/diseno_db.html` (`scripts/render_db_html.py` — drawDB style):** An interactive Entity-Relationship (ER) canvas with pan and zoom, real-time table and column inspector, type definitions (SQLite, PostgreSQL, MySQL), primary key conceptual meanings, write policies, and a complete CRUD-by-component matrix.
- **`docs/architecture/architecture.html` (`scripts/render_arch_html.py` — Archify style):** A multi-view blueprint explorer supporting C4 Context, C4 Container, master flow maps, sequence diagrams, per-flow invariants, and an interactive ADR (Architectural Decision Records) search engine.

Both viewers are compiled deterministically with Python standard library (`render_db_html.py` and `render_arch_html.py`). Any change to the source Markdown document invalidates the embedded hash, allowing CI and gates (`verificar-dod`, `auditar-coherencia`) to detect documentation drift immediately:

```bash
python scripts/render_db_html.py --check docs/db/diseno_db.md
python scripts/render_arch_html.py --check docs/architecture/architecture.md
```

## Several plans in one repo (tracks)

A repo can hold **several plans with different purposes** —one pipeline per booklet, one service per domain—, each with its own Fase 0. Each plan is a **track**.

**A single plan** (the default case, zero configuration):

```
docs/plan/plan_maestro.md
docs/task/tareas.md          ← cover + index
docs/task/fases/F00-*.md     ← one Fase per file
```

**Several plans** — one folder per track:

```
docs/plan/<track>/plan_maestro.md
docs/task/<track>/tareas.md
docs/task/<track>/fases/F00-*.md
```

Tracks **are** the directories under `docs/plan/` that contain a `plan_maestro.md`: there is no registry that can drift from disk. The active one is persisted in `.project-suite/track`.

### The board is split

`tareas.md` is cover and index; **each Fase lives in its own file** under `fases/`. A monolithic board grows to tens of thousands of lines, and then opening it to look at one Sub fase loads everything and two sessions editing it clobber each other. `scripts/tablero.py` maintains the structure:

| Flag | What it does |
|---|---|
| `--rutas` | Prints the active track's paths as JSON. The single source of truth for where everything lives. |
| `--tracks` | Lists the repo's tracks. |
| `--indice` | Regenerates the cover index from `fases/` and updates the roll-ups. |
| `--rollup` | Recomputes and cascades Tarea, Sub fase and Fase checkboxes. |
| `--verificar` | Exits 1 if the index or roll-ups are stale (consumed by `verificar-dod`). |
| `--partir` | Migrates an existing monolithic board into `fases/`, leaving a `.bak`. |
| `--worktree FNN[/SFx.y]` | Creates a branch and worktree for that Fase or Subfase, with bounded scope and isolated documents. |
| `--sync` | Returns those documents to the main repo with automatic roll-up, without overwriting external changes. |
| `--cerrar-worktree NAME` | Removes a worktree only when nothing would be lost; never deletes the branch. |

### Worktree per Fase

`docs/plan/` and `docs/task/` are gitignored on purpose, so **git does not carry them** into a worktree: `/fase F7` copies them, and only those of that Fase. When each Sub fase closes, `--sync` returns them to the main repo — the plan goes back to main by sync, not by merge, so a long branch never leaves main with a lying plan.

### The plan corrects itself

When each Sub fase closes, `construir` contrasts what was learned against the pending Sub fases of the same Fase and rewrites them if needed, inserting corrective Tareas **inside the current Fase** —never as a new Fase at the end— and tagging each touched block with `> ⟳ Ajustado en SF{x.y} — <reason>`. It always warns; it only asks permission if the adjustment would change the Fase's global deliverable.

## Deterministic CLI Suite & Governance

`project-suite` does not rely solely on LLMs for mechanical invariants. It ships deterministic, zero-dependency CLI tools (Python standard library only) under `scripts/` to govern the repository, enforce quality gates, and operate directly from the terminal or CI/CD pipelines — including the native graph/memory engine:

| Script | Responsibility | Key Flags / Commands |
|---|---|---|
| `scripts/suite.py` | Unified project governance CLI. Single entry point for status checks and maintenance. | `status`, `validate`, `sync`, `audit`, `hooks`, `dod`, `mcp-audit`, `graph`, `memory` |
| `scripts/code_graph.py` | Native code graph (SQLite WAL, stdlib only). | `index`, `callers`, `callees`, `impact`, `path`, `dead-code` |
| `scripts/memory_store.py` | Graph-aware memory store (SQLite + FTS5, stdlib only); imports legacy `docs/logs/log.md`. | `search`, `detail`, `migrate`, `prune` |
| `scripts/project_suite_mcp.py` | Optional lightweight MCP server `project-suite-ctx` (4 tools, `startup: "off"`). | stdio server, `--root .` |
| `scripts/doctor.py` | Repo diagnosis and minimal activation without scaffolding. | `--activar [mode]` |
| `scripts/scaffold_project.py` | Deterministic spec-driven project scaffolder. Generates templates, rules, and configuration. | `--visibility`, `--agent`, `--orchestration`, `--stack`, `--rules` |
| `scripts/nueva_fase.py` | Deterministic new Fase generator. Scaffolds `fases/FNN-slug.md`, updates `plan_maestro.md`, and rebuilds the board index with zero drift. | `--title`, `--objetivo`, `--subfases` |
| `scripts/verificar_dod.py` | Deterministic Definition of Done gate. Runs tests, Python syntax, docs sync, board and declared measurements, and emits auditable JSONL receipts; coverage and lint are reported as not checked. | `--tarea`, `--test-cmd`, `--tdd`, `--json` (writes to `docs/logs/recibos/`) |
| `scripts/mediciones.py` | Single registry of measured values (`docs/mediciones/registro.jsonl`): append-only, one live value per key. | `agregar`, `consultar`, `verificar` |
| `scripts/auditar_coherencia.py` | Static drift auditor between `architecture.md`/`diseno_db.md` and real application/SQL code. | `--strict`, `--fix` |
| `scripts/log_index.py` | Indexer for transferable engineering `Cues` and classification of `DOM` (domain) vs `INV` (invariants) in a legacy `docs/logs/log.md` (Harness² foundation). | `--resumen`, `--formato json` |
| `scripts/install_hooks.py` | Native Git Hooks manager (`pre-commit` and `pre-push`) with built-in secret and forbidden artifact scanning. | `--check`, `--uninstall` |

## 3-Level Hierarchical Orchestration

Project-suite coordinates execution across a 3-level hierarchy (`Orchestrator -> Specialist -> Executor`), governed by `.project-suite/orchestration.json`. Since 1.13.0 the flow is deliberately *unhobbled*: the deterministic hooks enforce the gates in code, so the always-on text sets criteria, not rituals — `N1 -> N3` direct dispatch (or a single worker) is allowed for simple 1–2 file tasks, Cold Audit is scoped to Sub fase/Fase closes, an external N3 executor is opt-in (`executorExterno`, default `null`, non-sensitive work only), Antigravity dispatch is native (`EnableSubagentTools`, `agy -p --model ...`), Orca workers launch with an explicit `--model`, and the always-on surface stays within budget (`always_on_chars = 14295 / 16000`):

```mermaid
flowchart TD
    N1["Level 1: Orchestrator\n(opus | sol | neon)\nGlobal vision • Digests phases • No direct code"]
    N2["Level 2: Specialists\n(sonnet | terra | helium)\nfront • back • db • qa • docs • plugin\nPersistent session (reuse chat, -2 for concurrency)"]
    N3["Level 3: Executors\n(haiku | luna | flash)\nEphemeral subagents • 1 task • DoD • Reports • Cold Audit"]

    N1 -->|"delegates digested subphases"| N2
    N2 -->|"breaks down into atomic tasks"| N3
    N1 -.->|"dispatches directly (reports / audit)"| N3

    style N1 fill:#1e1b4b,stroke:#818cf8,color:#e0e7ff
    style N2 fill:#0f2b38,stroke:#38bdf8,color:#e0f2fe
    style N3 fill:#062d22,stroke:#34d399,color:#ecfdf5
```

- **Level 1 — Orchestrator:** The user's main session. Retains strategic project context, digests Fases/Sub fases before delegating, and validates deliverables. Does not write code directly. Dispatches Level 3 Executors for quick reports, DoD checks, or Cold Audits without polluting its context.
- **Level 2 — Specialists (`front`, `back`, `db`, `qa`, `docs`, `plugin`):** Domain-specific persistent sessions that receive digested Sub fases with bounded contracts and acceptance criteria. Always reuses the same chat/session; only instantiates `{specialist}-2` when parallelizing concurrent tasks within the same domain.
- **Level 3 — Executors:** Fast, lightweight ephemeral subagents with minimal context for a single task or atomic action. Dispatched by Specialists (for small tasks) or by the Orchestrator (for reports, DoD verification, Cold Audits, and — since 1.13.0 — direct `N1 -> N3` dispatch of simple 1–2 file tasks).

### Model presets by coding harness

| Coding Harness | Level 1: Orchestrator | Level 2: Specialist (`front`, `back`...) | Level 3: Executor (Tasks / Reports / Cold Audit) |
|---|---|---|---|
| **Claude Code** | `opus` (Opus 5.6; `fable` optional) | `sonnet` (Sonnet 5.6) | `haiku` *(fallback to `sonnet` for heavy reasoning)* |
| **Codex** | `sol` | `terra` | `luna` |
| **Antigravity** | `neon` (`gemini-4-neon-medium`) | `helium` (`gemini-helium-medium`, reused via `conversationId` or `agy -p --model`) | `flash` (ephemeral 1-task, or `invoke_subagent` `pro\|flash\|flash_lite`) |
| **OpenCode** | Active provider (`opus` / `sol` / `neon` / `model`) | Domain model (`sonnet` / `terra` / `helium` / `model`) | Lightweight model (`haiku` / `luna` / `flash` / `small_model`) |

### Private vs. Public Repositories (`.project-suite/orchestration.json`)

Topology and visibility are configured at setup via `/init` or switched live with `/modo orquestacion`:
- **Private Repository (`visibility: "private"` -> `single-agent` default):** The full 3-level flow runs 100% within the active coding harness using its native subagents and session reuse. Never invokes external tools, guaranteeing complete privacy and compliance.
- **Public Repository (`visibility: "public"` -> `multi-agent-orca` when Orca is detected):** Allows orchestrating multiple terminal agents (`opencode2`, `claude`, `codex`, `antigravity`) across persistent panes via `orca orchestration worker-start --keep-open` and `orca orchestration send`.
- **Bridge mode without Orca (`multi-agent-bridge`):** Context passes between agents through structured handoff bundles in `.project-suite/handoffs/<specialist>.md` and branches/worktrees (`tablero.py --worktree`).

### Cold Audit (Zero-Context Review)

Authors naturally accumulate implicit context and suffer from author bias: rereading what they intended to write rather than what is actually written. Before approving specifications (`especificar`), master plans (`planificar` / `/nueva-fase`), or code diffs (`/review`), the Orchestrator dispatches 1 to 3 **Level 3 Executors** in the cold (zero conversation history) evaluating the material under 3 specialized lenses:
1. **`zoom-out` (Simplicity & YAGNI):** Detects over-engineering, unnecessary layers, and asks how to achieve the goal with half the pieces.
2. **`comprehension` (Cold Literal Reading):** Tests whether the document or diff is self-explanatory. If the Executor misinterprets the design, the writing is ambiguous and must be clarified.
3. **`design-critic` (Failure Modes & Invariants):** Hunts for race conditions, silent failures, broken data invariants, and missing test coverage.

Findings are triaged by the Orchestrator into `fix-now` (immediate resolution before proceeding), `fix-in-fase` (logged as a future task), or `descartar` (false positive outside scope).

## Commands

| Command | What it does |
|---|---|
| `/init [idea]` | Bootstraps a project: design interview → `docs/` → rules → `.gitignore` → authorship. |
| `/nueva-fase [change]` | Spec-driven gate: decides whether a change deserves a new Fase and drafts it **before** coding. |
| `/modo [estricto\|relajado\|delegacion-total\|off]`<br>`/modo orquestacion [single-agent\|orca\|bridge\|private\|public]` | Changes ambient reminder intensity or updates orchestration topology and repo visibility live. |
| `/track [slug \| nuevo <slug>]` | Lists, switches or creates the repo's plans (tracks). |
| `/fase <FNN \| SFx.y>` | Opens a worktree and branch for a Fase or Subfase, with bounded scope and isolated documents. |
| `/review [commit] [--blind]` | Reviews the current diff against the plan: detects unplanned code or spec contradictions. `--blind` adds 2 clean-context judges (risk, standards). |
| `/audit` | Audits the WHOLE repo against `architecture.md` and `diseno_db.md`: detects global drift. |
| `/help` | Quick reference for commands and skills. |

## Skills (25)

**Documents:** `especificar` (description + architecture + DB design), `planificar` (master plan + board), `bitacora` (incident log), `ejecucion` (setup/deploy guide).

**The quality loop:** `testear` (creates and runs unit + user-simulation tests), `verificar-dod` (Definition-of-Done gate with auditable receipts in `docs/logs/recibos/`), `auditar-coherencia` (docs↔code drift), `construir` (executes the plan via subagents, one per Tarea).

**Architecture and language standards:** `frontend-standards`, `frontend-design` (distinctive production-grade design with the compact vocabulary of `pbakaus/impeccable`, Apache-2.0 — `critique`, `polish`, `distill` — progressive references for UI critique/polish, typography/color/layout, and offline HTML reports), `backend-standards`, `python`, `r`, `rust`, `astro`, `sql`, `ts`, `webapp`.

**Packaged:** `orquestador` (Orchestrator vs. Direct/Simple session mode), `generar-diagramas` (Mermaid), `semantic-commit`, `pull-request`, `triage-repo`, `caveman`, `visualizar-datos`.

## Install

### Claude Code

```
/plugin marketplace add AlexPrietoRomani/project-suite
/plugin install project-suite@project-suite-marketplace
```

(Send the two commands as separate prompts)

The desktop app has no `/plugin`. Install from the UI: Customize → the + next to personal plugins → Create plugin and add marketplace → Add from repository → paste the repo URL.

It asks at install time: default documentation language (`es | en`) and whether to version working files (`version_working_files`, default **no**).

### opencode

project-suite ships a **dual-contract plugin**: it loads natively in BOTH **OpenCode v2** and **OpenCode v1** — same package, no extra config.

**OpenCode v2:**

```json
{ "plugins": ["@alexprietoromani/project-suite"] }
```

in `opencode.json` (or `cli.json`), or from the CLI: `opencode plugin add @alexprietoromani/project-suite`.

**OpenCode v1:**

```json
{ "plugin": ["@alexprietoromani/project-suite"] }
```

One default export (`.opencode/plugins/project-suite.mjs`) serves both APIs: v2 reads `id` + `setup(ctx)` (skill/command transforms via `ctx.skill.transform` / `ctx.command.transform`, session hooks via `ctx.session.hook('context' | 'compaction')` that inject the ambient mode reminder), v1 calls `server()`.

**From a local checkout:**

The repo ships a tree generated from the same source:

- `.opencode/skills/` — the 25 skills (native opencode SKILL.md)
- `.opencode/command/` — `/init`, `/nueva-fase`, `/modo`, `/track`, `/fase`, `/review`, `/audit`, `/help`
- `.opencode/plugins/project-suite.mjs` — the dual-contract plugin (v1 `server()` + v2 `setup(ctx)`)
- `.opencode/plugins/index.js` — autodiscovery entrypoint for OpenCode v2 (re-exports the plugin; v2 discovers local plugins by convention without any JSON registration)
- `.opencode/plugins/project-suite-frontmatter.cjs` — standalone CJS frontmatter parser (CRLF + YAML block scalars) used by the `.mjs`
- `opencode.json` — registers the plugin; no MCP servers (see [MCP servers](#mcp-servers))

Open opencode inside the repo (it reads `.opencode/` + `opencode.json`), or copy `.opencode/*` to `~/.config/opencode/` — there, autodiscovery works through `index.js`, no edit needed.

> `.opencode/` and `opencode.json` are **generated**, do not edit them by hand. After touching `skills/`, `commands/` or `.mcp.json`: `python scripts/sync_opencode.py`. Verify with `python scripts/validate_plugin.py`.

> **Note on `Duplicate plugin ID: project-suite`:** If you have installed `@alexprietoromani/project-suite` globally in OpenCode and run `opencode` *inside the `project-suite` repository itself*, OpenCode will report a warning that both the global package and the local `.opencode/plugins/` directory share the ID `project-suite`. This is completely benign and only occurs when developing on the plugin itself. In user projects, only the global plugin loads.

### Antigravity CLI

Antigravity CLI (`agy`) is the successor to Gemini CLI — a new Go-based terminal agent, not a rename:

```
agy plugin install https://github.com/AlexPrietoRomani/project-suite
```

The plugin root ships a `plugin.json` manifest; `agy plugin validate` processes the 25 skills and converts the 8 commands into skills (so they are typed in chat, e.g. `/review` as a message, instead of being picked from a slash menu). Since **1.12.0** the root `hooks.json` wires the hybrid hooks for Antigravity (`SessionStart`, `PreToolUse`, `PostToolUse`, `Stop`) through `hooks/project-suite-agy-hook.js`, sharing the same guardrails engine as Claude Code and OpenCode.

### OpenAI Codex

project-suite provides native, first-class support for OpenAI Codex:

- **Manifests:** `.codex-plugin/plugin.json` exposes the 25 skills (`skills/`), the 8 commands (`commands/`), and `.mcp.json`. The catalog `.agents/plugins/marketplace.json` allows discovery and local installation.
- **Rules & Instructions:** Consumes `AGENTS.md` natively for system-level instructions and governance rules.
- **Orchestration:** Fully supports the 3-level hierarchical model using Codex presets (`sol` Orchestrator -> `terra` Specialist -> `luna` Executor).

Example `.codex-plugin/plugin.json`:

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

Codex discovers all commands (`/init`, `/nueva-fase`, `/modo`, `/track`, `/fase`, `/review`, `/audit`, `/help`) and skills directly in your workspace.

### Gemini CLI (legacy — enterprise and API keys)

Google discontinued Gemini CLI for consumer accounts on **June 18, 2026**; it was replaced by Antigravity CLI. The extension still works for Gemini Code Assist Standard/Enterprise licenses and paid Gemini API keys:

```
gemini extensions install https://github.com/AlexPrietoRomani/project-suite
```

It loads the rules as always-on context each session and registers the commands `/init`, `/nueva-fase`, `/modo`, `/track`, `/fase`, `/review`, `/audit`, `/help`. Skills load when the task requires them. The Gemini adapter does not include a root `hooks/hooks.json`: Gemini auto-loads that path, and project-suite's lifecycle hooks use Claude Code event names.

## MCP servers

**The plugin bundles no MCP server by default** (`.mcp.json` ships empty). Every MCP server is a process that starts with the session, whether you use it or not: neither Claude Code, nor opencode, nor Antigravity have lazy startup for local (stdio) servers. That is why `init` writes them only into the repo that will use them — and why the native engine is CLI-first, with MCP as an opt-in surface:

| Server | Scope | Why |
|---|---|---|
| `project-suite-ctx` | Per project, opt-in | Our own lightweight MCP over `code_graph.py`/`memory_store.py` (`scripts/project_suite_mcp.py`, 4 progressive-disclosure tools, `depth=1` in `callers`/`callees`), declared with `"x-project-suite": {"startup": "off"}` — a plugin convention that **Claude Code does not honour** (the server still starts with the session there; opencode syncs it to `enabled: false`, so it stays off until asked). Replaces the former external `codegraphcontext`/`engram` setup (measured comparison in the 1.15.0 section above). |
| Browser inspection | On demand | `browser_check.mjs` provides CDP inspection; no Playwright MCP offer. |
| `context7` | *Not bundled* | Use the global server you already have; a second one causes disconnects. |

`init` verifies each server's runner (`python` for `project-suite-ctx`) before writing it and pins versions for reproducibility; if a runner is missing it omits that server instead of aborting the scaffold.

#### Using `project-suite-ctx` from a git worktree

If you run sessions inside Claude Code worktrees (`.claude/worktrees/<x>`), register `project-suite-ctx` in **project** scope (`.mcp.json` in the repo, shared by every worktree of that repo) or in **user** scope (available in all your repos) — and use `--root .` instead of a fixed root:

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

`.` resolves relative to the session's working directory, so the server serves the worktree the session is actually in — its own checkout, graph and memory — instead of always pointing at the main worktree. The script path is absolute because it lives in the plugin, not in your repo; it belongs to this machine, so keep that `.mcp.json` out of git or use user scope. `--root .` is what makes one registration work unchanged in the main tree and in every `.claude/worktrees/<x>`.

### What about the skills?

Skills **do not** consume RAM or full context: in every harness only the name and description load at startup, and the `SKILL.md` is read when invoked. That listing is the only always-on cost.

### Turning off an MCP you don't use

| Harness | One server, without uninstalling | Per repo |
|---|---|---|
| Claude Code | `/mcp` → select the server → *Disable* (saved per project, takes effect immediately) | Whole plugin: `"enabledPlugins": {"<plugin>@<marketplace>": false}` in `.claude/settings.local.json` |
| opencode | `"enabled": false` in the `mcp` block of `opencode.json` — **takes effect on session restart** | The same flag in the repo's `opencode.json`; or enable it only in the agent that uses it |
| Antigravity CLI | `agy mcp disable <name>` — **takes effect on session restart** | Whole plugin: `agy plugin disable project-suite` |
| Gemini CLI (legacy) | `gemini mcp disable <name>` | `"mcp": {"excluded": ["<name>"]}` in `.gemini/settings.json` |

**For maintainers:** a server in the plugin's `.mcp.json` with `"x-project-suite": {"startup": "off"}` is synced to opencode with `enabled: false` (configured but off). Claude Code ignores the `x-` key entirely — `"startup": "off"` is a plugin convention it does not honour, so the MCP server still starts with the session there.

## Authorship

`init` sets the author of docs and commits from your git identity (the connected GitHub user, if any) or by asking in local repos — and persists it in `CLAUDE.md`/`AGENTS.md` so it never asks twice. **LLM co-authorship is on by default**: commits record `Co-Authored-By: <Model> <<email>>` based on the active assistant or model (Claude, Gemini, ChatGPT, DeepSeek, Qwen, Kimi, etc.), unless the user turns it off at setup or in the authorship section.

## Publishing to npm

So that `opencode` can resolve `@alexprietoromani/project-suite` from the registry (like ponytail with `@dietrichgebert/ponytail`):

```bash
# 1. Login (once)
npm login

# 2. Publish
npm publish --access public
```

Afterwards, any user can install with:

```json
{ "plugin": ["@alexprietoromani/project-suite"] }
```

If the package is private, use an internal registry and change `publishConfig.access` to `"restricted"` in `package.json`.

## Supported agents

| Agent | Status | Installation |
|---|---|---|
| Claude Code | ✅ Full | `/plugin marketplace add AlexPrietoRomani/project-suite` |
| opencode | ✅ Full | v2: `{ "plugins": [...] }` in `opencode.json`/`cli.json` or `opencode plugin add`; v1: `{ "plugin": [...] }` |
| Antigravity CLI | ✅ Full | `agy plugin install https://github.com/AlexPrietoRomani/project-suite` |
| Codex | ✅ Full | Native support via `.codex-plugin/plugin.json` and `.agents/plugins/marketplace.json` (exposes all 25 skills, commands, `.mcp.json` and `AGENTS.md`) |
| Gemini CLI | ⚠️ Legacy (enterprise / API keys) | `gemini extensions install https://github.com/AlexPrietoRomani/project-suite` |
| Cursor / Windsurf | 🔜 Coming soon | Requires `.cursor/rules/` and `.windsurf/rules/` |

## FAQ

**Can I skip planning for something trivial?**
Nothing stops you, but the plugin's discipline is "plan first" even for small changes — the cost of a one-Tarea Fase is low compared to code with no trace of why it exists.

**What happens if `verificar-dod` fails?**
`construir` stops that branch, does not tick the checkbox, and reports which DoD item failed (red test, lint warnings, undocumented DB change). You decide: fix or replan.

**Why aren't working docs (`plan/`, `task/`, `logs/`) versioned by default?**
They are process state, not the project's shareable contract. The spec (`description`, `architecture`, `db`, `ejecucion`) is always versioned. If you work in a team and want to share the plan, set `version_working_files` to `yes`.

## Method

6 chained templates (`templates/`): `description_proyecto` → `architecture` → `diseno_db` → `plan_maestro` → `tareas` → `ejecucion`. It is a domain-specific, document-anchored version of the `superpowers` flow (brainstorming → writing-plans → subagent-driven-development → TDD → verification).

## License

MIT.
