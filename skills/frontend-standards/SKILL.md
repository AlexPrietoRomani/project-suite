---
name: frontend-standards
description: Estándares modernos de arquitectura Frontend, componentes, gestión de estado, accesibilidad (a11y), feedback visual y rendimiento. CARGA cuando diseñes, implementes o refactorices interfaces de usuario y componentes web.
when_to_use: Al crear o editar interfaces web, componentes de UI, hooks/composables, stores de estado cliente/servidor o tests E2E y de componentes.
allowed-tools: Read Grep Glob Write Edit
---

# Estándares de Arquitectura e Ingeniería Frontend

Aplica estos estándares de diseño e ingeniería frontend al construir, modificar o auditar interfaces de usuario. Se basan en principios de arquitectura limpia para el cliente, separación de responsabilidades, accesibilidad (a11y) y Core Web Vitals.

## Flujo de Trabajo
1. **Inspección de Contexto:** Antes de crear componentes, identifica el framework (React, Vue, Svelte, Astro, Solid), el motor de estilos (Tailwind, CSS Modules, Styled Components) y el gestor de estado remoto/local.
2. **Separación de Lógica y Presentación:** Desacopla la lógica de negocio, side-effects y mutaciones de la capa de renderizado visual.
3. **Manejo de Estados de UI:** Asegura que toda vista o componente asíncrono contemple los 4 estados canónicos (Loading/Skeleton, Error, Empty, Success).
4. **Accesibilidad y Semántica:** Emplea etiquetas HTML semánticas y contratos de accesibilidad antes de recurrir a contenedores genéricos `<div>`.
5. **Verificación y Pruebas:** Aplica pruebas de componentes (Testing Library/Vitest) y pruebas de simulación de usuario (Playwright) antes de dar la tarea por completada.

---

## 1. Arquitectura y Separación de Responsabilidades

- **Componentes de Presentación (*Dumb / UI*):** 
  - Solo reciben props y emiten eventos/callbacks.
  - No realizan llamadas directas a APIs ni acceden a stores globales complejos.
  - Son predecibles, testeables y altamente reutilizables.
- **Componentes Contenedores (*Smart / Feature*):** 
  - Conectan la UI con hooks, stores o servicios.
  - Orquestan el ciclo de vida y la composición de componentes de presentación.
- **Custom Hooks / Composables:**
  - Toda lógica que maneje efectos secundarios, cálculos derivados o sincronización con APIs DEBE encapsularse en custom hooks/composables dedicados (ej. `useUserPermissions()`, `useDebounceSearch()`).

---

## 2. Gestión de Estado: Servidor vs. Cliente

- **Estado de Servidor (*Server Cache / Remote State*):**
  - Datos obtenidos por API/red pertenecen a herramientas de caché remota (ej. TanStack Query, SWR, RTK Query, Nuxt `useFetch`).
  - NUNCA dupliques datos del servidor en estados locales (`useState`/`ref`) a menos que requieran edición en borrador independiente.
- **Estado de Cliente UI (*Local / Global Client State*):**
  - Modales abiertos, pestañas activas, temas visuales o preferencias de vista.
  - Usa stores ligeros y modulares (Zustand, Pinia, Nanostores) o estado local según el alcance necesario.
- **Estado de Formularios:**
  - Validaciones síncronas/asíncronas controladas con librerías de esquemas tipados (Zod, Valibot) y gestores de formularios (React Hook Form, Formik, VeeValidate).

---

## 3. Los 4 Estados Obligatorios de UI

Ningún componente o pantalla que consuma datos asíncronos puede pasar a producción sin implementar explícitamente:
1. **Estado de Carga (*Loading / Skeleton*):** Usa esqueletos (*skeletons*) con las dimensiones aproximadas del contenido final para evitar saltos de diseño (CLS).
2. **Estado de Error (*Error State*):** Mensaje comprensible para el usuario, sin tecnicismos ni stacktraces visibles, con un botón o mecanismo claro de reintento (*Retry*).
3. **Estado Vacío (*Empty State*):** Si la lista o resultado tiene 0 elementos, muestra una ilustración o icono sutil, una explicación clara y una llamada a la acción (*Call to Action*, ej. "Crear primer registro").
4. **Estado Exitoso (*Success / Data Display*):** Visualización clara de los datos cargados.

---

## 4. Accesibilidad (a11y) y HTML Semántico

