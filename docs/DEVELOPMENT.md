# Local Development Guide (Windows PowerShell)

## Prerequisites

- **Node.js** 20+ (verified with `v24.18.0`) and **npm** (verified with `11.16.0`)
- **Python** 3.11+ (verified with `3.14.6`)
- Optional: **Ollama** (see [LOCAL_AI.md](LOCAL_AI.md))
- Optional: **PostgreSQL + PostGIS** (see [DATABASE_SETUP.md](DATABASE_SETUP.md))

## Environment File

```powershell
cd c:\Mirror
Copy-Item .env.example .env
```

All defaults work out of the box even with PostgreSQL unconfigured and Ollama stopped.

## Backend Setup & Run

```powershell
cd c:\Mirror\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Interactive OpenAPI docs are available at:
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- Health endpoint: `http://127.0.0.1:8000/api/v1/health`

## Frontend Setup & Run

```powershell
cd c:\Mirror\frontend
npm install
npm run dev
```

Frontend serves on `http://127.0.0.1:5173`.

### Geography Providers & Offline Cache

Default providers (`OpenStreetMap` raster tiles, `Nominatim` geocoding, `Overpass API` vector layers, `EllipsoidTerrainProvider`) require **no API keys**. See [GEOGRAPHICAL_ENGINE.md](GEOGRAPHICAL_ENGINE.md) and [MAP_DATA_SOURCES.md](MAP_DATA_SOURCES.md) for optional satellite imagery, terrain server, and Google Photorealistic 3D Tiles environment variables.

Cached geocoding and Overpass responses are stored in `data/cache/` and the active location is persisted in `data/app_state.json` (both gitignored). When PostgreSQL + PostGIS is configured, run `.\.venv\Scripts\python.exe -m alembic upgrade head` from `c:\Mirror\backend` to apply both `0001_initial_project_metadata` and `0002_buildings_and_infrastructure`.

## Build & Type Checking

```powershell
cd c:\Mirror\frontend
npm run typecheck
npm run build
```

Cesium static assets (`Workers`, `ThirdParty`, `Assets`, `Widgets`) are automatically copied into `frontend/dist/cesium/` during `npm run build` by `vite-plugin-static-copy`.

## Running Tests

### Backend (Pytest)

```powershell
cd c:\Mirror\backend
.\.venv\Scripts\python.exe -m pytest
```

### Frontend (Vitest)

```powershell
cd c:\Mirror\frontend
npm test
```
