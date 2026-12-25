# Plantilla de Entrega N2 → N1 («Listo para revisión»)

> Formato estándar que todo **Especialista (Nivel 2)** debe devolver al **Orquestador (Nivel 1)** al concluir una Tarea o Sub fase. El Orquestador usa este índice para ejecutar su **Verificación Activa (Cero Confianza Ciega)** (ver [`orquestacion-3-niveles.md`](orquestacion-3-niveles.md) §4).

```markdown
## Estado: Listo para revisión — <ID_TAREA / ID_SUBFASE>

- **Rama / Worktree:** `<rama>` (o `principal`)
- **Fuentes leídas:** `<ruta §sección o :línea>`, `<ruta>` (o `ninguna: el encargo no citaba`)
- **Diferencias con el encargo:** `<qué dice la fuente y qué decía el encargo>` (o `ninguna`)
- **Resumen de cambios (`git diff --stat`):**
  - `<archivo_1>` — <qué cambió y por qué>
  - `<archivo_2>` — <qué cambió y por qué>

### Verificación por Criterio de Aceptación (AC)

| AC | Comando exacto de verificación | Resultado / Evidencia |
|---|---|---|
| AC-1: <descripción breve> | `<comando exacto ejecutado>` | `PASS` — <salida clave / conteo> |
| AC-2: <descripción breve> | `<comando exacto ejecutado>` | `PASS` — <salida clave / conteo> |

### Tests, Invariantes Críticos, Atribución de Rojos y Mutaciones (si aplica)

- **Suite unitaria / simulación de usuario:** `<comando>` → `<N> passed, 0 failed`
- **Invariantes críticos verificables (PDD-Kit, si aplica auth/permisos/dinero/integridad):** `<propiedades / invariantes verificados por separado del E2E>`
- **Atribución de rojos preexistentes (si hubo fallos fuera del alcance):** `python scripts/verificar_dod.py --atribuir-rojos --base <ref> --test-cmd "<comando>"` → `<resumen>`
- **Mutación segura (si aplica):** `python scripts/mutar.py` / `python scripts/suite.py mutate` → `<score / sobrevivientes>`
- **DoD CLI (`verificar_dod.py`):** `<PASS / FAIL / pendiente de sync del Orquestador>`

### Qué NO se verificó

- <Lista explícita y honesta de lo no verificado: entornos no probados, tests saltados (`skip`), dependencias externas sin red, o pasos reservados al Orquestador como `sync_opencode.py` / `render_arch_html.py`. Nunca escribir "todo probado" si hubo exclusiones.>
```
