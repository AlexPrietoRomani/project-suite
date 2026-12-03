# Orquestación Jerárquica en 3 Niveles (`Orquestador -> Especialista -> Ejecutor`)

> Protocolo de referencia de `construir` (y de la gobernanza de `project-suite`). La topología activa, la visibilidad del repo y los presets de modelos se persisten en `.project-suite/orchestration.json` (ver §3).

## 1. Los 3 Niveles Jerárquicos

### Nivel 1 — Orquestador

- Es la **sesión principal del usuario**. Mantiene la visión global del proyecto: digiere las Fases y Sub fases del Plan Maestro **antes** de delegarlas, evalúa los entregables que devuelven los niveles inferiores y **no escribe código de aplicación directamente**.
- Puede lanzar directamente subagentes de **Nivel 3 (Ejecutores)** para reportes rápidos, ejecución de comandos, validaciones de DoD o **Auditorías en Frío** (ver `skills/especificar/references/auditoria-en-frio.md`), sin ensuciar su propio contexto. Excepcionalmente lanza un Nivel 2 si la tarea requiere razonamiento pesado.

#### Modo `delegacion-total` (Orquestador sin edición directa)

Con `.project-suite/mode = delegacion-total` (activado con `/modo delegacion-total`) el Orquestador **no edita código de aplicación, tests ni documentación**: delega el **100%** de esas mutaciones a un Especialista (Nivel 2) o Ejecutor (Nivel 3). Su trabajo se limita a investigar, decidir arquitectura, digerir Fases/Sub fases, aplicar la **Verificación Activa** (§4), despachar la **Auditoría en Frío** y ejecutar los commits (`semantic-commit`) y PRs (`pull-request`). El gate sigue intacto: ninguna Tarea se marca `[X]` sin `verificar-dod` en verde, y `auditar-coherencia` corre antes del commit si el cambio toca `architecture.md` o `diseno_db.md`. Los otros niveles (`estricto`, `relajado`, `off`) no cambian.

### Nivel 2 — Especialista (`front`, `back`, `db`, `qa`, `docs`, `plugin`)

- Recibe del Orquestador una **Fase o Sub fase ya digerida**: contexto acotado, contratos y criterios de aceptación (AC) — no el plan completo ni el historial de la conversación.
- **Nombres cortos e identificables (sin descripción de tarea):** usa solo dominio/módulo, nunca incluyas la tarea en el nombre (`conteo-back` ✅ vs `conteo-back: parquet local...` ❌; renombrar de inmediato si incumple).
- **Reutilización obligatoria:** siempre se reutiliza el mismo chat/sesión del especialista para todas las tareas de su dominio (continuando contexto o tras limpieza); nunca se abren múltiples sesiones redundantes de la misma especialidad.
- **Regla de paralelismo (`-2`):** solo cuando se pueden paralelizar dos procesos **simultáneos de la misma especialidad sin tocar los mismos archivos** se lanza un segundo especialista con sufijo `-2` (ej. `front-2`, `back-2`, `conteo-back-2`).
- **Limpieza post-fase (`/clear`):** al concluir y verificar completamente una Fase, envía `/clear` a los especialistas persistentes — asegurando **antes** que todas las decisiones, estado del tablero, logs y pendientes quedaron guardados en el repo.

### Nivel 3 — Ejecutor

- Subagentes rápidos y ligeros:
  - lanzados por el **Especialista** para desglosar la Sub fase en Tareas pequeñas y Acciones atómicas sin llenar su ventana de contexto, o
  - lanzados por el **Orquestador** para reportes, validaciones puntuales o **Auditorías en Frío**.
- Nacen con **contexto mínimo para una sola tarea** y terminan al devolver el resultado (efímeros), liberando la ventana del nivel superior.

## 2. Mapa de Modelos por Defecto según el Agente de Código

| Agente de Código | Nivel 1: Orquestador | Nivel 2: Especialista (`front`, `back`...) | Nivel 3: Ejecutor (Tareas / Reportes / Auditoría en Frío) |
| :--- | :--- | :--- | :--- |
| **Claude Code** | `fable` / `opus` | `sonnet` (Sonnet 5.5) | `haiku` (Haiku 5.5) *(fallback a `sonnet` solo si requiere razonamiento pesado)* |
| **Codex** | `sol` | `terra` | `luna` |
| **Antigravity** | `neon` (`gemini-4-neon-medium`) | `hydrogen` (`gemini-4-hydrogen-medium`, reutilizado por `conversationId`) | `flash` (efímero de 1 tarea) |
| **OpenCode** | Según proveedor activo (`opus` / `sol` / `neon` / `model`) | Modelo especialista (`sonnet` / `terra` / `hydrogen` / `model`) | Modelo ejecutor (`haiku` / `luna` / `flash` / `small_model`) |

