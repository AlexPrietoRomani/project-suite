---
name: triage-repo
description: 'Triaje de issues/PRs abiertos: ejecuta scripts/triage_repo.py, cruza contra el codigo real en main y entrega un plan revisable; exige confirmacion antes de mutar GitHub.'
when_to_use: Al revisar el backlog de GitHub, antes de cerrar issues o mergear PRs, o para detectar duplicados y trabajo ya resuelto.
allowed-tools: Read Grep Glob Bash Skill
---

# triage-repo — Triaje revisable de issues y PRs

Recolecta los issues y PRs abiertos, los cruza contra el código real de la rama base y entrega un **plan de acción revisable**. Es una skill de solo lectura por defecto: nunca cierra, comenta ni mergea sin confirmación explícita del usuario.

## Flujo

1. **Ejecuta el triaje determinista.** Corre el script (solo lectura, stdlib):

   ```bash
   python scripts/triage_repo.py --root . --base-branch main --limit 100 --stale-days 30
   ```

   Usa `--json` si necesitas procesar el plan por máquina. Si `gh` no está instalado o no está autenticado, el script degrada y lo reporta en `warnings`; no inventes datos faltantes.

2. **Lee el plan y sus clasificaciones.** El script clasifica cada ítem de forma heurística:

   | Clasificación | Significado | Acción propuesta |
   |---|---|---|
   | `posiblemente_resuelto` | Un commit de la rama base referencia `#NN` o repite el título | Verificar el código en `main` y proponer cierre |
   | `posible_duplicado` | Título similar a otro ítem abierto del mismo tipo | Fusionar o cerrar el duplicado |
   | `stale` | Sin actividad más de `--stale-days` | Repreguntar o proponer cierre por inactividad |
   | `requiere_reproduccion` | Bug etiquetado/detectado o PR en borrador | Reproducir/terminar antes de tocar código |
   | `listo_para_revisar` | PR no borrador o issue sin señales de duplicado/resolución | Revisar normalmente |

3. **Cruza cada candidato contra el código real en `main`.** La heurística del script es solo una pista: con `Read`/`Grep`/`Glob` confirma si el bug ya está corregido o la feature ya existe, y con `Bash` usa comandos de solo lectura como `git log`, `git diff`, `gh pr diff <N>` o `gh issue view <N>`. Ajusta la clasificación con evidencia concreta (archivo, línea o commit).

4. **Presenta el plan de acción revisable.** Agrupa por clasificación, y para cada ítem indica: evidencia, acción propuesta (revisar, cerrar, fusionar, pedir reproducción, dejar stale) y el riesgo de equivocarse. Deja claro que **nada se ha ejecutado** todavía.

5. **Barrera de confirmación (obligatoria).** Antes de cualquier cierre, comentario, label o merge, pide confirmación explícita del usuario ítem por ítem o por lote aprobado. No asumas que un "plan revisable" es una autorización.

6. **Muta solo lo aprobado.** Tras la confirmación, ejecuta únicamente las acciones aprobadas. En merges respeta la autoría: no reescribas commits ajenos, conserva el autor original y usa la estrategia de merge acordada; un merge de PR va por la skill `pull-request`.

## Reglas / Salida

- **Solo lectura por defecto.** `scripts/triage_repo.py` nunca muta GitHub; la skill tampoco hasta la confirmación explícita del paso 5.
- **No inventa estados.** Si `gh` degrada, si una fecha es inválida o si no puedes verificar el código, dilo como "requiere verificación manual" en vez de clasificar a ciegas.
- **No cierra por stale automáticamente.** `stale` es una señal para preguntar, no una orden.
- **Respeta la autoría.** En merges no reescribas la historia ni atribuyas trabajo ajeno; conserva autores y enlaces a los PRs.
- **Terminal state.** Entrega el plan revisable (Markdown o JSON), el resumen por clasificación y la lista de acciones pendientes de confirmación. Si el usuario aprueba, ejecuta lo aprobado y registra el resultado; ante un bloqueo o `gh` caído, sugiere registrar el incidente con `bitacora`.
