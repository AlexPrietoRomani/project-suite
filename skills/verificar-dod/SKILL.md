---
name: verificar-dod
description: 'Gate de Definition-of-Done por Tarea: corre tests, cobertura vs umbral, lint sin warnings, DB/env docs y tablero coherente. Reporta pass/fail antes de marcar [X] o commitear. CARGA al cerrar tarea.'
when_to_use: Antes de marcar una Tarea como [X] o de commitear su trabajo.
allowed-tools: Read Grep Glob Bash Skill
---

# verificar-dod — Gate de Definition of Done por Tarea

Ejecuta el Definition of Done (DoD) de una Tarea del Plan Maestro y reporta pass/fail por cada item. Es el guardián que habilita (o bloquea) el `[X]` de la Tarea y el commit posterior. No commitea ni marca checkboxes por su cuenta: verifica y decide.

## Flujo

0. **Ejecución determinista automatizada (CLI).** El agente (o el desarrollador) puede ejecutar directamente `python scripts/verificar_dod.py --tarea <ID_TAREA> --json` para correr de forma determinista la suite de tests, la sintaxis de Python (no lint: eso es el Item 4), sincronización `--check` de `diseno_db.html` / `architecture.html` (y `log.md` si el repo conserva uno), `tablero.py --verificar` y emitir automáticamente el recibo en `docs/logs/recibos/dod-receipts.jsonl`. Si el script retorna código `0` (`PASS`), los chequeos mecánicos base están cubiertos.
   - **Modo TDD opcional:** si la Tarea sigue disciplina Red→Green, ejecuta `python scripts/verificar_dod.py --record-red --tarea <ID> --test-cmd "<comando>"` antes de implementar para registrar el fallo inicial (exige un test fallido reconocido, no solo un código de error), y valida la transición al cerrar con `python scripts/verificar_dod.py --tarea <ID> --tdd`.
   - **Atribución de rojos y mutación segura:** si aparecen fallos en tests preexistentes, distingue entre rojos propios vs. heredados con `python scripts/verificar_dod.py --atribuir-rojos --base <ref> --test-cmd "<comando>"`. Para evaluar calidad de tests en módulos críticos, corre mutaciones seguras vía `python scripts/mutar.py` (`python scripts/suite.py mutate`); código 3 es sin veredicto: no lo cuentes como mutante muerto.

1. **Entrada.** Recibe un ID de Tarea (ej. `T1.1.1`) o toma la Tarea del contexto actual. Localiza su definición en el tablero del track activo —en el archivo de su Fase, `fases/FNN-*.md`— y en su `plan_maestro.md` (rutas: `python scripts/tablero.py --rutas`) (macro-objetivo, Entregable, Criterios de Aceptación, y sus bloques `Test Unitario` + `Test de Simulación de Usuario`). Lee el **Apéndice A — Definition of Done (DoD) Global** del `plan_maestro.md` (derivado de `templates/plantilla_plan.md`), que fija los 5 requerimientos innegociables.

2. **Item 1 — Tests unitarios + simulación de usuario en verde.** Delega en la skill `testear` (Skill tool) para materializar/correr los dos niveles obligatorios de la Tarea. Confirma que **todos** los tests declarados en los bloques `Test Unitario` y `Test de Simulación de Usuario` corren y pasan, y que cubren casos óptimos y de error.

3. **Item 2 — Cobertura ≥ umbral de referencia.** Ejecuta el runner con reporte de cobertura del stack detectado (ej. `pytest --cov`, `vitest --coverage`, `jest --coverage`, `covr` en R, `cargo tarpaulin`/`cargo llvm-cov` en Rust). Compara el porcentaje contra el umbral de referencia declarado en las Convenciones/Estrategia de Pruebas del `plan_maestro.md`. Si el plan no fija un umbral explícito, lo señala como faltante en vez de asumir uno.

4. **Item 3 — Tests limpios en local (y CI si existe).** Verifica que la suite corre limpia en local (sin tests saltados o marcados como esperados-fallando sin justificación). Si el repo tiene configuración de CI (`.github/workflows/`, `.gitlab-ci.yml`, etc.), confirma que el pipeline de tests está definido y no está silenciado; si no hay CI, lo indica como "no aplica / no configurado" sin marcarlo como fallo.

5. **Item 4 — Lint/format con 0 warnings.** Corre los linters y formateadores del stack (ej. `ruff`/`black` en Python, `eslint`/`prettier` en TS/JS, `lintr`/`styler` en R, `clippy`/`rustfmt` en Rust, según los `*-standards` aplicables). Exige **0 warnings** y ninguna exclusión artificial (`# noqa`, `eslint-disable`, `#[allow(...)]`) sin justificación registrada.

6. **Item 5 — Cambios de DB/env documentados.** Si la Tarea tocó esquema de datos o variables de entorno, verifica que quedaron reflejados: nuevas tablas/columnas/índices/migraciones en `docs/db/diseno_db.md` (diccionario de tablas, ER, matriz de accesos), nuevas variables en `.env.example`, y flujos/scripts/ADRs afectados en `docs/architecture/architecture.md`. Detecta drift comparando lo declarado en los docs contra los archivos reales de migración/DDL/config; ante divergencias sugiere invocar `auditar-coherencia` para el análisis profundo. Si la Tarea modificó `docs/db/diseno_db.md` o `docs/architecture/architecture.md`, corre y exige que pasen `python scripts/render_db_html.py --check` y `python scripts/render_arch_html.py --check` respectivamente. Solo si el repo conserva un `docs/logs/log.md`, corre además `python scripts/log_index.py --check`.