En **Antigravity (`agy`)** existen dos vías de despacho: (1) subagente nativo `invoke_subagent` (enum `Model`: `pro | flash | flash_lite`), y (2) despacho CLI exacto `agy -p "<instrucción>" --model "gemini-4-hydrogen-medium" --dangerously-skip-permissions` cuando el usuario habilita ejecución CLI fuera del sandbox. En OpenCode el preset se deriva del proveedor activo, o de los campos `model` (Nivel 1) y `small_model` (Nivel 3) de su configuración. Para alternar entre modo Orquestador y Directo en una sesión, usa la skill [`orquestador`](../../orquestador/SKILL.md).

## 3. Política de Visibilidad y Topologías (`.project-suite/orchestration.json`)

El archivo `.project-suite/orchestration.json` persiste: `visibility` (`private` | `public`), `topology` y los presets de modelos por agente (§2). Se configura al inicio con `/init` (`scripts/scaffold_project.py --visibility <private|public> --agent <claude|codex|antigravity|opencode> --orchestration <single-agent|orca|bridge>`) o **en vivo** durante la sesión del Orquestador con `/modo orquestacion <single-agent|orca|bridge|private|public>`.

### Repositorio Privado (`visibility: "private"` -> `single-agent` por defecto)

- Todo el flujo de 3 niveles corre **100% dentro del mismo agente de código** activo, usando sus subagentes nativos y reutilizando el `conversationId`/sesión del Especialista.
- **No se invocan agentes externos** (OpenCode, Codex, otro arnés) si el usuario está en otro agente: protege la privacidad y compliance del código.

### Repositorio Público (`visibility: "public"` -> `multi-agent-orca` si se detecta Orca)

- Permite combinar varios agentes de código simultáneamente.
- Si se detecta Orca (`ORCA_PANE_KEY` / `ORCA_SERVER_PORT` / `orca worktree current`), el Orquestador lanza y reutiliza terminales especialistas vía `orca orchestration worker-start --keep-open` y `orca orchestration send`, con `opencode2`, `claude`, `codex` o `antigravity`.

### Modo puente sin Orca (`multi-agent-bridge`)

- El contexto pasa entre agentes mediante **paquetes de handoff** escritos en `.project-suite/handoffs/<especialista>.md`, y la ejecución se hace por CLI o worktrees (`python scripts/tablero.py --worktree FNN[/SFx.y]`).

## 4. Protocolo de Verificación Activa del Orquestador (Cero Confianza Ciega)

Antes de aprobar una Tarea o Sub fase, cerrar una Fase o marcar `[X]` en el tablero, el **Orquestador (Nivel 1)** aplica obligatoriamente estas 4 reglas de **Verificación Activa (Cero Confianza Ciega)**:

1. **Nunca aceptar reportes verbales como prueba suficiente:** los resúmenes de Especialistas (Nivel 2) o Ejecutores (Nivel 3) deben entregarse siguiendo [`plantilla-entrega.md`](plantilla-entrega.md) («Listo para revisión», con sección obligatoria *Qué NO se verificó*), pero son solo índices de trabajo, nunca evidencia de cumplimiento.
2. **Inspeccionar independientemente el diff y los archivos reales:** revisar `git diff --stat` y leer directamente los archivos reales modificados para confirmar que los cambios existen, están completos y no dejan huecos ni stubs.
3. **Ejecutar o re-validar los gates de forma independiente:** correr (o delegar a un Ejecutor Nivel 3 **distinto** al autor) los tests, `python scripts/verificar_dod.py` y `python scripts/tablero.py --verificar`, contrastando cada Criterio de Aceptación (AC) contra el código real.
4. **Despachar Auditoría en Frío antes de cerrar:** invocar un Ejecutor Nivel 3 **sin contexto previo** sobre el `git diff` real antes de cerrar Sub fases o Fases no triviales (ver `skills/especificar/references/auditoria-en-frio.md`). Quien diseña o escribe el código nunca se auto-aprueba.
