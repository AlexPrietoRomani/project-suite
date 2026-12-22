---
name: frontend-design
description: 'Diseño visual distintivo anti-AI slop para UI web y reportes HTML, con vocabulario de refinamiento polish, distill, critique, bolder, quieter, typeset, colorize, layout y visualize.'
when_to_use: Al diseñar, estilizar, pulir, criticar o maquetar interfaces web, dashboards, componentes o reportes HTML.
allowed-tools: Read Write Edit Grep Glob
---

# Diseño frontend distintivo

Define la **dirección estética** antes de escribir código. Complementa a
`frontend-standards` (arquitectura, estado, a11y, rendimiento): aquélla decide
*cómo se construye*; ésta decide *cómo se ve y se siente*. Nada de aspecto
genérico de plantilla: cada interfaz debe parecer pensada para su tema.

## 1. Design Thinking previo al código

Antes del primer componente, fija por escrito (basta un comentario o el brief):

1. **Propósito:** ¿qué debe hacer/entender la persona en los primeros 5 segundos?
2. **Público y contexto:** técnico/ejectivo, escritorio/móvil, uso diario/ocasional.
3. **Dirección estética:** elige UNA con carácter — editorial, minimalista
   refinado, industrial/técnico, orgánico, brutalista suave, institucional.
   Toda decisión posterior (fuente, color, ritmo) debe poder justificarse desde ella.
4. **Restricciones técnicas:** stack, si hay CDN o va offline, rendimiento,
   contraste mínimo, modo claro/oscuro.
5. **Elemento diferenciador:** el único rasgo memorable (un tipo de letra con
   carácter, un acento cromático inusual, una composición asimétrica). Uno,
   no cinco: el resto debe ser sobrio para que ése destaque.

Si no sabes nombrar la dirección, no empieces: el resultado por defecto será
*AI slop* (ver §2).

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

- CSS-first en HTML estático/Astro: transiciones y reveals escalonados de
  alto impacto, breves y con propósito (guiar la lectura), no loops decorativos.
- Respeta `prefers-reduced-motion`. Sin animación que retrase entender el contenido.

### Pilar 5 — Atmósfera y detalles

- Superficies reales: fondos, bordes sutiles (1px `var(--border)`), sombras
  mínimas y consistentes, radios coherentes.
- Contraste real, no aparente: texto y datos legibles a primera vista (WCAG AA).
- Detalles que delatan oficio: números tabulares en datos, foco visible,
  estados hover/active discretos, iconos de un solo sistema (nada de emoji como icono).

**Señales de *AI slop*:** gradiente morado sobre blanco, tarjetas idénticas
con sombra suave, Inter en todo, iconos emoji, espaciado uniforme sin ritmo,
titulares sin carácter, cero jerarquía. Al detectarlas: `critique` (§3).

Antes de `critique` o `polish`, cuando haya una URL local/remota accesible, recoge evidencia estructural y de consola sin captura con `node scripts/browser_check.mjs inspect <url>`. Genera `node scripts/browser_check.mjs screenshot <url> --out <png>` solo bajo demanda o si el diff modifica UI; `npx agent-browser diff screenshot` es una alternativa opcional para diff visual por píxeles.

## 3. Vocabulario de refinamiento

Modos que el usuario o el agente puede pedir sobre una UI ya creada o en curso.
Carga la referencia indicada **solo cuando se pida ese modo** (§4).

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

Flujo habitual: `critique` → `distill` → `polish` (detalle en la referencia).

## 4. Carga progresiva de referencias

No cargues las tres por defecto; lee la que pida la tarea:

- `references/critique-y-polish.md` — rúbrica de revisión visual, detección de
  *AI slop*, flujo `critique` → `distill` → `polish`, `bolder`/`quieter`.
- `references/tipografia-color-layout.md` — parejas tipográficas, tokens CSS,
  escalas de espaciado, contraste WCAG AA, layouts responsivos.
- `references/reportes-html.md` — reportes HTML autocontenidos/offline: tablas
  densas legibles, KPIs, gráficas integradas, `@media print` para PDF,
  compatibilidad zero-JS cuando aplique.

## 5. Atribución

Base estética adaptada de `frontend-design` (Anthropic) y vocabulario de
refinamiento adaptado de `pbakaus/impeccable` (licencia Apache-2.0).
