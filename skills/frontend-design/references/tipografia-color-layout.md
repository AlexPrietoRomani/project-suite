# Tipografía, color y layout — tokens y reglas

Úsala para `typeset`, `colorize` y `layout`, y al crear cualquier UI nueva.
No la cargues por defecto.

## Parejas tipográficas (titular + texto)

Elige según la dirección estética (§1 de la skill). La columna de *fallback*
es la red de seguridad offline: sin red deben seguir viéndose bien.

| Dirección | Titular | Texto | Fallback offline |
|---|---|---|---|
| Editorial | `Fraunces`, serif expresiva | `Source Serif 4` o serif de lectura | `Georgia, 'Times New Roman', serif` |
| Técnico/industrial | `Space Grotesk` | `IBM Plex Sans` | `system-ui, sans-serif`; datos en `ui-monospace, 'Cascadia Mono', monospace` |
| Minimalista refinado | Serif ligera o sans con tracking | Misma familia en cuerpo normal | `Georgia, serif` / `system-ui, sans-serif` |
| Institucional | Serif clásica | Sans neutra de lectura | `Georgia, serif` / `-apple-system, 'Segoe UI', sans-serif` |
| Orgánico | Serif cálida redondeada | Sans humanista | `Georgia, serif` / `'Segoe UI', system-ui, sans-serif` |

Reglas: máximo dos familias (+ mono para datos/código); carga solo los pesos
usados (400/600/700); datos numéricos siempre con `font-variant-numeric: tabular-nums`.

## Sistema de tokens CSS

Define una vez en `:root` y no uses colores sueltos en componentes:

```css
:root {
  --surface: #fbfaf7;   /* fondo de página */
  --surface-raised: #ffffff;
  --ink: #1a1d21;       /* texto principal */
  --ink-muted: #5b6270; /* texto secundario, aún ≥4.5:1 */
  --accent: #b3451f;    /* ÚNICO acento: acción/dato clave */
  --accent-ink: #fff8f2;/* texto sobre el acento */
  --border: #e3e0d9;    /* bordes 1px */
  --ok: #2e7d46;
  --warn: #9a6b00;      /* con fondo claro, nunca solo el color para avisar */
  --danger: #b3261e;
  --radius: 10px;
  --space-1: 4px; --space-2: 8px; --space-3: 16px;
  --space-4: 24px; --space-5: 40px; --space-6: 64px;
}
```

Ejemplo de tono, no de paleta cerrada: cambia el acento según la dirección,
mantén la estructura de tokens.

## Jerarquía tipográfica de 3 niveles

Basta con tres niveles; más niveles crean ruido, no jerarquía:

1. **Titular** — 1.4–1.9× el cuerpo… en display puede llegar a 2.5×; peso 600/700.
2. **Subtítulo/cuerpo destacado** — 1.1–1.25×, peso 600 o color `--ink-muted`.
3. **Cuerpo** — base 16px mínimo en web, interlineado 1.5–1.65; captions a 0.8×.

Añade tracking negativo leve en titulares grandes y deja el tracking normal
en el cuerpo. Ancho de línea para leer: 60–75 caracteres (`max-width: 70ch`).

## Contraste y espaciado (reglas duras)

- **WCAG AA:** texto normal ≥ **4.5:1**; texto grande (≥24px o ≥19px bold) y
  componentes UI ≥ **3:1**. Verifica `--ink-muted` y `--accent` sobre
  `--surface`, no solo sobre blanco.
- Nunca transmitas estado solo por color: acompaña `--warn`/`--danger` de
  texto o icono.
- **Espaciado:** escala en múltiplos de 4px (tokens `--space-*`); el ritmo
  vertical se crea variando el espacio *entre* grupos, no dentro de ellos.
- Targets táctiles ≥ 44×44px en móvil; foco visible siempre (`:focus-visible`).

## Layout responsive

- Rejilla simple primero: una columna con `max-width` para lectura; pasa a
  2+ columnas solo cuando el contenido sea escaneable (dashboards, tablas).
- Breakpoints por contenido (cuando se rompe), no por dispositivo: típico
  640px y 1024px.
- En móvil: titulares que no desborden, tablas con scroll-x o reordenadas a
  tarjetas, KPIs en 1 columna. Nada de zoom horizontal ni `100vw` con scrollbar.
