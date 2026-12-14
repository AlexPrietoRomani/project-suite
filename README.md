<h1 align="center">project-suite</h1>

<p align="center">
  <em>Plan in documents first. Code follows the plan, never the other way around.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-1.14.5-111111?style=flat-square" alt="Version">
  <img src="https://img.shields.io/badge/npm-@alexprietoromani%2Fproject--suite-CB3837?style=flat-square" alt="npm package">
  <img src="https://img.shields.io/badge/works%20with-Claude%20Code%20%7C%20opencode%20%7C%20Antigravity%20%7C%20Codex-111111?style=flat-square" alt="Works with Claude Code, opencode, Antigravity and Codex">
  <img src="https://img.shields.io/badge/skills-25-111111?style=flat-square" alt="25 skills">
  <img src="https://img.shields.io/badge/commands-8-111111?style=flat-square" alt="8 commands">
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

Since **1.12.0**, one deterministic Node engine (`hooks/project-suite-guardrails.js`) powers three guards shared by Claude Code (`hooks/hooks.json`), Antigravity (`hooks.json` at the repo root) and OpenCode v1/v2 (`.opencode/plugins/project-suite.mjs`):

- **`PreToolUse` — `protectSpecs`:** blocks edits to approved specs (`description_proyecto.md`, `architecture.md`, `diseno_db.md`) once a plan exists; override with `PROJECT_SUITE_ALLOW_SPEC_EDIT=1`.
- **`PostToolUse` — `postEditLint`:** runs `ruff check --no-fix` on `.py` and `cargo clippy` on `.rs`, skipping silently when the tool is not installed.
- **`Stop` — `stopGate`:** warns or blocks on a stale board or `architecture.html`; configured as `off` / `warn` / `block` in `.project-suite/config.json`, with anti-loop protection (`stop_hook_active` / `continuationActive`).

### 1.14.5 — `ctx_graph` depth=1 default and real 4-harness verification

A patch release: `ctx_graph` `callers`/`callees` now default to `depth=1` (direct neighbours only, no oversized traversals), and the MCP surface is verified with real clients on all four harnesses (Claude Code `haiku` OAuth, Codex `luna`, Antigravity `hydrogen`, OpenCode `muse-ember-1.1-free`). Prepared in the PR branch, not yet published.

### 1.14.4 — real-client verification with Codex and Claude Code (via Ollama)

A verification patch (no product code changes): an `mcp_tool_call` to `ctx_search` completed against a real Codex client with the server's result (`error: null`). With a real Claude Code client via LiteLLM + local Ollama (`qwen2.5-coder:7b`, `MAX_THINKING_TOKENS=0`), a `tool_use` to `ctx_search` returned the server's `tool_result` — closing the 1.14.3 pending item ("`tools/call` pending OAuth re-login") without using OAuth.

### 1.14.3 — Claude Code handshake verification

A verification patch (no code changes): the MCP server's `initialize` handshake was verified against a real Claude Code session (connected, `hasTools`, `serverVersion` reported, ephemeral `--strict-mcp-config`, $0). `tools/call` remains pending OAuth re-login (the local OAuth session had expired).

### 1.14.2 — per-message BOM, pure dry-run, live anchors, and edit-aware dedup

A patch release: the MCP server strips a UTF-8 BOM per message (not only at stream start), the migration dry-run is now pure (it opens or creates no graph), memory anchors are born live only (found in the graph or on disk), and re-migration deduplicates by edit (`source_key` updates the existing row). Verified in a real repo (`charlas`) with a real prune (`stale=0`) and a real OpenCode handshake.

### 1.14.1 — MCP BOM framing, combined anchors, and two-part migration headers

A patch release: the lightweight MCP server now strips a leading UTF-8 BOM once at stream start (both NDJSON and Content-Length framing), `ctx_graph` anchoring also matches the combined `path::symbol` form, and `memory migrate` accepts two-part log headers (`## YYYY-MM-DD — title`) in addition to three-part ones. Verified with a real migration in an external repo (local scope, idempotent on re-run).

### 1.14.0 — unified native engine (CodeGraph + graph-aware memory) and lightweight MCP

