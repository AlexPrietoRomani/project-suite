# Documento de Definición Técnica — project-suite

> Fuente de verdad funcional del plugin **project-suite**: qué hace, para quién, cómo fluye la disciplina spec-driven.

## 0. Resumen ejecutivo

- **Propósito:** scaffolding y gobierno de proyectos spec-driven — planificar en documentos antes de codear, construir por Fases con gates de calidad forzados y mantener visores HTML interactivos sincronizados con la especificación Markdown.
- **Usuarios objetivo:** desarrolladores usando Claude Code, opencode o Antigravity que quieran disciplina de planificación en sus propios proyectos.
- **Casos de uso principales:**
  1. Un usuario corre `/init` en un repo nuevo → obtiene `docs/` completo (`description_proyecto.md`, `architecture.md` + `architecture.html`, `diseno_db.md` + `diseno_db.html`, plan, tareas) + reglas de operación (`CLAUDE.md`/`AGENTS.md`) + `.gitignore`.
  2. Un usuario pide un cambio nuevo → `/nueva-fase` evalúa si amerita una Fase nueva y la redacta antes de que se escriba código.
  3. Un usuario corre `construir` → el plan se ejecuta Fase por Fase, un subagente por Tarea, cerrando cada una con `testear` + `verificar-dod`.
  4. Un usuario corre `/review` → se revisa el diff actual contra el plan para detectar código sin planificar.
  5. Un usuario corre `/audit` → se audita TODO el repo contra `architecture.md` (+ `architecture.html`) y `diseno_db.md` (+ `diseno_db.html`) para detectar drift.

## 1. Arquitectura de componentes

```mermaid
flowchart LR
    subgraph CMD["🎛️ Comandos"]
        INIT["init"]
        NF["nueva-fase"]
        MODO["modo"]
        REVIEW["review"]
        AUDIT["audit"]
        HELP["help"]
    end

    subgraph SKILLS["⚙️ Skills"]
        DOC["especificar / planificar / bitacora / ejecucion"]
        LOOP["testear / verificar-dod / auditar-coherencia / construir"]
        STD["python/r/rust/astro/sql/ts/webapp-standards + visualizar-datos"]
    end

    subgraph RENDER["🖼️ Compiladores HTML y Memoria (stdlib)"]
        RDB["scripts/render_db_html.py\n(base drawDB)"]
        RARCH["scripts/render_arch_html.py\n(base Archify Blueprint)"]
        LIDX["scripts/log_index.py\n(Cues & Memoria Harness²)"]
    end

    subgraph HOOKS["🪝 Hooks (modo ambiental)"]
        SS["SessionStart -> activate.js"]
        UPS["UserPromptSubmit -> mode-tracker.js"]
    end

    subgraph STATE["🗄️ Estado"]
        MODE[(".project-suite/mode")]
        DOCS[("docs/ (.md + .html compañeros)")]
    end

    INIT --> DOC --> DOCS
    DOC --> RDB --> DOCS
    DOC --> RARCH --> DOCS
    NF --> DOC
    LOOP --> DOCS
    MODO -->|"lee/escribe"| MODE
    SS -->|"lee, self-heal"| MODE
    UPS -->|"escribe"| MODE
```

### Glosario de componentes

| Componente | Responsabilidad | ¿Escribe o solo lee? |
|---|---|---|
| Comandos (`init`, `nueva-fase`, `modo`, `review`, `audit`, `help`) | Orquestan flujos completos invocando skills | Ambas |
| Skills de documentos (`especificar`, `planificar`, `bitacora`, `ejecucion`) | Generan/actualizan `docs/` del proyecto destino (`bitacora` escribe en la memoria global, no en `docs/`) | Escribe |
| Compiladores HTML (`scripts/render_db_html.py`, `scripts/render_arch_html.py`) | Compilan `diseno_db.md` → `diseno_db.html` (estilo drawDB) y `architecture.md` → `architecture.html` (estilo Archify multi-vista) y verifican sincronía (`--check`) | Ambas |
| Indexador de memoria (`scripts/log_index.py`) | Extrae e indexa Cues transferibles en un `docs/logs/log.md` heredado (historial de solo lectura; lo nuevo va a la memoria global), regenera la tabla de memoria y permite búsquedas rápidas con `--query` (base Harness²) | Ambas |
| Validador estructural (`scripts/validate_plugin.py`) | Audita manifiestos, hooks, presupuesto context `always-on` (`SurfaceSpec`), compilación de scripts y emite el censo cuantitativo con `--census` | Solo lee (audita) |
| Skills de loop (`testear`, `verificar-dod`, `auditar-coherencia`, `construir`) | Cierran el ciclo de calidad de cada Tarea | Ambas |
| Skills de estándar (`*-standards`, `visualizar-datos`) | Guían la implementación por tipo de archivo/necesidad | Solo lee (guía, no ejecuta) |
| Hooks (`hooks/project-suite-*.js`) | Recordatorio ambiental de modo, persistido per-repo | Ambas |

