# Orquestación Jerárquica en 3 Niveles (`Orquestador -> Especialista -> Ejecutor`)

> Protocolo de referencia de `construir` (y de la gobernanza de `project-suite`). La topología activa, la visibilidad del repo y los presets de modelos se persisten en `.project-suite/orchestration.json` (ver §3).

## 1. Los 3 Niveles Jerárquicos

### Nivel 1 — Orquestador

- Es la **sesión principal del usuario**. Mantiene la visión global del proyecto: digiere las Fases y Sub fases del Plan Maestro **antes** de delegarlas, evalúa los entregables que devuelven los niveles inferiores y **no escribe código de aplicación**, salvo un cambio pequeño y ya claro de 1 o 2 archivos (con su test si hay lógica).
- Puede lanzar directamente subagentes de **Nivel 3 (Ejecutores)** para reportes rápidos, ejecución de comandos, validaciones de DoD o **Auditorías en Frío** (ver `skills/especificar/references/auditoria-en-frio.md`), sin ensuciar su propio contexto. Excepcionalmente lanza un Nivel 2 si la tarea requiere razonamiento pesado.
- **Directo `N1 -> N3` en tarea simple:** si la Tarea ya está digerida y toca 1-2 archivos, N1 despacha directo a un Ejecutor N3 (o worker único) sin crear N2 — pasar por N2 suma ~55% de sobrecosto sin coordinar nada. `N1 -> N2 -> N3` rige para Fases/Sub fases grandes, multi-archivo o con `executorExterno` económico.

#### Modo `delegacion-total` (el Orquestador casi no edita)

Con `.project-suite/mode = delegacion-total` (activado con `/modo delegacion-total`) el Orquestador **no edita código de aplicación, tests ni documentación**, salvo un cambio pequeño y ya claro de 1 o 2 archivos (con su test si hay lógica). Delega el resto, el **100%** de esas mutaciones, a un Especialista (Nivel 2) o Ejecutor (Nivel 3). Su trabajo se limita a investigar, decidir arquitectura, digerir Fases/Sub fases, aplicar la **Verificación Activa** (§4), despachar la **Auditoría en Frío** y ejecutar los commits (`semantic-commit`) y PRs (`pull-request`). El gate sigue intacto: ninguna Tarea se marca `[X]` sin `verificar-dod` en verde, y `auditar-coherencia` corre antes del commit si el cambio toca `architecture.md` o `diseno_db.md`. Los otros niveles (`estricto`, `relajado`, `off`) no cambian.

### Nivel 2 — Especialista (`front`, `back`, `db`, `qa`, `docs`, `plugin`)

- **No escribe código, tests ni docs.** Corre comandos, desglosa la Sub fase en Tareas y delega toda escritura en Ejecutores N3; supervisa y corrige a sus ejecutores, revisa el diff, corre tests y mutación, y commitea. *Motivo de costo:* el trabajo que más tokens gasta (leer archivos grandes, generar código) va al nivel más barato (N3); N1 y N2 no leen archivos grandes ni generan código.
- **Modelo explícito:** al crear su sesión se pasa el modelo del preset N2 del arnés (p. ej. `sonnet`); si no, hereda el del Orquestador. En Orca: `orca orchestration worker-start --agent <agent> --model <preset_N2> --keep-open` — worker **N2 coordinador** para Sub fases grandes/multi-archivo; si N1 ya digirió una Tarea acotada, lanza en su lugar un worker **N3 ejecutor directo** (sin subagente interno redundante).
- **Antigravity (`agy`) — delegación a N3:** define al Especialista N2 que delega con `EnableSubagentTools: true` (le deja crear subagentes) y al Ejecutor N3 que escribe (`flash`/`flash_lite`) con `EnableWriteTools: true` (edición y comandos). En tareas simples, N1 puede despachar directo a N3 (ver Nivel 1).
- Recibe del Orquestador una **Fase o Sub fase ya digerida**: contexto acotado, contratos, criterios de aceptación (AC) y las fuentes originales (ver «Fuentes en cada encargo») — no el plan completo ni el historial de la conversación.
- **Nombres cortos e identificables (sin descripción de tarea):** usa solo dominio/módulo, nunca incluyas la tarea en el nombre (`conteo-back` ✅ vs `conteo-back: parquet local...` ❌; renombrar de inmediato si incumple).
- **Reutilización obligatoria:** siempre se reutiliza el mismo chat/sesión del especialista para todas las tareas de su dominio (continuando contexto o tras limpieza); nunca se abren múltiples sesiones redundantes de la misma especialidad.
- **Regla de paralelismo (`-2`):** solo cuando se pueden paralelizar dos procesos **simultáneos de la misma especialidad sin tocar los mismos archivos** se lanza un segundo especialista con sufijo `-2` (ej. `front-2`, `back-2`, `conteo-back-2`).
- **Limpieza post-fase (`/clear`):** al concluir y verificar completamente una Fase, envía `/clear` a los especialistas persistentes — asegurando **antes** que todas las decisiones, estado del tablero, logs y pendientes quedaron guardados en el repo.

