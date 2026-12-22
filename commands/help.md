---
description: "Muestra ayuda rapida de todos los comandos y skills de project-suite."
argument-hint: ""
allowed-tools: Read
---

# /help — Referencia rapida de project-suite

Muestra la lista de comandos y skills disponibles, con una linea de que hace cada uno.

## Comandos (8)

| Comando | Que hace |
|---|---|
| `/init [idea]` | Arranca un proyecto: entrevista de diseno, genera docs/, escribe CLAUDE.md/AGENTS.md, arma .gitignore. |
| `/nueva-fase [cambio]` | Gate spec-driven: evalua si un cambio amerita una nueva Fase y la redacta ANTES de codear. |
| `/fase [FNN\|SFx.y]` | Abre una worktree y rama dedicada para una Fase/Subfase y sincroniza el tablero con `--sync`. |
| `/track [<slug>\|nuevo]` | Lista, activa o crea planes paralelos (tracks) dentro del mismo repositorio. |
| `/modo [estricto/relajado/delegacion-total/off/orquestacion]` | Cambia la intensidad del recordatorio ambiental o la topología de orquestación. |
| `/review [commit] [--blind]` | Revisa el diff actual contra el plan: detecta codigo sin planificar o que contradice la spec. `--blind` añade 2 jueces con contexto limpio (riesgo y estándares). |
| `/audit` | Audita TODO el repo contra architecture.md y diseno_db.md: detecta drift global. |
| `/help` | Esta ayuda. |

## Skills (por dominio)

**Documentacion:** `especificar`, `planificar`, `ejecucion`, `bitacora`

**Loop de calidad:** `construir`, `testear`, `verificar-dod`, `auditar-coherencia`

**Estándares:** `python-standards`, `ts-standards`, `rust-standards`, `astro-standards`, `sql-standards`, `r-standards`, `webapp-standards`, `backend-standards`, `frontend-standards`, `frontend-design`

**Empaquetadas:** `generar-diagramas`, `semantic-commit`, `pull-request`, `triage-repo`, `caveman`, `visualizar-datos`, `orquestador`

## Flujo tipico

```
/init [idea]  →  /nueva-fase [cambio]  →  construir  →  /review  →  semantic-commit  →  pull-request
```

## Modos

- **estricto** (default): antes de codear cualquier cambio, corre `/nueva-fase`. Sin verde en `verificar-dod`, no hay `[X]`.
- **relajado**: para cambios grandes considera `/nueva-fase`. `verificar-dod` es opcional pero recomendado.
- **delegacion-total**: el Orquestador no edita código, tests ni docs, salvo un cambio pequeño de 1 o 2 archivos; delega el resto a subagentes y conserva investigación, arquitectura, Verificación Activa, Auditoría en Frío y commits.
- **off**: sin recordatorios. Los comandos siguen disponibles.

Cambia con `/modo [nivel]`.
