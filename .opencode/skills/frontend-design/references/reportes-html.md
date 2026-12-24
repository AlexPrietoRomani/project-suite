# Reportes HTML — dashboard ejecutivo/técnico autocontenido

Guía para HTMLs de reportes y dashboards que deben verse bien **offline,
en el navegador y al imprimir a PDF**. Úsala para `visualize` y al generar
cualquier informe en `.html`.

## Reglas de autocontención (no negociables)

- **Un solo archivo**: CSS en `<style>` inline, nada de CDN de fuentes,
  librerías JS ni imágenes externas. Un CDN roto = informe ilegible.
- **Zero-JS por defecto**: el informe debe leerse completo sin ejecutar
  JavaScript. Si algo es interactivo, añade el JS inline y un `<noscript>`
  con el contenido ya renderizado en el HTML.
- **Fuentes locales con fallback**: pareja tipográfica de
  `tipografia-color-layout.md` declarada solo si está disponible; sin red,
  el *stack* de fallback sistema/Georgia debe verse bien.
- Gráficas como **SVG inline** generados en el servidor/pipeline (barras,
  líneas, sparkline simple), con ejes, unidades y leyenda dentro del propio
  gráfico — no capturas ni lienzos JS vacíos sin JS.

## Estructura del informe

El orden sale del relato y del lector (`SKILL.md` §1), no de esta lista. Piezas:

1. **Cabecera** — título que ya dice la conclusión, periodo, fecha y fuente.
2. **Respuesta y qué se pide** — una frase con la conclusión y las decisiones o
   pendientes del lector, antes de cualquier detalle.
3. **Prueba principal** — gerencia: un gráfico; técnico: la tabla de medición con
   n, error o intervalo y método. KPIs solo si alguno responde la pregunta.
4. **Alertas** — solo si las hay: lo dicen en palabras, nunca solo con color.
5. **Detalle completo** — plegado con `<details>` (se lee sin JS; ábrelo al
   imprimir) o en otra vista. Tablas con `th scope="col"`, bordes de fila, números
   a la derecha con `tabular-nums`.
6. **Metodología/notas** — definiciones, filtros y limitaciones. En una página
   técnica va junto a la medición, no al final.

## Componentes mínimos

```html
<section class="kpis">
  <div class="kpi"><span class="kpi-value">1.284</span>
    <span class="kpi-label">Informes generados</span>
    <span class="kpi-delta">+8% vs. mes anterior</span></div>
</section>
<div class="alert alert--warn">2 fuentes sin datos en el periodo; se muestran
  como «sin dato», no como 0.</div>
<table>…<td class="num">42</td>…</table>  <!-- .num { font-variant-numeric: tabular-nums; text-align:right } -->
```

## Impresión a PDF (`@media print`)

```css
@media print {
  .kpi, .alert, table, figure { break-inside: avoid; }
  h2 { break-after: avoid; }
  body { color: #000; background: #fff; }
}
@page { margin: 16mm 14mm; }
```

- `break-inside: avoid` en KPIs, alertas, tablas y figuras: nada se parte
  entre páginas; `break-after: avoid` en titulares para que no queden huérfanos.
- Oculta en papel lo que solo sirve en pantalla (botones, separadores) con
  `display: none` dentro del `@media print`.
- No dependas del fondo: si un navegador no imprime fondos, el texto y los
  bordes deben seguir entendiéndose en blanco y negro.

## Accesibilidad y datos honestos

- `<main>`, `<h1>` único, jerarquía de encabezados real, `lang` declarado.
- Cada gráfica lleva texto alternativo o una frase con la conclusión:
  «Barras: el gasto sube en marzo y baja en abril» — el SVG solo no basta.
- «Sin dato» ≠ 0: represéntalo explícitamente; huecos visibles en series.
- Cifras con unidad y decimales coherentes en todo el informe.
