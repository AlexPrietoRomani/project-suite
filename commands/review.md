---
description: "Revisa el diff actual (git diff) contra el plan y la spec: detecta codigo sin planificar, features que saltaron fases, y cambios que contradicen architecture.md o diseno_db.md."
argument-hint: "[commit|branch] [--blind]"
allowed-tools: Read Grep Glob Bash(git *) Skill Task
---

# /review — Revision de coherencia diff vs plan

Revisa los cambios recientes (diff) del repo contra el plan vigente y la spec del proyecto, y reporta desviaciones. No corrige nada — solo lista hallazgos clasificados por severidad.

## Pasos

1. **Obtener el diff.** Si `$ARGUMENTS` trae un commit o branch, usa `git diff <arg>..HEAD`; si viene vacio, usa `git diff HEAD~1` (ultimo commit) o `git diff` (staged + unstaged). Si no hay cambios, reporta "No hay diff que revisar" y detente.

2. **Leer el contrato.** Carga los documentos de referencia:
   - `docs/plan/plan_maestro.md` — Fases, Sub fases, Tareas aprobadas.
   - El tablero del track activo (`python scripts/tablero.py --rutas`) — portada con el índice, y una Fase por archivo bajo `fases/` con sus checkboxes y AC.
   - `docs/architecture/architecture.md` — decisiones de arquitectura.
   - `docs/db/diseno_db.md` — modelo de datos.
   Si alguno no existe, salta ese punto de referencia y avisa.

3. **Analizar el diff contra el contrato.** Para cada archivo modificado en el diff, clasifica el cambio:
   - **OK** — el cambio cae dentro de una Tarea del tablero, en curso (`[ ]` o `[/]`) o cerrada (`[X]`), y respeta architecture.md/diseno_db.md.
   - **SIN PLAN** — el cambio implementa algo que no esta en ninguna Tarea abierta ni cerrada.
   - **FUERA DE FASE** — el cambio pertenece a una Fase distinta de la que se esta trabajando.
   - **CONTRADICCION** — el cambio contradice una decision documentada en architecture.md o diseno_db.md (ej: cambio de esquema de DB sin actualizar diseno_db.md, o end-point nuevo sin actualizar architecture.md).
   - **TEST FALTANTE** — el cambio modifica logica de negocio pero no incluye tests asociados a la Tarea correspondiente.

   *Opción Auditoría en Frío (Zero-Context Review):* El Orquestador puede lanzar un **Ejecutor de Nivel 3** (`haiku`, `luna`, `flash_lite`) sin contexto previo de la sesión (`skills/especificar/references/auditoria-en-frio.md`) con las lentes `comprehension` (para verificar que el diff sea comprensible y explícito sin supuestos ocultos) y `design-critic` (para cazar condiciones de carrera, rotura de invariantes o casos borde no cubiertos en los tests), contrastando el diff exclusivamente contra los contratos relevantes.

4. **Modo `--blind` — Revision Adversarial Ciega con doble juez (opcional).** Si el argumento incluye `--blind`, lanza **2 subagentes en paralelo con contexto limpio** (cero historial de esta conversacion). No les pases tu analisis ni tus conclusiones: cada juez recibe unicamente (a) el `git diff` del rango revisado, (b) la spec de la Fase/Tarea actual (`fases/FNN-*.md`) y (c) los `*-standards` aplicables a los archivos del diff.
   - **Juez A — Riesgo y Resiliencia:** busca edge-cases, regresiones, manejo de errores, seguridad, bugs logicos y de concurrencia, y casos borde no cubiertos por tests.
   - **Juez B — Arquitectura y Estandares:** valida coherencia con `docs/architecture/architecture.md` y `docs/db/diseno_db.md`, cumplimiento de los `*-standards` del lenguaje y mantenibilidad.
   - **Consolidacion:** deduplica hallazgos y clasificalos en **Bloqueantes** (seguridad, perdida de datos, contradiccion con docs, test rojo o bug reproducible) vs **Sugerencias** (mejoras no bloqueantes). Si los jueces discrepan sobre un Bloqueante, marcalo "requiere verificacion manual" en vez de descartarlo.
   - Si `--blind` no esta presente, salta este paso y aplica solo la revision de coherencia de los pasos previos.

5. **Reportar.** Lista los hallazgos agrupados por severidad:
   - **CRITICO** — contradicciones con la spec o cambios que rompen el contrato de datos.
   - **ALERTA** — codigo sin planificar o fuera de fase.
   - **INFO** — tests faltantes o documentacion desactualizada.
   En modo `--blind`, reporta primero **Bloqueantes** vs **Sugerencias** y mapea cada uno a su severidad. Incluye el archivo, linea aproximada, y que Tarea/Fase deberia cubrir ese cambio.

6. **Sugerir accion.** Para cada hallazgo, sugiere: crear Tarea via `/nueva-fase`, actualizar el doc afectado, o agregar test faltante. En modo `--blind`, todo Bloqueante debe resolverse antes de cerrar la Tarea o emitir el recibo DoD.

## Reglas / Salida

- Este comando **no modifica** archivos — solo reporta.
- No revisa calidad de codigo ni estilo en la pasada base; el modo `--blind` sí evalúa riesgo y estándares con los jueces A y B.
- La revision adversarial ciega nunca hereda el analisis del autor: si un juez recibe contexto de la conversacion, el resultado deja de ser ciego y debe repetirse.
- Si el repo no es de project-suite (no hay `.project-suite/` ni `docs/plan/`), reporta que no hay plan contra el cual comparar.
