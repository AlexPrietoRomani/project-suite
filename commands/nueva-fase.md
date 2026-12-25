---
description: "Gate spec-driven: ante un cambio nuevo, evalua si amerita una nueva Fase y la redacta (Fase+Sub fases+Tareas con tests) en plan_maestro.md y tareas.md ANTES de codear."
argument-hint: "[descripcion del cambio/feature]"
allowed-tools: Skill Read Grep Glob Write Edit Bash(python scripts/nueva_fase.py *) Bash(python scripts/tablero.py *)
---

# /nueva-fase — Gate de cambio spec-driven

Ante cualquier cambio o feature nuevo, este comando es el gate previo: el plan manda, y **ningún cambio se codea sin estar planificado antes**. Evalúa si el cambio descrito en `$ARGUMENTS` encaja en una Fase existente o requiere una **nueva Fase**, y la redacta en `docs/plan/plan_maestro.md` y `docs/task/tareas.md` antes de escribir una sola línea de código.

## Pasos

1. **Leer el plan vigente.** Corre `python scripts/tablero.py --rutas` y lee la portada `tareas.md`: su índice lista todas las Fases y Sub fases. **No leas el plan entero:** ubica los encabezados con Grep (`^#{2,4} `) y lee solo las convenciones y las Fases abiertas que el cambio podría tocar (tablero con IDs `F{n}`/`SF{f}.{n}`/`T{f}.{sf}.{n}`/`A{f}.{sf}.{t}.{n}` y checkboxes). Toma nota de la última Fase y del último ID usado en cada nivel para asignar identificadores correlativos sin colisiones. Si el cambio toca datos o flujos, revisa también `docs/architecture/architecture.md` y `docs/db/diseno_db.md` para no contradecir la arquitectura ni el diseño de la base de datos ya documentados. Si el cambio aprobado obliga a actualizar una spec, escribe el motivo en `.project-suite/permiso-specs` antes de editarla (los hooks la bloquean; vale 2 horas) y bórralo al terminar.

2. **Decidir y justificar: ¿Fase existente o nueva Fase?** Compara el cambio contra el macro-objetivo y el alcance de cada Fase abierta:
   - **Encaja en una Fase existente** si el cambio comparte el macro-objetivo de esa Fase y solo agrega Sub fases/Tareas dentro de su alcance. En ese caso el trabajo se anexa a esa Fase (nuevas Sub fases/Tareas correlativas), no se crea una Fase nueva.
   - **Requiere una nueva Fase** si introduce un macro-objetivo distinto, un nuevo dominio, un cambio de arquitectura o de esquema de DB, o una superficie que ninguna Fase actual cubre.
   Escribe explícitamente la decisión y su justificación (qué Fase, o por qué una nueva) antes de continuar. No sigas si el cambio es tan pequeño que no amerita planificarse formalmente: en ese caso dilo y remite al flujo normal de `construir`.

3. **Redactar el trabajo con `scripts/nueva_fase.py` y `planificar` (modo incremental).** Si el trabajo requiere una **nueva Fase**, ejecuta primero el CLI determinista:
   ```bash
   python scripts/nueva_fase.py --title "<Título>" --objetivo "<Objetivo>" --subfases "<SF1,SF2>"
   ```
   Esto genera determinísticamente el archivo `fases/FNN-slug.md`, actualiza `docs/plan/plan_maestro.md` y regenera el índice de `docs/task/tareas.md` antes de detallar las tareas, garantizando cero drift y compatibilidad con `python scripts/tablero.py --verificar`.

   A continuación, detalla las tareas con la skill `planificar` en modo incremental para redactar o ajustar el bloque, respetando `templates/plantilla_plan.md` y `templates/plantilla_tareas.md`:
   - En `docs/plan/plan_maestro.md`: la **Fase** (o Sub fases) con **macro-objetivo**, **entregable global**, **Criterios de Aceptación (AC)** y **Estrategia de Pruebas** (Tests Unitarios + Tests de Simulación de Usuario) a nivel Fase, Sub fase y Tarea. El plan baja solo hasta el nivel de **Tarea** (las Acciones atómicas viven en su archivo de Fase, `fases/FNN-*.md`).
   - En el tablero del track (`python scripts/tablero.py --rutas`): **la Fase nueva va en su propio archivo** `fases/FNN-slug.md`; si el trabajo se anexa a una Fase existente, se edita el archivo de esa Fase. Cada Tarea nueva con sus IDs correlativos (`F`/`SF`/`T`/`A`), checkboxes respetando el invariante de roll-up (una Tarea se cierra solo si sus Acciones, AC y tests pasan; una Sub fase si todas sus Tareas, una Fase si todas sus Sub fases), y los dos bloques obligatorios por Tarea: **🧠 Explicación** (qué es cada parte y por qué) y **💡 Cómo hacerlo** (código/comando real y adaptable por stack). El **Índice de Fases y Sub fases** de `tareas.md` no se edita a mano: se regenera con `python scripts/tablero.py --indice`.
   - Si la Fase mide algo, añade en su archivo una línea ``- **Mediciones:** `clave` `` con lo que debe quedar en el registro (`skills/verificar-dod/references/mediciones.md`).
   - **Regla dura:** cada nivel (Fase/Sub fase/Tarea) declara sus **Tests Unitarios** y **Tests de Simulación de Usuario**. Ninguna sección en blanco, sin placeholders `TBD`/`TODO`.

4. **Validación rápida con Auditoría en Frío.** Antes de cerrar la planificación, el Orquestador ejecuta una validación rápida de la nueva Fase mediante **Auditoría en Frío** con 1 a 3 **Ejecutores de Nivel 3** (`haiku`, `luna`, `flash_lite`) sin contexto previo de la conversación (`skills/especificar/references/auditoria-en-frio.md`):
   - **Lente `zoom-out`:** evalúa si la nueva Fase introduce sobre-ingeniería o si el objetivo se lograría con la mitad de piezas.
   - **Lente `comprehension`:** verifica que un agente o desarrollador sin contexto previo entienda el alcance, flujo de datos y supuestos sin adivinar.
   - **Lente `design-critic`:** revisa condiciones de carrera, fallos silenciosos, invariantes de datos rotos y casos borde no cubiertos por los tests declarados.
   Aplica la matriz de triage (`fix-now | fix-in-fase | descartar`) y resuelve los `fix-now` en el archivo de la Fase y en `plan_maestro.md`.

5. **Parar antes de codear.** Este comando **no implementa nada**: deja el plan y el tablero actualizados y se detiene. Recuerda al usuario que la construcción va por la skill `construir` (subagente por Tarea, que corre `testear` y `verificar-dod` y solo en verde marca el checkbox), y que cada commit pasa por `semantic-commit`. Sugiere como siguiente paso ejecutar `construir` sobre la nueva Fase.
