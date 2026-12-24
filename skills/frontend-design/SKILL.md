---
name: frontend-design
description: 'Diseño visual distintivo anti-AI slop para UI web y reportes HTML, con vocabulario de refinamiento polish, distill, critique, bolder, quieter, typeset, colorize, layout y visualize.'
when_to_use: Al diseñar, estilizar, pulir, criticar o maquetar interfaces web, dashboards, componentes o reportes HTML.
allowed-tools: Read Write Edit Grep Glob
---

# Diseño frontend distintivo

Define **qué debe entender el lector** y luego la **dirección estética**, antes
de escribir código. Complementa a `frontend-standards` (arquitectura, estado,
a11y, rendimiento): aquélla decide *cómo se construye*; ésta, *qué se cuenta,
cómo se ve y cómo se siente*.

## 1. Antes del código: lector, vida y relato

Deduce del pedido **quién lee** y **cuánto vive** la página, y dilo en una línea.
Pregunta solo si no se puede deducir y cambia el resultado.

| Quién lee | Qué manda | Qué pasa a segundo plano |
|---|---|---|
| **Gerencia / presentación** | Figuras: una idea por pantalla, con título, figura y una línea | Toda tabla o lista por ítem, en un plegado final |
| **Técnico** | Tablas y mediciones: n, error, intervalo, método, fuente | Texto de contexto y adorno |
| **Uso diario (herramienta)** | La tarea: qué toca ahora y el botón para hacerlo | Explicaciones, historia |
| **Público general / guía** | Explicación paso a paso, sin jerga | Datos internos |

| Cuánto vive | Qué exige |
|---|---|
| **Desechable** (una vista) | Un archivo, sin dependencias ni arquitectura |
| **Desplegada** | Estados de carga/error/vacío, a11y, móvil, rendimiento: aplica `frontend-standards` |

**Relato, en todos los casos.** Escribe primero la pregunta del lector, la
respuesta en una frase y qué debe hacer o decidir. Con eso ordena la página:
respuesta → prueba principal → por qué → qué hacer → detalle.

- La primera pantalla, sola, dice de qué trata, la conclusión y qué se pide.
- Cada título es una conclusión («Faltan 3 permisos para cerrar»), no una
  etiqueta («Estado»). Una idea por sección.
- Si un gráfico dice lo mismo que un párrafo o una lista, va el gráfico.
- Para gerencia, cada sección a la vista se cuenta con una figura (SVG o CSS) que se
  entiende sin leer un párrafo. Si no hay cifras que graficar, sirve un mapa de
  estados, una línea de tiempo, un recorrido o un antes/después. Una tabla con
  bordes bonitos no es una figura, y un esquema sin cifras no debe parecer un
  gráfico de datos: sin barras ni ejes que sugieran un valor. Anima el paso de
  un estado a otro si ayuda.
- No vuelques los datos en el orden en que llegaron: agrupa, resume y deja el
  resto completo en un plegado (`<details>`) u otra vista.
- Resumir no borra: advertencias, «sin dato», fechas estimadas y pendientes de
  otros siguen visibles o a un clic, y se dice que están ahí. No inventes
  cifras ni conclusiones que los datos no sostengan.

**Dirección estética.** Elige UNA con carácter (editorial, minimalista refinado,
industrial, orgánico, institucional) y un solo rasgo memorable; el resto, sobrio.
Fija también las restricciones: stack, offline, contraste, modo claro/oscuro.

## 2. Los 5 pilares visuales anti-*AI slop*

### Pilar 1 — Tipografía con carácter

- Empareja una fuente **display/titular** y una de **texto**; que la pareja
  exprese la dirección elegida (p. ej. serif editorial, mono industrial).
- Evita Inter/Roboto/Arial/system como primera opción salvo requerimiento
  explícito o restricción de rendimiento/offline (y aun ahí, combínala con
  un titular con carácter). Detalle en `references/tipografia-color-layout.md`.
- Jerarquía clara por tamaño/peso/ tracking, no todo en el mismo cuerpo.

### Pilar 2 — Color/tema con variables

- Define tokens CSS (`--surface`, `--ink`, `--accent`, `--border`, …);
  nunca colores sueltos en componentes.
- Un **color dominante** + **un acento** definido y usado con intención.
- Evita el cliché gradiente morado/azul sobre blanco y las paletas de
  dashboard genérico. El acento debe significar algo (acción, alerta, dato clave).

### Pilar 3 — Composición espacial

- Jerarquía antes que decoración: qué manda, qué apoya, qué se omite.
- Ritmo y **espacio negativo intencional**: agrupa por proximidad, respira
  entre secciones; no rellenes cada hueco.
- Alinea a una rejilla/espaciado constante (ver tokens de espaciado en la
  referencia de tipografía/color/layout).

### Pilar 4 — Motion sobrio

- Anima solo si explica un cambio o un proceso, o guía la lectura; nunca en
  bucle decorativo. CSS-first en HTML estático/Astro.
- Respeta `prefers-reduced-motion`. Sin animación que retrase entender el contenido.

### Pilar 5 — Atmósfera y detalles

- Superficies reales: fondos, bordes sutiles (1px `var(--border)`), sombras
  mínimas y consistentes, radios coherentes.
- Contraste real, no aparente: texto y datos legibles a primera vista (WCAG AA).
- Detalles que delatan oficio: números tabulares en datos, foco visible,
  estados hover/active discretos, iconos de un solo sistema (nada de emoji como icono).

Señales de *AI slop* y rúbrica: `references/critique-y-polish.md`. Antes de entregar
cualquier página, pasa su prueba de comprensión.

Antes de `critique` o `polish`, cuando haya una URL local/remota accesible, recoge evidencia estructural y de consola sin captura con `node scripts/browser_check.mjs inspect <url>`. Genera `node scripts/browser_check.mjs screenshot <url> --out <png>` solo bajo demanda o si el diff modifica UI; `npx agent-browser diff screenshot` es una alternativa opcional para diff visual por píxeles.

## 3. Vocabulario de refinamiento

Modos que el usuario o el agente puede pedir sobre una UI ya creada o en curso.
Carga la referencia indicada **solo cuando se pida ese modo**.

| Modo | Qué ajusta | Leer |
|---|---|---|
| `critique` | Revisa la UI contra la rúbrica anti-*slop* y devuelve hallazgos priorizados | `references/critique-y-polish.md` |
| `polish` | Pulido final: espaciado, alineación, contraste, detalles | `references/critique-y-polish.md` |
| `distill` | Quita ruido y elementos redundantes; deja lo esencial | `references/critique-y-polish.md` |
| `bolder` | Sube intensidad: más carácter, contraste o presencia del diferenciador | `references/critique-y-polish.md` |
| `quieter` | Baja ruido: menos color/movimiento/decoración, más sobriedad | `references/critique-y-polish.md` |
| `typeset` | Tipografía: parejas, escala, jerarquía, interlineado | `references/tipografia-color-layout.md` |
| `colorize` | Color: dominante + acento, tokens, estados | `references/tipografia-color-layout.md` |
| `layout` | Composición: rejilla, ritmo, responsive | `references/tipografia-color-layout.md` |
| `visualize` | Datos visibles: KPIs, gráficas integradas y tablas legibles en reportes | `references/reportes-html.md` |

Flujo habitual: `critique` → `distill` → `polish`. Al crear un reporte o una página de
datos lee también `references/reportes-html.md`; las demás, solo si la tarea las pide.

## 4. Atribución

Base estética adaptada de `frontend-design` (Anthropic) y vocabulario de
refinamiento adaptado de `pbakaus/impeccable` (licencia Apache-2.0).
