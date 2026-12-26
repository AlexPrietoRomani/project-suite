---
name: bitacora
description: Registra y consulta incidentes/bugs/refactors en la memoria global con formato forense (sintoma -> hipotesis -> causa raiz -> resolucion -> verificacion -> lecciones). CARGA al resolver un error, documentar un incidente o antes de depurar (consultar primero).
when_to_use: Ante cualquier bug/bloqueo resuelto, o para consultar incidentes previos.
allowed-tools: Read Grep Glob Write Bash(python scripts/memory_store.py *) Bash(git rev-parse *)
---

# Bitácora de Incidencias

Registra bugs, bloqueos y refactors resueltos en la memoria global de project-suite (`~/.project-suite/memory.db`), para no reincidir y para consultar incidentes previos antes de depurar de cero. `scripts/` es la carpeta del plugin project-suite.

**`--root` es siempre el checkout principal**, también desde una worktree: el id del repo se calcula a partir de esa ruta, y con la ruta de la worktree la entrada quedaría etiquetada con otro repo (y `prune` del repo principal nunca la revisaría). El checkout principal es la carpeta que contiene la ruta de `git rev-parse --path-format=absolute --git-common-dir`.

## Flujo

1. **Consulta primero (obligatorio ante un error).** Antes de diagnosticar, busca con 3 o 4 palabras clave y lee la entrada candidata completa:

   ```bash
   python scripts/memory_store.py search "<3 o 4 palabras clave>" --root <checkout principal> --scope both --read-only
   python scripts/memory_store.py detail <id, p. ej. G12> --root <checkout principal> --scope both
   ```

   La búsqueda exige todas las palabras: una frase larga puede no devolver nada; reintenta con menos. Cada línea indica el repo de origen. Si hay coincidencia, parte de su causa raíz, su `Cue` y sus lecciones, y dilo al usuario.

2. **Redacta la entrada.** Con la evidencia real del incidente resuelto, escribe el cuerpo (formato de abajo) en un archivo temporal UTF-8, fuera del repo.

3. **Guarda.**

   ```bash
   python scripts/memory_store.py save --kind incident --title "YYYY-MM-DD — <título corto> — <componentes>" --body-file <ruta> --cue "<señal de disparo>" --scope global --scope-class <INV|DOM> --root <checkout principal>
   ```

4. **Cierra.** Informa el `id` devuelto y la lección clave. Si la causa raíz revela un cambio de contrato (DB/API/arquitectura), sugiere `especificar` o `auditar-coherencia`.

## Reglas / Salida

- **Formato forense fijo del cuerpo.** 6 secciones, en este orden y con estos títulos:
  1. `### 1. Síntoma Observado / Reporte` — qué falló, entorno (Local/Staging/Producción) y traza de error o payload fallido en bloque de código.
  2. `### 2. Hipótesis de Diagnóstico` — teorías numeradas, cada una con su resultado (Descartada porque… / Confirmada mediante…).
  3. `### 3. Causa Raíz` — explicación técnica **real** del porqué (condición de carrera, desalineación de contrato de API, concurrencia en DB, timeout en llamada síncrona, etc.). Nunca una causa genérica ni especulativa cuando ya se resolvió.
  4. `### 4. Resolución e Implementación` — pasos exactos y archivos editados/refactorizados; incluye diff de referencia cuando aporte.
  5. `### 5. Verificación y Mediciones` — pruebas ejecutadas que certifican la resolución sin regresiones; incluye tiempos/telemetría antes/después si aplica.
  6. `### 6. Lecciones Aprendidas (Retroalimentación)` — campos estructurados de memoria transferible (base Harness²):
     - `* **Cue (Señal de disparo):**` condición técnica o síntoma que activa esta regla ante problemas futuros.
     - `* **Dominio:**` subsistema o tecnología (`Worker / Database`, `Gateway`, `Cache`, etc.).
     - `* **Tipo de ajuste:**` `INV` (invariante/guardarraíl técnico generalizable) o `DOM` (ajuste específico del dominio/proyecto).
     - `* **Confianza:**` `alta`, `media` o `baja`.
     - `* **Lección accionable:**` regla concreta para no reincidir (invariantes, validaciones, reintentos con backoff, circuit breakers).
     - `* **Evidencia:**` métrica o prueba que valida la efectividad del guardarraíl.
- **Fecha absoluta** `YYYY-MM-DD` en el título (nunca "hoy"/"ayer" ni relativa).
- **Sin secciones en blanco ni placeholders:** cada sección con contenido real del incidente; nada de "TBD"/"TODO".
- **Nunca guardar credenciales:** ni contraseñas, tokens, claves o cadenas de conexión, tampoco dentro de trazas o diffs. Redáctalas antes de guardar; la memoria global se comparte entre repos.
- **`docs/logs/log.md` antiguo:** historial de solo lectura; no se escribe ni se borra. Se importa con `python scripts/memory_store.py migrate --scope global --root <checkout principal>` (sin `--archive`); revisa `unrecognized`, `unrecognized_titles` y `matched_truncated` (entradas omitidas porque ya hay un incidente con ese título recortado) antes de confiar en la importación.
- **Borrar una entrada equivocada:** corre primero `python scripts/memory_store.py delete <L<n>|G<n>> --dry-run --root <checkout principal>` y solo tras el sí del usuario ejecuta el mismo comando sin `--dry-run` (crea respaldo en `<carpeta>/respaldos/`).
- **Engram (opcional):** solo memoria episódica complementaria; la estructura del código se consulta con `python scripts/suite.py map` (mapa) o `python scripts/suite.py graph` (llamadores e impacto). `project-suite` funciona al 100% sin Engram.