## 2. Flujos de datos

### 2.1 Entradas y salidas

| Dirección | Fuente / Destino | Tipo de dato | Frecuencia |
|---|---|---|---|
| Entrada | Usuario (comando/skill) | Texto/argumentos | Por demanda |
| Salida | `docs/` del proyecto destino | Markdown (`.md`) + Visores interactivos (`.html`) | Por demanda |
| Salida | `.project-suite/mode` | Texto plano (un valor) | Por sesión / cambio de modo |

### 2.2 Diagrama de flujo principal (recordatorio de modo)

```mermaid
flowchart LR
    IN(["SessionStart\n(startup/resume/clear/compact)"]):::fuente
    CHECK["¿isProjectSuiteRepo?"]:::proc
    HEAL["ensureModeFile\n(self-heal si falta/es invalido)"]:::proc
    EMIT(["Emite ESTRICTO_TEXT o RELAJADO_TEXT\n(vacio si off)"]):::out

    IN --> CHECK
    CHECK -->|"si"| HEAL --> EMIT
    CHECK -->|"no"| EMIT

    classDef fuente fill:#EAB308,stroke:#A16207,color:#1F2937;
    classDef proc   fill:#3B82F6,stroke:#1D4ED8,color:#FFFFFF;
    classDef out    fill:#8B5CF6,stroke:#6D28D9,color:#FFFFFF;
```

## 3. Modelo de datos

No aplica — project-suite no tiene una base de datos propia. El único estado persistente que el plugin mismo mantiene es `.project-suite/mode` en cada repo destino: un archivo de texto plano con un único valor (`estricto` | `relajado` | `delegacion-total` | `off`). No amerita un diagrama ER; la fuente de verdad de valores y default (`estricto`, self-healing) es `hooks/project-suite-config.js`.

## 4. Contratos de interfaz

### 4B. Variables de configuración

```bash
# Ninguna requerida por el plugin en si. Los proyectos DESTINO que corren
# /project-suite:init definen las suyas propias segun su stack.
PROJECT_SUITE_MODE=[estricto|relajado|delegacion-total|off]   # override de sesion opcional, no persistido
```

## 5. Lógica de negocio y fórmulas

No aplica — no hay cálculos matemáticos ni índices. La "lógica de negocio" del plugin es el propio flujo spec-driven (Fases → Sub fases → Tareas → gates de calidad), documentado en §1-2.

## 6. Interfaz de usuario

No hay servidor de UI propio; los comandos y skills interactúan vía el chat de Claude Code / opencode / Antigravity, y los documentos técnicos cuentan con visores HTML estáticos e interactivos (`docs/db/diseno_db.html` y `docs/architecture/architecture.html`) abribles directamente en cualquier navegador sin conexión.

## 7. Configuración y despliegue

### 7.1 Entornos

| Entorno | Cómo arrancar | Datos que usa |
|---|---|---|
| Local / desarrollo del plugin | Clonar el repo, `/plugin marketplace add <ruta>` en Claude Code | Ninguno propio |
| opencode | Abrir opencode dentro del repo (lee `.opencode/` + `opencode.json`) | Ninguno propio |

### 7.3 Restricciones del entorno

- **Caché de Claude Code versionada por carpeta:** `~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/` — un simple restart de la app NO recarga cambios de fuente; hace falta `/plugin marketplace update <marketplace>` (funciona si `plugin.json`'s `version` cambió) o, si eso no crea la carpeta nueva, desinstalar/reinstalar completo. Ver `docs/ejecucion.md` para el detalle.
- **Windows:** el MCP `codegraphcontext` (opt-in por proyecto desde `init`) usa KuzuDB (no FalkorDB, que es solo-Unix).