- **HTML Semántico Obligatorio:** Usa `<main>`, `<header>`, `<footer>`, `<nav>`, `<aside>`, `<section>`, `<article>`, `<button>` y `<input>` en lugar de construir botones o enlaces con `<div onClick="...">`.
- **Navegación por Teclado:** Todo elemento interactivo debe ser alcanzable con `Tab`, operable con `Enter` y `Space`, y mantener un indicador de foco visible (`focus-visible`).
- **Atributos ARIA:** Usa ARIA solo cuando el HTML nativo no proporcione la semántica requerida (`aria-expanded`, `aria-controls`, `aria-label`, `role="alert"`).
- **Contraste y Escala:** Relación mínima de contraste de 4.5:1 para texto normal (WCAG AA). Los targets táctiles miden al menos 44x44px en móviles.

---

## 5. Rendimiento y Core Web Vitals

- **Largest Contentful Paint (LCP):** Optimiza imágenes críticas con formatos modernos (WebP/AVIF), atributos `fetchpriority="high"` y dimensiones explícitas `width` y `height`.
- **Cumulative Layout Shift (CLS):** Reserva espacio con `aspect-ratio` o contenedores de tamaño fijo para imágenes, anuncios y banners dinámicos.
- **Interaction to Next Paint (INP):** Evita bloquear el hilo principal. Aplica *debouncing* o *throttling* en inputs de búsqueda y eventos de scroll/resize.
- **Code-Splitting Dinámico:** Carga diferida (*lazy loading*) de rutas secundarias, modales pesados o bibliotecas de gráficos/mapas mediante `dynamic import()` o `React.lazy()`.

---

## 6. Convenciones de Nomenclatura y Archivos

- **Componentes:** `PascalCase.tsx` / `PascalCase.vue` (ej. `UserProfileCard.tsx`).
- **Hooks:** `useCamelCase.ts` (ej. `useDebounce.ts`, `useAuthSession.ts`).
- **Utilidades y Servicios:** `kebab-case.ts` (ej. `format-currency.ts`, `api-client.ts`).
- **Estilos:** Colocados junto al componente (`UserProfileCard.module.css`) o vía utilidades atómicas.

---

## 7. Referencias Canónicas y Herramientas del Ecosistema

- **shadcn/ui (Arquitectura de Componentes y Estilizado):**
  - Adopta el principio de componentes accesibles desacoplados: primitivas sin estilos (Radix UI) combinadas con utilidades atómicas (Tailwind CSS) mediante utilidades como `cn()` (`clsx` + `tailwind-merge`).
  - Emplea el patrón `asChild` para composición de elementos interactivos sin añadir wrappers `<div>` innecesarios.
  - Sigue una paleta de tokens semánticos configurables (`--background`, `--primary`, `--muted`, `--destructive`).
- **@ui-sdk (`ui-sdk.dev`, `0.1.0-beta`) — Opt-In (Headless Complejo + Agent Bridge):**
  - Alternativa **opcional (opt-in)** a `shadcn/ui`/Radix para primitivas *headless* complejas o aplicaciones que requieran *Agent Bridge* (`createAgent` + WebMCP `document.modelContext`) en islas interactivas de Astro o componentes `'use client'` de Next.js.
  - Se pregunta en `/init` (default **no**, flag `--ui-sdk`); nunca se instala por defecto.
  - `npx playwright test` se reserva para suites E2E que el propio proyecto ya mantiene.
- **Inspección de navegador (CDP, 0-deps):** usa `node scripts/browser_check.mjs inspect|flow|screenshot <url>` para validar navegación, formularios, estados y consola sin servidor MCP. `npx agent-browser diff screenshot` es opcional para comparar píxeles; `npx playwright test` queda para suites E2E propias del proyecto.
- **Mirar la pantalla (obligatorio en cada cambio visible):** abre la página en un navegador real y haz la tarea principal. Captura cada vista cambiada y sus estados (cargando, vacío, error, menú abierto) en PC (`--viewport 1366x768`) y celular (`--viewport 375x812`), con `screenshot <url> --full-page --out .project-suite/capturas/<tarea>/pc-<vista>.png` y `celular-<vista>.png`.
  Abre cada imagen y responde: ¿se entiende en 5 segundos?, ¿se ve bien, sin cortes ni encimados?, ¿se usa bien con el pulgar? Corrige lo que salga «no», captura de nuevo y anota en `revision.md`, en la misma carpeta, qué miraste y qué corregiste. Que la captura exista no cuenta como revisión. Sin navegador, escribe ahí «Sin navegador: motivo» y dilo al reportar.

---

## 8. Dirección estética y refinamiento visual

Para la **dirección estética** antes de codificar, la prevención de *AI slop*,
el refinamiento visual (`polish`, `critique`, `distill`, `bolder`, `quieter`)
o el diseño de **reportes HTML** autocontenidos, carga la skill
`frontend-design` (sus referencias se leen bajo demanda según el modo pedido).
Esta skill sigue siendo la norma de arquitectura, estado, a11y y rendimiento;
`frontend-design` decide cómo se ve y se siente la interfaz.