Since **1.14.0**, structural and episodic memory are resolved by our own native engine — no external `codegraphcontext`/`engram` dependencies: `scripts/code_graph.py` builds the code graph, `scripts/memory_store.py` is the graph-aware memory store (with `memory migrate` for repos that already keep `docs/logs/log.md`), both invoked CLI-first via `python scripts/suite.py graph ...` and `python scripts/suite.py memory ...` (0 MB resident RAM, 0 fixed tokens per turn). The optional MCP surface is our own lightweight `project_suite_mcp.py` (server `project-suite-ctx`, 4 progressive-disclosure tools, `"x-project-suite": {"startup": "off"}`); `playwright` stays opt-in for web/UI. Scope (`local`/`global`/`both` for memory, `local`/`global` for the graph) is configured at `/init` (`--memory-scope`/`--graph-scope`) and persisted in `.project-suite/config.json`.

### 1.13.1 — `frontend-design` skill (25th) with Impeccable vocabulary

Since **1.13.1** the catalog grows to 25 skills with `frontend-design`: distinctive, production-grade frontend design built on the compact vocabulary of `pbakaus/impeccable` (Apache-2.0) — `critique`, `polish`, `distill` — with progressive references for UI critique/polish, typography/color/layout, and HTML reports, linked from `frontend-standards`.

### 1.13.0 — unhobbling + explicit Antigravity/Orca support

Since **1.13.0** the always-on text is pruned ("unhobbling"): with the deterministic hooks above enforcing the gates in code, the verbal boosters were trimmed, `N1 → N3` direct dispatch is allowed for simple 1-2 file tasks, and the Cold Audit is scoped to Sub fase/Fase closes instead of every micro-task. Antigravity dispatch is now explicit (`agy -p --model ...`, `EnableSubagentTools` for `invoke_subagent`, N3 `flash`), and Orca workers are launched with an explicit `--model`, distinguishing a persistent N2 Specialist worker from an ephemeral N3 Executor worker. An opt-in external N3 executor (`executorExterno` in `.project-suite/config.json`, default `null`) covers non-sensitive work only.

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

### Worktree per Fase

`docs/plan/` and `docs/task/` are gitignored on purpose, so **git does not carry them** into a worktree: `/fase F7` copies them, and only those of that Fase. When each Sub fase closes, `--sync` returns them to the main repo — the plan goes back to main by sync, not by merge, so a long branch never leaves main with a lying plan.

### The plan corrects itself

When each Sub fase closes, `construir` contrasts what was learned against the pending Sub fases of the same Fase and rewrites them if needed, inserting corrective Tareas **inside the current Fase** —never as a new Fase at the end— and tagging each touched block with `> ⟳ Ajustado en SF{x.y} — <reason>`. It always warns; it only asks permission if the adjustment would change the Fase's global deliverable.

## Deterministic CLI Suite & Governance

`project-suite` does not rely solely on LLMs for mechanical invariants. It ships a suite of deterministic, zero-dependency CLI tools (Python standard library only) under `scripts/` to govern the repository, enforce quality gates, and operate directly from the terminal or CI/CD pipelines:

| Script | Responsibility | Key Flags / Commands |
|---|---|---|
| `scripts/suite.py` | Unified project governance CLI. Single entry point for status checks and maintenance. | `status`, `verify`, `sync`, `audit`, `hooks`, `dod`, `mcp-audit` |
| `scripts/scaffold_project.py` | Deterministic spec-driven project scaffolder. Generates templates, rules, and configuration. | `--visibility`, `--agent`, `--orchestration`, `--stack`, `--rules` |
| `scripts/nueva_fase.py` | Deterministic new Fase generator. Scaffolds `fases/FNN-slug.md`, updates `plan_maestro.md`, and rebuilds the board index with zero drift. | `--title`, `--objetivo`, `--subfases` |
| `scripts/verificar_dod.py` | Deterministic Definition of Done gate. Evaluates tests, coverage, DB drift, and emits auditable JSONL receipts. | `--fase`, `--subfase`, `--tarea`, `--json` (writes to `docs/logs/recibos/`) |
| `scripts/auditar_coherencia.py` | Static drift auditor between `architecture.md`/`diseno_db.md` and real application/SQL code. | `--strict`, `--fix` |
| `scripts/log_index.py` | Indexer for transferable engineering `Cues` and classification of `DOM` (domain) vs `INV` (invariants) in `docs/logs/log.md` (Harness² foundation). | `--resumen`, `--formato json` |
| `scripts/install_hooks.py` | Native Git Hooks manager (`pre-commit` and `pre-push`) with built-in secret and forbidden artifact scanning. | `--verify`, `--uninstall` |

## 3-Level Hierarchical Orchestration

Project-suite coordinates execution across a 3-level hierarchy (`Orchestrator -> Specialist -> Executor`), governed by `.project-suite/orchestration.json`:

