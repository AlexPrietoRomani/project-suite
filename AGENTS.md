# project-suite — Agent operating rules

> Spec-driven project. Docs are the source of truth. Doc language: es.

## Before doing anything
1. Lee los que existan: `docs/description_proyecto.md`, `docs/architecture/architecture.md`, `docs/db/diseno_db.md` y el plan y el tablero del track (`python scripts/tablero.py --rutas`).

## Planning gate
2. Cambio nuevo: si requiere Fase nueva, corre `/nueva-fase` (draft en `plan_maestro.md` + `fases/`) antes de codificar. `tareas.md` es índice, se regenera con `tablero.py --indice`.

## Building
3. Implementa con `construir`. Standards por extensión: `.py`→python-standards, `.R`→r-standards, `.rs`→rust-standards, `.astro`→astro-standards, `.sql`→sql-standards, `.ts`/`.tsx`→ts-standards, webapp→webapp-standards.
4. Cada Tarea: tests unitario + simulación (`testear`) y `verificar-dod` antes de `[X]`.

## Orquestación multi-agente
Jerarquía `Orquestador -> Especialista -> Ejecutor` (`N1 -> N2 -> N3`), por costo: lo caro (leer/generar mucho) va al nivel barato. En tarea simple de 1-2 archivos, N1 puede ir directo a N3 o worker único (evita ~55% de sobrecosto). Los hooks deterministas (PreToolUse/PostToolUse/Stop) refuerzan los gates; este texto fija criterios, no rituales.
- **N1 Orquestador:** digiere y valida; no edita código, salvo un cambio pequeño y ya claro de 1 o 2 archivos. Lanza Ejecutores para reportes, validaciones o Auditoría en Frío.
- **N2 Especialistas (`front`, `back`, `db`, `qa`, `docs`, `plugin`):** reciben Sub fase digerida y sus fuentes (ruta y sección, o cita del usuario); si chocan, avisan. Reutiliza su chat; `{especialista}-2` solo si hay paralelo del mismo dominio sin compartir archivos.
- **N3 Ejecutores:** rápidos; los lanza N2 (Tareas) o N1 (reportes/validaciones/Auditoría en Frío, o directo en tarea simple).
- **Verificación Activa (Cero Confianza Ciega):** N1 revisa `git diff --stat`, archivos reales y tests/DoD; no aprueba por reporte verbal. Auditoría en Frío solo al cerrar Sub fase/Fase y en `/nueva-fase`, `especificar`, `planificar` (no por micro-tarea).
- **Presets (`N1 -> N2 -> N3`):** Claude (`opus -> sonnet -> haiku`), Codex (`sol -> terra -> luna`), Antigravity (`neon -> helium -> flash`; `agy -p --model`, `invoke_subagent` `pro|flash|flash_lite`), OpenCode (`model -> specialist -> small_model`).
- **Privado vs. Público (`.project-suite/orchestration.json`):** privado = `single-agent`; público con Orca = `multi-agent-orca` (`opencode2`/`claude`/`codex`). Se cambia en `/init` o `/modo orquestacion`.

## Committing & PRs
5. `semantic-commit` por commit, `pull-request` por PR. No saltes hooks/firma salvo pedido explícito.

## Coherence & incidents
6. Tras implementar/refactorizar: `auditar-coherencia` (`architecture.md`/`diseno_db.md` fieles al código).
7. Bloqueo: consulta `bitacora`; resuelto, regístralo ahí.

## Diagrams
8. Diagramas con `generar-diagramas` (Mermaid). Sin imágenes generadas en `.md`.

## Commands
- `/init [idea]` — scaffold spec-driven project
- `/nueva-fase [cambio]` — gate: draft Fase before coding
- `/fase [FNN|SFx.y]` — worktree+branch for Fase/Subfase
- `/track [<slug>|nuevo ...]` — parallel plan tracks
- `/modo [estricto|relajado|delegacion-total|off|orquestacion]` — mode/topology
- `/review [commit]` — diff vs plan
- `/audit` — drift vs architecture/diseno_db
- `/help` — quick reference

## Skills (25)
**Docs:** especificar, planificar, bitacora, ejecucion
**Quality loop:** construir, testear, verificar-dod, auditar-coherencia
**Standards:** frontend, frontend-design, backend, python, r, rust, astro, sql, ts, webapp
**Packaged:** orquestador, generar-diagramas, semantic-commit, pull-request, triage-repo, caveman, visualizar-datos

---

## Maintainer notes (plugin repo only)

This repository **is** the `project-suite` plugin. Canonical source:
- `skills/<name>/SKILL.md` — the 25 skills (single source of truth)
- `commands/*.md` — the 8 commands
- `.mcp.json` — bundled MCP servers (empty by design; servers are opt-in per project via `init`)
- `templates/` — the 7 doc templates + `templates/generated/`
- `.claude-plugin/` — Claude Code plugin manifest

Generated (do NOT hand-edit):
- `.opencode/skills/`, `.opencode/command/`, `opencode.json` — produced by `scripts/sync_opencode.py`

Workflow: edit canonical → `python scripts/sync_opencode.py` → `python scripts/validate_plugin.py` → commit.