### Fuentes en cada encargo (N1 -> N2 y N2 -> N3)

El subagente no ve la conversación: solo recibe el encargo y las reglas del repo. Un resumen pierde detalles y puede traer errores, así que **el resumen orienta y la fuente manda**. Todo encargo lleva:

- **Fuentes:** ruta y sección o línea exacta de lo que define la tarea (spec, arquitectura, `fases/FNN-*.md`, código), con la instrucción de leerlas antes de empezar. Basta la sección que toca, no el documento entero. Si trabaja en otra worktree, usa la ruta absoluta: el plan y el tablero suelen estar fuera de git.
- **Palabras del usuario:** si el requisito salió del chat, cítalo textual; no hay otro sitio donde leerlo.
- **Comprobado y supuesto:** separa lo que verificaste de lo que supones.
- **Si la fuente contradice el encargo:** el subagente se detiene en ese punto y lo reporta, sin elegir por su cuenta.

El N2 reenvía al N3 las mismas fuentes tal cual, no un resumen del resumen. Si una tarea no tiene fuente escrita ni cita del usuario, dilo en el encargo. Con un ejecutor externo (§3.1), las fuentes siguen la misma regla: nada de datos sensibles.

### Nivel 3 — Ejecutor

- Subagentes rápidos y ligeros:
  - lanzados por el **Especialista** para desglosar la Sub fase en Tareas pequeñas y Acciones atómicas sin llenar su ventana de contexto, o
  - lanzados por el **Orquestador** para reportes, validaciones puntuales o **Auditorías en Frío**, o **directo (`N1 -> N3`)** en tarea simple de 1-2 archivos ya digerida por N1.
- Nacen con **contexto mínimo para una sola tarea** y terminan al devolver el resultado (efímeros), liberando la ventana del nivel superior.

## 2. Mapa de Modelos por Defecto según el Agente de Código

| Agente de Código | Nivel 1: Orquestador | Nivel 2: Especialista (`front`, `back`...) | Nivel 3: Ejecutor (Tareas / Reportes / Auditoría en Frío) |
| :--- | :--- | :--- | :--- |
| **Claude Code** | `opus` (`fable` opcional) | `sonnet` | `haiku` *(fallback a `sonnet` solo si requiere razonamiento pesado)* |
| **Codex** | `sol` | `terra` | `luna` |
| **Antigravity** | `neon` (`gemini-4-neon-medium`) | `helium` (`gemini-helium-medium`, reutilizado por `conversationId`) | `flash` (efímero de 1 tarea) |
| **OpenCode** | Según proveedor activo (`opus` / `sol` / `neon` / `model`) | Modelo especialista (`sonnet` / `terra` / `helium` / `model`) | Modelo ejecutor (`haiku` / `luna` / `flash` / `small_model`) |

En **Antigravity (`agy`)** existen dos vías de despacho: (1) subagente nativo `invoke_subagent` (enum `Model`: `pro | flash | flash_lite`), y (2) despacho CLI cuando el usuario habilita ejecución fuera del sandbox — como **Especialista N2** con `--model "gemini-helium-medium"`, pero como **`executorExterno` (N3)** con el modelo ligero `agy -p "<instrucción>" --model "gemini-4-flash" --dangerously-skip-permissions` (no el del N2). En OpenCode el preset se deriva del proveedor activo, o de los campos `model` (Nivel 1) y `small_model` (Nivel 3) de su configuración. Para alternar entre modo Orquestador y Directo en una sesión, usa la skill [`orquestador`](../../orquestador/SKILL.md).

## 3. Política de Visibilidad y Topologías (`.project-suite/orchestration.json`)

El archivo `.project-suite/orchestration.json` persiste: `visibility` (`private` | `public`), `topology` y los presets de modelos por agente (§2). Se configura al inicio con `/init` (`scripts/scaffold_project.py --visibility <private|public> --agent <claude|codex|antigravity|opencode> --orchestration <single-agent|orca|bridge>`) o **en vivo** durante la sesión del Orquestador con `/modo orquestacion <single-agent|orca|bridge|private|public>`.

