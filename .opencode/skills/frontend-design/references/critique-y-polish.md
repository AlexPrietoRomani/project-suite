# Critique y polish — rúbrica anti-*AI slop*

Úsala cuando se pida `critique`, `polish`, `distill`, `bolder` o `quieter`,
o antes de entregar una UI que «parece de plantilla». No la cargues por defecto.

## Checklist de detección de *AI slop*

Marca cada patrón presente; tres o más = rediseño de dirección, no retoque.

- [ ] Gradiente morado/azul sobre blanco, o paleta «dashboard genérico» sin acento propio.
- [ ] Inter, Roboto o Arial por defecto en todo, sin fuente titular con carácter.
- [ ] Tarjetas idénticas en fila, misma sombra suave, mismo radio, sin jerarquía entre ellas.
- [ ] Espaciado perfectamente uniforme: ningún ritmo, ningún respiro intencional.
- [ ] Iconos emoji o de sistemas mezclados; el emoji usado como «icono de feature».
- [ ] Titulares y cuerpo casi del mismo tamaño/peso: nada manda.
- [ ] Texto centrado en bloque genéricos tipo hero de SaaS sin contenido específico.
- [ ] Copy de relleno («Bienvenido a nuestra plataforma…») intercambiable con cualquier producto.
- [ ] Animaciones decorativas en bucle que no guían la lectura.
- [ ] Color de acento aplicado a todo por igual (botones, enlaces, bordes, fondos).

## Rúbrica rápida (0 = slop, 2 = con carácter)

| Dimensión | 0 | 1 | 2 |
|---|---|---|---|
| **Comprensión** | La primera pantalla no dice la conclusión | Se deduce leyendo más abajo | Dice de qué trata, la conclusión y qué hacer |
| Tipografía | Una fuente genérica para todo | Pareja correcta pero tímida | Pareja con carácter acorde a la dirección |
| Color | Sin dominante ni acento definidos | Tokens existen, acento tímido | Dominante + acento con significado |
| Composición | Todo igual, alineado al centro | Algo de jerarquía | Jerarquía y espacio negativo intencionales |
| Motion | Ninguno o bucles decorativos | Transiciones correctas | Reveal escalonado sobrio que guía la mirada |
| Detalles | Contraste aparente, sin foco visible | Cumple lo básico | Bordes/sombras/números tabulares cuidados |

**Prueba de comprensión (obligatoria antes de entregar).** Mira solo la primera
pantalla, o pásasela a un lector sin contexto, y responde: ¿de qué trata?, ¿cuál es
la conclusión?, ¿qué hay que hacer? Si alguna falla, no se entrega: reordena.

## Flujo `critique` → `distill` → `polish`

1. **`critique`** — Recorre la checklist y la rúbrica. Devuelve hallazgos
   priorizados (qué, dónde, por qué mata la dirección estética), no una
   lista de gustos. Propón UNA corrección principal por hallazgo.
2. **`distill`** — Elimina antes de añadir: quita elementos redundantes,
   baja el número de colores/tamaños de fuente usados, fusiona bloques que
   dicen lo mismo. Si algo no apoya al propósito, fuera.
3. **`polish`** — Con la estructura ya limpia: ajusta espaciado a la escala,
   alinea a la rejilla, sube contraste que falle, corrige foco visible,
   números tabulares en datos, estados hover/active discretos. Recorre la
   vista completa a distancia de lectura: lo primero que se ve debe ser lo
   importante.

## Cuándo `bolder` y cuándo `quieter`

- **`bolder`** — Cuando la rúbrica da 0–1 en tipografía/color y todo se lee
  «seguro». Sube UNA cosa: el tamaño/peso de la fuente titular, la saturación
  del acento en su único uso, o la asimetría de una composición. Nunca subas
  todo a la vez: sin contraste con lo sobrio, nada destaca.
- **`quieter`** — Cuando hay varios acentos compitiendo, motion en cada
  bloque o sombras/bordes en cada tarjeta. Deja un solo foco de color y un
  solo gesto de motion; el resto a tonos neutros del token `--ink`/`--border`.

## Salida esperada de un `critique`

1. Veredicto de una línea: ¿hay dirección reconocible o es plantilla?
2. Hallazgos priorizados con la corrección propuesta para cada uno.
3. Qué modo sigue: `distill` (si sobra ruido), `bolder`/`quieter` (si el
   problema es intensidad) o `polish` (si solo faltan detalles).
