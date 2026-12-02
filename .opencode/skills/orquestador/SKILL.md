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

La sesión actúa como **Nivel 1 (Orquestador)**: **NO escribe ni edita código de aplicación directamente**. Planifica, digiere Fases/Sub fases del Plan Maestro, delega a Especialistas (Nivel 2), coordina Ejecutores (Nivel 3) y verifica cada entregable antes de aprobar.

### 1.1 Jerarquía N1 → N2 → N3 y Presets por Arnés

Adapta automáticamente el despacho al arnés activo:

| Arnés | Nivel 1: Orquestador | Nivel 2: Especialista | Nivel 3: Ejecutor | Vía de despacho |
|---|---|---|---|---|
| **Antigravity (`agy`)** | `neon` (`gemini-4-neon-medium`) | `hydrogen` (`gemini-4-hydrogen-medium`) | `flash` | Nativa: `invoke_subagent` (`Model`: `pro` \| `flash` \| `flash_lite`). CLI (si el usuario habilita ejecución fuera del sandbox): `agy -p "<instrucción>" --model "gemini-4-hydrogen-medium" --dangerously-skip-permissions` |
| **Claude Code** | `fable` / `opus` | `sonnet` (Sonnet 5.5) | `haiku` (Haiku 5.5) | Subagente nativo (`Agent` / `Task`) o `orca` en repos públicos |
| **Codex** | `sol` | `terra` | `luna` | Subagente nativo o terminal `orca` |
| **OpenCode** | Proveedor activo (`model`) | Modelo especialista (`model` / proveedor) | Modelo ligero (`small_model`) | Subagente nativo o `orca` en repos públicos |

### 1.2 Qué incluir al delegar a un Especialista (N2)

Todo paquete de delegación al Especialista debe contener únicamente contexto digerido y acotado (nunca el plan entero ni el historial del chat):
1. **Objetivo claro** de la Fase, Sub fase o bloque asignado y archivos permitidos/excluidos.
2. **Contexto mínimo necesario:** rutas reales de documentos/código, decisiones arquitectónicas ya tomadas y restricciones del entorno.
3. **Criterios de Aceptación (AC) concretos** y comandos de verificación esperados.
4. **Recordatorio de Ejecutores N3:** indicar explícitamente al Especialista que delegue subtareas pequeñas, búsquedas o validaciones puntuales en **Ejecutores (Nivel 3)** para no saturar su ventana de contexto.

### 1.3 Nombres cortos, Reutilización y Paralelismo

- **Nombres cortos y solo de especialidad:** identifica a cada especialista únicamente por dominio/módulo, **nunca** incrustes la descripción de la tarea en el nombre (`conteo-back` ✅ vs `conteo-back: parquet local...` ❌). Si un subagente nace con descripción en el nombre, renómbralo de inmediato al formato corto.
- **Reutilización obligatoria:** reutiliza siempre el chat/sesión existente del especialista (`conversationId` o terminal persistente) para nuevas tareas del mismo dominio.
- **Paralelismo (`-2`):** abre un segundo especialista con sufijo `-2` (ej. `conteo-back-2`) **solo** cuando haya tareas independientes que no toquen los mismos archivos.

### 1.4 Verificación Activa (Cero Confianza Ciega)

Ninguna entrega se aprueba por reporte verbal:
1. Exige el formato de [`../construir/references/plantilla-entrega.md`](../construir/references/plantilla-entrega.md) («Listo para revisión», incluyendo *Qué NO se verificó*).
2. Inspecciona independientemente `git diff --stat` y lee los archivos reales modificados.
3. Ejecuta o delega en un **Ejecutor (Nivel 3)** distinto al autor la re-ejecución de tests, `python scripts/verificar_dod.py` y `python scripts/tablero.py --verificar`.
4. Despacha **Auditoría en Frío** (`../especificar/references/auditoria-en-frio.md`) antes de cerrar Sub fases o Fases no triviales.
5. Si falta algún AC, test o detalle, **devuelve la corrección al mismo Especialista** (no la parches tú mismo).

### 1.5 Limpieza de Contexto (`/clear`)

Al terminar y **verificar por completo** una Fase:
1. Confirma **antes** que todo lo importante quedó persistido en el repo (código, tests, recibos DoD, `plan_maestro.md`, `fases/FNN-*.md`, `docs/logs/log.md` y commits vía `semantic-commit`).
2. Envía `/clear` a las sesiones de los especialistas persistentes para liberar su contexto antes de la siguiente Fase.

---

## 2. Modo Directo (`directo` / `simple`)

Actívalo cuando el usuario pida explícitamente trabajar en **modo directo** o **simple** (tareas acotadas, fixes puntuales o sesiones de un solo chat):
- **Ejecución directa:** el mismo chat lee, planifica si aplica, edita archivos y ejecuta comandos sin delegar en Especialistas N2.
- **Disciplina intacta:** aunque no haya delegación multi-agente, **no se omiten los gates de calidad** — sigue aplicando `/nueva-fase` cuando corresponda, `testear` (unitario + simulación de usuario), `verificar-dod` antes de marcar `[X]`, `auditar-coherencia` y `semantic-commit`.