### Repositorio Privado (`visibility: "private"` -> `single-agent` por defecto)

- Todo el flujo de 3 niveles corre **100% dentro del mismo agente de código** activo, usando sus subagentes nativos y reutilizando el `conversationId`/sesión del Especialista.
- **No se invocan agentes externos** (OpenCode, Codex, otro arnés) si el usuario está en otro agente: protege la privacidad y compliance del código. Única excepción: §3.1.

### 3.1 Excepción opt-in: ejecutor N3 externo (p. ej. `agy` desde un arnés Claude)

Solo si el usuario la habilita en `.project-suite/config.json` y está vigente:

```json
{ "executorExterno": { "cli": "agy", "modelo": "gemini-4-flash", "ruta": "C:/ruta/absoluta/agy.exe", "vigenteHasta": "YYYY-MM-DD" } }
```

El externo ocupa el rol N3 para ahorrar cuota del arnés. Condiciones (todas):

- **Solo trabajo sin datos sensibles:** nada de bases reales, `.env`, credenciales ni cifras de negocio.
- El prompt va en un **archivo** escrito con heredoc `<<'EOF'` (sin expansión de shell).
- El binario se llama con **ruta absoluta** (`ruta`).
- Trabaja en la **worktree propia de la tarea** y solo sobre una **lista cerrada de archivos**.
- **Sin git, sin pytest y sin datos:** el externo solo edita; el N2 corre todo lo demás.
- Sin `executorExterno` vigente (o pasada `vigenteHasta`) rige la prohibición de arriba.

### Repositorio Público (`visibility: "public"` -> `multi-agent-orca` si se detecta Orca)

- Permite combinar varios agentes de código simultáneamente.
- Si se detecta Orca (`ORCA_PANE_KEY` / `ORCA_SERVER_PORT` / `orca worktree current`), el Orquestador lanza y reutiliza terminales especialistas vía `orca orchestration worker-start --agent <agent> --model <preset_N2> --keep-open` y `orca orchestration send`, con `opencode2`, `claude`, `codex` o `antigravity`. El `--model <preset_N2>` explícito evita heredar el modelo caro de N1. Worker **N2 coordinador** = Sub fase grande/multi-archivo; worker **N3 ejecutor directo** = Tarea acotada ya digerida por N1, sin N2 intermedio redundante.

### Modo puente sin Orca (`multi-agent-bridge`)

- El contexto pasa entre agentes mediante **paquetes de handoff** escritos en `.project-suite/handoffs/<especialista>.md`, y la ejecución se hace por CLI o worktrees (`python scripts/tablero.py --worktree FNN[/SFx.y]`).

## 4. Protocolo de Verificación Activa del Orquestador (Cero Confianza Ciega)

> **Revisión del N2 a un ejecutor externo (§3.1):** (1) `git status -s` y `git diff --stat` contra la lista cerrada de archivos (todo lo fuera de lista se revierte); (2) buscar tests vacíos o que mockean el sujeto; (3) correr los tests; (4) mutación hacia el rojo (romper el código y ver el test fallar); (5) commit.

Antes de aprobar una Tarea o Sub fase, cerrar una Fase o marcar `[X]` en el tablero, el **Orquestador (Nivel 1)** aplica obligatoriamente estas 4 reglas de **Verificación Activa (Cero Confianza Ciega)**:

1. **Nunca aceptar reportes verbales como prueba suficiente:** los resúmenes de Especialistas (Nivel 2) o Ejecutores (Nivel 3) deben entregarse siguiendo [`plantilla-entrega.md`](plantilla-entrega.md) («Listo para revisión», con sección obligatoria *Qué NO se verificó*), pero son solo índices de trabajo, nunca evidencia de cumplimiento.
2. **Inspeccionar independientemente el diff y los archivos reales:** revisar `git diff --stat` y leer directamente los archivos reales modificados para confirmar que los cambios existen, están completos y no dejan huecos ni stubs.
3. **Ejecutar o re-validar los gates de forma independiente:** correr (o delegar a un Ejecutor Nivel 3 **distinto** al autor) los tests, `python scripts/verificar_dod.py` y `python scripts/tablero.py --verificar`, contrastando cada Criterio de Aceptación (AC) contra el código real.
4. **Despachar Auditoría en Frío antes de cerrar:** invocar un Ejecutor Nivel 3 **sin contexto previo** sobre el `git diff` real solo al cerrar Sub fases/Fases, y en `/nueva-fase`, `especificar` y `planificar` — no por micro-tarea (ver `skills/especificar/references/auditoria-en-frio.md`). Quien diseña o escribe el código no se auto-aprueba.
