# MIRROR Roadmap

This roadmap distinguishes what is **completed in Step 0** from future milestones that have **not started**.

## Step 0 — Project Foundation & Local AI Architecture (Completed)
- Modular repository layout (`frontend/`, `backend/`, `simulation/`, `data/`, `assets/`, `docs/`, `tests/`).
- FastAPI backend with `/api/v1`, central config, CORS, structured errors, logging, and OpenAPI docs.
- PostgreSQL/PostGIS SQLAlchemy layer, lazy engine, Alembic migration (`projects` metadata table), and health diagnostics.
- Local Ollama connection manager, availability checks, single-LLM policy (`qwen3:8b` default, `qwen3:4b` fallback, `nomic-embed-text` planned), basic chat endpoint, and default-deny permission boundary.
- React + TypeScript + Vite shell styled for GIS/engineering work with working navigation and live Settings diagnostics.
- CesiumJS viewer foundation with Vite static asset handling, OpenStreetMap configuration, loading/empty/error states, and isolated `ThreeSceneBridge`.
- Shared simulation interfaces (`simulation/shared/interfaces.py`).
- Baseline Pytest and Vitest suites plus documentation.

## Step 1 — Geographical Engine & Interactive 3D Map (Completed — Awaiting Approval)
- Dynamic worldwide location selection via rate-limited, cached OpenStreetMap Nominatim (`/api/v1/geography/search`).
- Local-first location & camera persistence (`data/app_state.json` + browser `localStorage`) with automatic returning-launch restore and **Change Location** action.
- Provider-based backend architecture (`backend/app/geography/providers/`) supporting Nominatim, Overpass API, configurable imagery/terrain, and optional Google Photorealistic 3D Tiles.
- Interactive CesiumJS 3D viewer with zoom/pan/rotate/tilt/reset/compass/fullscreen controls, live cursor coordinates, progressive bbox loading, and clean resource disposal.
- Extruded 3D buildings clearly differentiating verified (`osm_height`) vs. estimated (`osm_levels_estimated` / `default_estimated`) heights, plus roads, railways, bridges, parks, and water bodies.
- Overlaid Layer Manager, floating Feature Inspector with click selection/highlighting, and left-side MIRROR AI Assistant panel.
- Local caching (`data/cache/`) for offline reuse of previously fetched locations and map regions.

## Step 2 — Buildings & Infrastructure Data System (Completed — Awaiting Approval)
- Overpass API stabilization: multi-mirror endpoint rotation, exponential backoff retries, `[maxsize]` query guard, and stale-cache fallback (`data_origin: "stale_cache"`).
- Evidence-based building classification (`residential`, `commercial`, `industrial`, `office`, `educational`, `healthcare`, `civic`, `religious`, `retail`, `warehouse`, `parking`, `unknown`) preserving `real` vs. `estimated` height quality, addresses, and roof metadata.
- Rich infrastructure extraction: road classes, surface/lanes/maxspeed/oneway, railways (usage/electrification), explicitly mapped bridges & tunnels, and civic/utility point facilities (airports, stations, hospitals, schools, power, water infrastructure, waste).
- PostGIS spatial storage (`buildings`, `infrastructure_features`, `sync_regions`) with Alembic migration `0002_buildings_and_infrastructure`, SRID 4326 geometry columns, GIST indexes, and duplicate-free transactional upserts.
- Reusable ingestion/sync service (`sync_service.py`) and APIs (`/sync`, `/refresh`, `/buildings`, `/buildings/{osm_id}`, `/infrastructure`, `/infrastructure/{osm_id}`, `/summary`).
- Category-based CesiumJS styling, live map category filters in `LayerManager`, structured `FeatureInspector` with expandable raw OSM tags, and centralized white/light UI theme.

## Step 3 — Traffic & Transportation Simulation (Planned)
- Road network import and SUMO/TraCI adapter implementing `simulation/shared/interfaces.py`.
- Bottom timeline playback controls wired to real simulation snapshots.

## Step 4 — Environment Intelligence & Analytics (Planned)
- Environmental data layers and Apache ECharts integration fed by real simulation/sensor outputs.

## Step 5 — Disaster & Flood Simulation (Planned)
- DEM-backed flood/hazard modeling and evacuation routing.

## Step 6 — Energy Infrastructure Analysis (Planned)
- Grid/distribution modeling and building energy analytics.

## Step 7 — Urban Planning & Scenarios (Planned)
- Scenario branching, diffing, and side-by-side comparison.

## Step 8 — Local AI Urban Intelligence (Planned)
- Local RAG using `nomic-embed-text` + vector storage.
- Permission-checked, read-only backend tool definitions registered in `tool_registry.py`.
