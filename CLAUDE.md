# project-suite — Agent operating rules (maintaining this plugin)

> This repo IS the project-suite plugin. These rules are for an agent helping maintain/extend it — not the rules `init` generates for a TARGET project (those live in `templates/generated/rules-body.tmpl.md`).

## Before doing anything
1. Read `docs/description_proyecto.md`, `docs/architecture/architecture.md`, `VERSIONING.md`, and, if this checkout has them (they are gitignored), the active track's plan and split board (`python scripts/tablero.py --rutas` → `plan_maestro.md`, cover `tareas.md`, and `fases/FNN-*.md`).

## Versioning (strict)
2. Any new skill, command, agent, MCP server, or dependency → bump MINOR in `.claude-plugin/plugin.json`. Any fix → bump PATCH. See `VERSIONING.md`. The `check-version-bump` pre-commit hook enforces this — don't bypass it with `--no-verify` unless the heuristic is genuinely wrong.

## Commit hygiene
3. Doc-only paths (`docs/`, `README.md`, `CONTRIBUTING.md`, `.github/`) are bump-exempt; a commit mixing them with functional files still needs the functional bump (`check_version_bump.py` computes it).
4. Every commit uses `/semantic-commit`. Every PR uses `/pull-request` (yes, this repo's own bundled copy — see `CONTRIBUTING.md`).
5. **LLM co-authorship:** Enabled by default with the active model's `Co-Authored-By` trailer unless explicitly disabled.

## Multi-Agent Orchestration
Three-level hierarchy (`Orchestrator -> Specialist -> Executor`):
- **Level 1 — Orchestrator:** coordinates, digests Fases/Sub fases, and validates; does not write code beyond a small, clear 1-2 file change. Dispatches **Executors** for reports, validations, or Cold Audits without filling its own context.
- **Level 2 — Specialists (`front`, `back`, `db`, `qa`, `docs`, `plugin`):** receive digested Fases/Sub fases plus their sources (path and section, or the user's words) and report any mismatch. Always reuse the specialist's session; only create `{specialist}-2` when parallelizing concurrent tasks within the same domain.
- **Level 3 — Executors:** fast subagents dispatched by the Specialist (small Tareas) or by the Orchestrator (reports/audits).
- **Active Verification (Zero Blind Trust / Cero Confianza Ciega):** the Orchestrator never accepts verbal reports; it inspects `git diff --stat`, real files, and tests/DoD, and enforces a **mandatory Cold Audit** (`Auditoría en Frío`) on every `/nueva-fase`, `planificar`, `especificar`, and Sub fase/Fase close.
- **Model presets (`L1 -> L2 -> L3`):** Claude (`opus -> sonnet -> haiku`), Codex (`sol -> terra -> luna`), Antigravity (`neon -> helium -> flash`; CLI `agy -p --model` or `invoke_subagent` `pro|flash|flash_lite`), OpenCode (`model -> specialist -> small_model` per provider).
- **Session mode (`orquestador` skill, 25 skills incl. `frontend-design`; `/modo delegacion-total` = no direct edits beyond a small, clear 1-2 file change):** activates Orchestrator (default, delegates) or Direct/Simple (runs in-chat).
- **Private vs. Public (`.project-suite/orchestration.json`):** private repos default to `single-agent`; public repos with Orca enable `multi-agent-orca` (specialists in `opencode2`/`claude`/`codex` via `orca`). Configurable at `/init` or in-session with `/modo orquestacion`.

## Keeping the plugin coherent
6. After changing `skills/`, `commands/`, or `.mcp.json`: run `python scripts/sync_opencode.py`.
7. Before committing: run `python scripts/validate_plugin.py` — must print `OK`.
8. After changing hook logic (`hooks/*.js`): run `npm test` — must be all-green.
9. After changing `scripts/tablero.py`: run `python scripts/test_tablero.py` — must be all-green.
10. Board paths are never hardcoded. A repo can hold several plans (tracks); resolve paths with `python scripts/tablero.py --rutas`, and write one file per Fase under `fases/` — `tareas.md` is cover and index only, regenerated with `--indice`.
