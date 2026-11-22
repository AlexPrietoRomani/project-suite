# Estructura de Carpetas, Bundle `.rscignore` y Deploy (Astro + Starlette + Shiny)

> Documento de referencia de [`webapp-standards`](../SKILL.md). Cárgalo al crear la estructura inicial de la app web, configurar `.rscignore`, escribir el pipeline de build/deploy o validar versiones de dependencias.

## 1. Estructura de Carpetas y Frontera Commit/Generado

Mantén esta estructura de referencia. Marca con `*` lo generado automáticamente, que **NO se commitea** (debe estar en `.gitignore` **y** en `.rscignore`):

```text
proyecto/
├── app.py                  # Entrypoint ASGI de producción (Starlette)
├── requirements.txt        # Dependencias Python de producción
├── .env                    # Secretos locales (NO commitear) *
├── .env.example            # Plantilla de variables (SÍ commitear)
├── .gitignore
├── .rscignore              # Exclusiones para ShinyApps.io/Posit (crítico)
├── backend/
│   ├── main.py             # Servidor de desarrollo local (FastAPI/uvicorn)
│   ├── engine.py           # Lógica de negocio (KPIs, cálculos, filtros)
│   ├── dashboard.py        # App Shiny for Python
│   ├── static/             # HTML/CSS compilado de Astro (NO commitear) *
│   └── data/               # Datos fuente de producción
├── frontend/
│   ├── src/pages/index.astro   # ÚNICA página (SPA)
│   ├── public/                 # Activos estáticos
│   ├── dist/                   # Build (NO commitear) *
│   ├── node_modules/           # (NO commitear) *
│   ├── astro.config.mjs
│   ├── package.json
│   ├── pnpm-lock.yaml          # (SÍ commitear)
│   └── pnpm-workspace.yaml     # (SÍ commitear)
├── scripts/inline_js.py    # Post-procesador de JS para ShinyApps.io
└── tests/                  # Tests del backend y E2E (test_api.py, test_engine.py)
```

- **Lockfiles SÍ se commitean:** `pnpm-lock.yaml`, `pnpm-workspace.yaml`. `node_modules/`, `dist/`, `backend/static/` y `.venv/` NO.
- **Datos:** commitea los pequeños y de negocio (`config_excepciones.csv`, ajustes manuales); ignora los CSV/artefactos grandes y regenerables.

## 2. `.rscignore` Mínimo Obligatorio y Pipeline de Deploy

`.rscignore` es **crítico**: sin él, `rsconnect` incluye `frontend/`, `node_modules/`, `notebooks/`, `docs/`, `tests/`, `scripts/` y `.venv/` en el bundle, lo que ralentiza el deploy y puede causar **checksum mismatch**. Contenido mínimo obligatorio:

```text
frontend/
frontend/*
node_modules/
node_modules/*
notebooks/
notebooks/*
docs/
docs/*
tests/
tests/*
scripts/
scripts/*
.venv/
venv/
data/output/
.env
```

Pipeline unificado (build → inline → copia → deploy), en PowerShell:

```powershell
cd frontend; pnpm run build; cd ..
uv run python scripts/inline_js.py            # inyecta JS inline, corrige favicon (evita /_astro/ roto)
xcopy /E /Y frontend\dist\* backend\static\   # estáticos al backend
uv run python -c "from rsconnect.main import cli; cli()" deploy shiny . --entrypoint app:app --name TU_USUARIO --app-id TU_APP_ID
```

El servidor remoto debe ver a Starlette (`app:app`) como entrypoint. Para el pre-vuelo (build + `requirements.txt` sincronizado + secretos) y el diagnóstico de suspensiones/fallos del free-tier, delega en la skill `shinyapps-deploy` cuando exista en el proyecto.

## 3. Dependencias y Versionado

| Herramienta      | Recomendado                 | Notas                                                        |
|------------------|-----------------------------|--------------------------------------------------------------|
| Gestor Python    | `uv`                        | 10-100x más rápido que `pip`; resolución determinista.       |
| Gestor Node.js   | `pnpm` (corepack)           | Evita *phantom deps*; store compartido.                      |
| Python target    | 3.11+                       | En 3.13 usa `numpy>=2.1.0` (hay wheels; `1.26.x` no compila).|
| uvicorn dev      | `--reload-exclude ".venv"`  | Evita reinicios infinitos en Windows.                        |

`requirements.txt` de producción incluye al menos: `starlette>=0.45.0`, `shiny>=1.2.0`, `uvicorn>=0.34.0`, `pandas>=2.2.0`, `numpy>=2.1.0`, `plotly>=6.0.0`, `rsconnect-python>=1.28.0` (`fastapi` solo si se usa el server de dev local).
