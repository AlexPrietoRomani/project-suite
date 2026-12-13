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

1. **Cabecera** — título, subtítulo con periodo, fecha de generación y fuente
   de datos. Quien abre el archivo debe saber de qué y de cuándo es en 2 segundos.
2. **KPIs** — fila de 3–5 indicadores: cifra grande (nivel titular), etiqueta,
   y variación con signo y periodo («+8% vs. mes anterior»). Nada más compite aquí.
3. **Hallazgos** — 3–6 viñetas con la cifra dentro de la frase, no frases
   genéricas. Lo accionable primero.
4. **Bloques de alerta** — solo si hay algo que alertar: fondo claro del token
   de estado + texto que lo dice en palabras (nunca solo color).
5. **Tablas densas legibles** — cabecera con `th scope="col"`, filas alternas
   muy sutiles o solo bordes de fila, alineación derecha y
   `font-variant-numeric: tabular-nums` en columnas numéricas, cierre con
   fila de totales destacada si aplica.
6. **Metodología/notas** — definiciones, filtros aplicados y limitaciones,
   al final y en letra menor.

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
