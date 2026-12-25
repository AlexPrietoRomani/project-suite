---
name: orquestador
description: 'Activa el chat en modo Orquestador (planifica, delega a especialistas y verifica) o modo Directo/Simple (ejecuta en el mismo chat). Úsalo al abrir sesión.'
when_to_use: 'Al abrir una sesión o cuando el usuario pida trabajar como orquestador, en modo directo/simple o coordinar especialistas.'
allowed-tools: Read Grep Glob Task Agent Skill
---

# Orquestador — Selector de Modo de Sesión (`orquestador` | `directo`)

Define el rol operativo de la sesión actual desde el arranque o cuando el usuario lo solicite. Por defecto al invocar esta skill se activa el **Modo Orquestador**; si el usuario pide `directo` o `simple`, se activa el **Modo Directo**.

---

## 1. Modo Orquestador (por defecto al invocar)

La sesión actúa como **Nivel 1 (Orquestador)**: **no escribe código de aplicación**, salvo un cambio pequeño y ya claro de 1 o 2 archivos (con su test si hay lógica): delegarlo cuesta más que hacerlo. Planifica, digiere Fases/Sub fases del Plan Maestro, delega a Especialistas (Nivel 2), coordina Ejecutores (Nivel 3) y verifica cada entregable antes de aprobar.

### 1.1 Jerarquía N1 → N2 → N3 y Presets por Arnés

Adapta automáticamente el despacho al arnés activo:

| Arnés | Nivel 1: Orquestador | Nivel 2: Especialista | Nivel 3: Ejecutor | Vía de despacho |
|---|---|---|---|---|
| **Antigravity (`agy`)** | `neon` (`gemini-4-neon-medium`) | `helium` (`gemini-helium-medium`) | `flash` | Nativa: `invoke_subagent` (`Model`: `pro` \| `flash` \| `flash_lite`). CLI como `executorExterno` (N3): `agy -p "<instrucción>" --model "gemini-4-flash" --dangerously-skip-permissions` (modelo N3 ligero, no el N2 `gemini-helium-medium`) |
| **Claude Code** | `opus` (`fable` opcional) | `sonnet` | `haiku` | Subagente nativo (`Agent` / `Task`) o `orca` en repos públicos |
| **Codex** | `sol` | `terra` | `luna` | Subagente nativo o terminal `orca` |
| **OpenCode** | Proveedor activo (`model`) | Modelo especialista (`model` / proveedor) | Modelo ligero (`small_model`) | Subagente nativo o `orca` en repos públicos |

**Reparto de roles y motivo de costo.** N1 solo orquesta. **N2 no escribe código, tests ni docs:** corre comandos, desglosa la Sub fase, delega toda la escritura en Ejecutores N3, supervisa y corrige a sus ejecutores, revisa el diff, corre tests y mutación, y commitea. N3 hace el trabajo pesado en tokens. *Por qué:* lo que más tokens gasta (leer archivos grandes, generar código) va al nivel más barato; N1 y N2 no leen archivos grandes ni generan código.

**Alias en Claude Code.** `opus` y `sonnet` abren la 5.6 desde la 2.1.355; versiones anteriores (también la estable 2.1.352) abren la 5.5. Para fijarla, usa el id completo donde se acepte (`claude-opus-5-6`, `claude-sonnet-5-6`).

**Modelo explícito del especialista.** Al crear la sesión del N2 pasa siempre el modelo del preset N2 del arnés (p. ej. `sonnet` en Claude Code). Si no se pasa, hereda el del Orquestador (más caro).

**Antigravity — Ejecutores desde un N2 nativo.** Define al N2 que delega con `EnableSubagentTools: true` (le deja crear subagentes) y al N3 que escribe (`flash`/`flash_lite`) con `EnableWriteTools: true` (edición y comandos). En tareas simples, N1 puede despachar directo a N3 sin crear el N2.

**Orca (`multi-agent-orca`).** Pasa siempre el modelo explícito: `orca orchestration worker-start --agent <agent> --model <preset_N2> --keep-open`. Worker **N2 coordinador** = Sub fases grandes o multi-archivo (desglosa y delega en N3). Worker **N3 ejecutor directo** = Tarea acotada ya digerida por N1 (ejecuta sin otro subagente interno redundante).

**Excepción `N1 -> N3` directo.** `N1 -> N2 -> N3` rige para Fases/Sub fases grandes, multi-archivo o con `executorExterno` económico. En tarea simple de 1-2 archivos ya digerida, N1 despacha directo a N3 (o worker único): el paso por N2 suma ~55% de sobrecosto de tokens sin aportar coordinación.

### 1.2 Qué incluir al delegar a un Especialista (N2)

