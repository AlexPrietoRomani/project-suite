## Authorship
- **Author (docs + commits):** {{AUTHOR_NAME}} <{{AUTHOR_EMAIL}}> (`git config user.name`/`user.email`, campo `author:`). No cambiarlo salvo pedido del usuario.
- **LLM co-authorship:** {{COAUTHOR_POLICY}} (defecto **active_model**: trailer `Co-Authored-By` del modelo activo salvo **none** o pedido contrario).

## Before doing anything
1. Lee los que existan: `docs/description_proyecto.md`, `docs/architecture/architecture.md`, `docs/db/diseno_db.md` y plan+tablero del track (`python scripts/tablero.py --rutas`).

## Planning gate
2. Cambio nuevo: si requiere Fase nueva, corre `/project-suite:nueva-fase` (draft en `plan_maestro.md` + `fases/FNN-*.md`) antes de codificar. `tareas.md` es índice.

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
- **Modo de sesión:** skill `orquestador` (25 skills, incl. `frontend-design`) — Orquestador por defecto o Directo/Simple; `/modo delegacion-total` = el Orquestador solo edita cambios pequeños de 1 o 2 archivos.
- **Privado vs. Público (`.project-suite/orchestration.json`):** privado = `single-agent`; público con Orca = `multi-agent-orca` (`opencode2`/`claude`/`codex`). Se cambia en `/init` o `/modo orquestacion`.

## Committing & PRs
5. `semantic-commit` por commit, `pull-request` por PR, con el **Author** y co-autoría LLM de arriba salvo desactivación. No saltes hooks/firma salvo pedido explícito.

## Coherence & incidents
6. Tras implementar/refactorizar: `auditar-coherencia` (`architecture.md`/`diseno_db.md` fieles al código).
7. Bloqueo: consulta `bitacora`; resuelto, regístralo ahí.

## Diagrams
8. Diagramas con `generar-diagramas` (Mermaid). Sin imágenes generadas en `.md`.

## Mode
9. El hook inyecta el modo activo (**estricto** por defecto, **relajado**/**delegacion-total**) cada sesión, incluso tras `/clear`/`/compact`. Cambiar con `/project-suite:modo [estricto|relajado|delegacion-total|off]`.

## Keeping this file in sync
Si editas estas reglas a mano, espeja el cambio en el otro archivo (`CLAUDE.md`/`AGENTS.md`) si existe: ambos se generan de la misma fuente.