7. **Item 6 — Tablero coherente.** Corre `python scripts/tablero.py --verificar`: el índice de la portada tiene que reflejar las Fases y Sub fases reales de `fases/`. Un índice viejo hace que el estado que se lee no sea el estado que hay.

8. **Item 7 — Plan sincronizado (solo en worktree).** Si el trabajo ocurre en una worktree creada con `/fase`, corre `python scripts/tablero.py --sync` y exige que no queden divergencias pendientes. Los documentos del plan están gitignorados: el merge no los lleva, el sync sí.

9. **Item 8 — Recibo de Evidencia (Receipt auditable).** Para mantener el tablero (`tareas.md` y `fases/FNN-*.md`) limpio y sin contaminación de logs extensos, ante un veredicto VERDE emite y persiste un **Recibo de DoD** auditable en `docs/logs/recibos/dod-receipts.jsonl`.
   - **Revisión ciega opcional (Tareas críticas).** Antes de emitir el recibo, si la Tarea toca seguridad, datos/migraciones, auth, concurrencia o dinero (o el usuario lo pide), corre `/review --blind` sobre el diff de la Tarea: 2 jueces con contexto limpio (**Juez A — Riesgo y Resiliencia**, **Juez B — Arquitectura y Estándares**) consolidados en **Bloqueantes** vs **Sugerencias**. Cualquier Bloqueante impide el veredicto VERDE y el recibo hasta resolverse; las Sugerencias se registran como deuda o Tarea futura, no bloquean.
   El recibo registra:
   ```json
   {
     "timestamp": "<ISO 8601>",
     "tarea_id": "<ID_TAREA>",
     "status": "PASS",
     "items": {
       "tests": "PASS",
       "sintaxis": "PASS",
       "docs_sync": "SKIP",
       "tablero": "PASS",
       "visual_gate": "SKIP"
     },
     "agente": "<modelo_activo>",
     "commit": "<sha de HEAD>",
     "arbol_limpio": false,
     "comando": "<comando de tests>",
     "tests": {"corridos": 42, "fallidos": 0, "omitidos": 1},
     "duracion_s": 12.3,
     "sin_comprobar": ["lint", "cobertura"]
   }
   ```

10. **Al cerrar una Fase con mediciones.** Corre `python scripts/verificar_dod.py --tarea F05` con el ID de la Fase: si el repo tiene `docs/mediciones/registro.jsonl`, exige ahí cada clave que la Fase declaró en su línea `- **Mediciones:**`. Reglas en [`references/mediciones.md`](references/mediciones.md).

11. **Veredicto.** Consolida el resultado por item y decide si la Tarea puede cerrarse.

Para validación de UI/frontend sin Playwright MCP, usa `node scripts/browser_check.mjs inspect <url>` o `flow`. El gate diferencial `--visual-evidence <archivo>` de `verificar_dod.py` pide el JSON de `browser_check.mjs … --out-json <archivo>` y se activa cuando hay cambios sin commitear en archivos UI (`*.html|*.css|*.tsx|*.jsx|*.astro|*.vue|*.svelte`); con el árbol limpio queda sin comprobar. Si además sale un `AVISO` de capturas, haz la revisión en pantalla de `frontend-standards` o repite el aviso al reportar: no cambia el veredicto.

## Reglas / Salida

- **Tablero limpio:** El tablero (`tareas.md`) y el archivo de la fase (`fases/FNN-*.md`) solo mantienen checkboxes limpios y concisos. Toda la evidencia detallada de auditoría se guarda en `docs/logs/recibos/dod-receipts.jsonl`.
- **"Sin comprobar" no es verde.** Si el veredicto dice `PASS con N sin comprobar (…)`, repítelo tal cual al reportar y comprueba a mano lo que falte antes de marcar `[X]`. `lint` y `cobertura` salen siempre ahí: el script no los corre, los cubren los Items 2 y 4.
- **Sin pruebas comprobadas no hay verde.** Si el repo tiene código y el script no reconoce ninguna prueba corrida, falla. `--sin-pruebas "<motivo>"` lo permite y deja el motivo en el recibo: úsalo solo si la Tarea es de documentos o si leíste en la salida del corredor que las pruebas pasaron, y repite el motivo al reportar.
- **Reporta pass/fail por cada item del DoD**: los 5 del Apéndice A del plan, más los del tablero (índice al día, plan sincronizado y emisión de recibo), con evidencia concreta: comando ejecutado, salida relevante, porcentaje de cobertura vs umbral, y ruta del doc actualizado. Nada de "todo OK" genérico.
- **Si cualquier item falla, NO habilita el `[X]`** de la Tarea y enumera exactamente qué falta para pasar el gate (ej. "cobertura 71% < umbral 80%", "3 warnings de ruff en `src/logic/pricing.py`", "columna `orders.discount_pct` no está en `diseno_db.md`").
- **No commitea.** El commit es responsabilidad de la skill `semantic-commit`; `verificar-dod` es el gate previo. Tampoco marca checkboxes: el `[X]` lo aplica `construir` (o el usuario) **solo** tras un veredicto verde.
- **No inventa criterios.** Se ciñe al DoD del `plan_maestro.md`; si un item no es determinable (ej. no hay umbral de cobertura definido, o no hay CI), lo declara como faltante/no-aplica en lugar de aprobarlo o inventarlo.
- **Terminal state:** entrega el reporte pass/fail. En verde, emite el recibo, sugiere marcar la Tarea `[X]` (vía `construir`) y continuar con `semantic-commit`. En rojo, entrega la lista accionable de bloqueos y, si hay drift docs↔código, deriva a `auditar-coherencia`; ante un bloqueo recurrente, sugiere registrar el incidente con `bitacora`.