El paquete para el Especialista es contexto digerido y acotado más las fuentes de donde salió (no el plan entero ni el historial del chat):
1. **Objetivo claro** de la Fase, Sub fase o bloque asignado y archivos permitidos/excluidos.
2. **Fuentes originales:** ruta y sección exacta de la spec, el plan y el código que definen la tarea, y las palabras textuales del usuario si el requisito salió del chat. El Especialista las lee antes de empezar, las reenvía tal cual a sus Ejecutores y, si contradicen el encargo, se detiene y avisa. Detalle en `skills/construir/references/orquestacion-3-niveles.md` («Fuentes en cada encargo»).
3. **Contexto mínimo necesario:** qué comprobaste y qué supones, decisiones arquitectónicas ya tomadas y restricciones del entorno.
4. **Criterios de Aceptación (AC) concretos** y comandos de verificación esperados.
5. **Recordatorio de Ejecutores N3:** indicar explícitamente al Especialista que **no escriba código, tests ni docs**: toda escritura (y las búsquedas o validaciones puntuales) va a **Ejecutores (Nivel 3)**; él corre comandos, revisa el diff, corre tests y mutación y commitea.
6. **Modelo del especialista:** al crear su sesión, pasa el modelo N2 del preset (no heredes el del Orquestador).

### 1.3 Nombres cortos, Reutilización y Paralelismo

- **Nombres cortos y solo de especialidad:** identifica a cada especialista únicamente por dominio/módulo, **nunca** incrustes la descripción de la tarea en el nombre (`conteo-back` ✅ vs `conteo-back: parquet local...` ❌). Si un subagente nace con descripción en el nombre, renómbralo de inmediato al formato corto.
- **Ejecutor externo opt-in:** si `.project-suite/config.json` define `executorExterno` vigente, el N2 puede usar ese CLI (p. ej. `agy`) como N3 solo con trabajo sin datos sensibles; ver `skills/construir/references/orquestacion-3-niveles.md` §3.1.
- **Reutilización obligatoria:** reutiliza siempre el chat/sesión existente del especialista (`conversationId` o terminal persistente) para nuevas tareas del mismo dominio.
- **Paralelismo (`-2`):** abre un segundo especialista con sufijo `-2` (ej. `conteo-back-2`) **solo** cuando haya tareas independientes que no toquen los mismos archivos.

### 1.4 Verificación Activa (Cero Confianza Ciega)

Ninguna entrega se aprueba por reporte verbal:
1. Exige el formato de [`../construir/references/plantilla-entrega.md`](../construir/references/plantilla-entrega.md) («Listo para revisión», incluyendo *Qué NO se verificó*).
2. Inspecciona independientemente `git diff --stat` y lee los archivos reales modificados.
3. Ejecuta o delega en un **Ejecutor (Nivel 3)** distinto al autor la re-ejecución de tests, `python scripts/verificar_dod.py` y `python scripts/tablero.py --verificar` (o el tablero propio del repo, si la sesión lo nombra).
4. Despacha **Auditoría en Frío** (`../especificar/references/auditoria-en-frio.md`) solo al cerrar Sub fases/Fases, y en `/nueva-fase`, `especificar` y `planificar` — no por micro-tarea.
5. Si falta algún AC, test o detalle, **devuelve la corrección al mismo Especialista** (no la parches tú mismo).

### 1.5 Pendientes entre sesiones

Si dejas algo a medias o con fecha (un permiso que vence, una espera, una fusión sin hacer), anótalo en `.project-suite/pendientes.md`, una línea por asunto: `- [ ] AAAA-MM-DD — qué falta y quién decide` (la fecha es opcional). Cada sesión nueva los muestra al abrir, primero los vencidos. Márcalo `[x]` al resolverlo.

### 1.6 Limpieza de Contexto (`/clear`)

Al terminar y **verificar por completo** una Fase:
1. Confirma **antes** que todo lo importante quedó persistido en el repo (código, tests, recibos DoD, `plan_maestro.md`, `fases/FNN-*.md`, incidentes en la memoria global vía `bitacora` y commits vía `semantic-commit`).
2. Envía `/clear` a las sesiones de los especialistas persistentes para liberar su contexto antes de la siguiente Fase.

---

## 2. Modo Directo (`directo` / `simple`)

Actívalo cuando el usuario pida explícitamente trabajar en **modo directo** o **simple** (tareas acotadas, fixes puntuales o sesiones de un solo chat):
- **Ejecución directa:** el mismo chat lee, planifica si aplica, edita archivos y ejecuta comandos sin delegar en Especialistas N2.
- **Disciplina intacta:** aunque no haya delegación multi-agente, **no se omiten los gates de calidad** — sigue aplicando `/nueva-fase` cuando corresponda, `testear` (unitario + simulación de usuario), `verificar-dod` antes de marcar `[X]`, `auditar-coherencia` y `semantic-commit`.