```mermaid
flowchart TD
    N1["Level 1: Orchestrator\n(fable/opus | sol | neon)\nGlobal vision • Digests phases • No direct code"]
    N2["Level 2: Specialists\n(sonnet | terra | hydrogen)\nfront • back • db • qa • docs • plugin\nPersistent session (reuse chat, -2 for concurrency)"]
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
- **Level 3 — Executors:** Fast, lightweight ephemeral subagents with minimal context for a single task or atomic action. Dispatched by Specialists (for small tasks) or by the Orchestrator (for reports, DoD verification, and Cold Audits).

### Model presets by coding harness

| Coding Harness | Level 1: Orchestrator | Level 2: Specialist (`front`, `back`...) | Level 3: Executor (Tasks / Reports / Cold Audit) |
|---|---|---|---|
| **Claude Code** | `fable` / `opus` | `sonnet` (Sonnet 5.5) | `haiku` (Haiku 5.5) *(fallback to `sonnet` for heavy reasoning)* |
| **Codex** | `sol` | `terra` | `luna` |
| **Antigravity** | `neon` (`gemini-4-neon-medium`) | `hydrogen` (`gemini-4-hydrogen-medium`, reused via `conversationId` or `agy -p --model`) | `flash` (ephemeral 1-task, or `invoke_subagent` `pro\|flash\|flash_lite`) |
| **OpenCode** | Active provider (`opus` / `sol` / `neon` / `model`) | Domain model (`sonnet` / `terra` / `hydrogen` / `model`) | Lightweight model (`haiku` / `luna` / `flash` / `small_model`) |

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

**Architecture and language standards:** `frontend-standards`, `frontend-design`, `backend-standards`, `python`, `r`, `rust`, `astro`, `sql`, `ts`, `webapp`.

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
  "version": "1.14.5",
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

**The plugin does not bundle any MCP server.** Every MCP server is a process that starts with the session, whether you use it or not: neither Claude Code, nor opencode, nor Antigravity have lazy startup for local (stdio) servers. That is why `init` writes them only into the repo that will use them.

| Server | Scope | Why |
|---|---|---|
| `playwright` | Per project (web/UI apps) | `init` adds it for user-simulation tests. |
| `codegraphcontext` | Per project, opt-in | `init` asks. Indexes code into a graph (`uvx --with kuzu codegraphcontext==0.6.13 mcp start`). Measured footprint: **~250 MB RSS per session** (uvx + worker + kuzu), idle CPU ~0.4%. On Windows it uses **KuzuDB**; FalkorDB Lite is Unix-only. |
| `context7` | *Not bundled* | Use the global server you already have; a second one causes disconnects. |

`init` verifies each server's runner (`npx`, `uvx`) before writing it and pins versions for reproducibility.

> Up to 1.3.x the plugin shipped `codegraphcontext` globally. If you want it in a repo, run `init` or copy the step-7 block from [`commands/init.md`](commands/init.md) into its `.mcp.json`.

### What about the skills?

Skills **do not** consume RAM or full context: in all three harnesses only the name and description load at startup, and the `SKILL.md` is read when invoked. That listing is the only always-on cost.

### Turning off an MCP you don't use

| Harness | One server, without uninstalling | Per repo |
|---|---|---|
| Claude Code | `/mcp` → select the server → *Disable* (saved per project, takes effect immediately) | Whole plugin: `"enabledPlugins": {"<plugin>@<marketplace>": false}` in `.claude/settings.local.json` |
| opencode | `"enabled": false` in the `mcp` block of `opencode.json` — **takes effect on session restart** | The same flag in the repo's `opencode.json`; or enable it only in the agent that uses it |
| Antigravity CLI | `agy mcp disable <name>` — **takes effect on session restart** | Whole plugin: `agy plugin disable project-suite` |
| Gemini CLI (legacy) | `gemini mcp disable <name>` | `"mcp": {"excluded": ["<name>"]}` in `.gemini/settings.json` |

**For maintainers:** a server in the plugin's `.mcp.json` with `"x-project-suite": {"startup": "off"}` is synced to opencode with `enabled: false` (configured but off). Claude Code ignores the `x-` key.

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

7 chained templates (`templates/`): `description_proyecto` → `architecture` → `diseno_db` → `plan_maestro` → `tareas` → `log` → `ejecucion`. It is a domain-specific, document-anchored version of the `superpowers` flow (brainstorming → writing-plans → subagent-driven-development → TDD → verification).

## License

MIT.
