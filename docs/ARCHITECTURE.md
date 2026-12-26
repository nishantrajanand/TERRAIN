# Architecture (Step 1 Implementation)

This document describes what is **actually implemented** through Step 1, clearly separating active foundations from deferred capabilities.

## High-Level Component Boundaries

```
[ React + TypeScript Frontend (Vite :5173) ]
   ├── Layouts: TopBar (Location + Change Location), LeftAIPanel, BottomPanel (telemetry + reserved tabs)
   ├── Geography:
   │     ├── CesiumViewer.tsx       Interactive 3D globe, camera controls, picking, progressive load
   │     ├── layerBuilder.ts        Modular imagery, terrain, buildings, roads, railways, bridges, parks, water
   │     ├── config.ts              Centralized provider config & safe bbox calculation
   │     ├── locationStorage.ts     Local-first active/recent location persistence
   │     └── ThreeSceneBridge.ts    Strictly isolated custom 3D overlay bridge
   ├── Components: LocationSearchModal, MapControls, LayerManager, FeatureInspector, SettingsView
   └── Services: Typed HTTP client -> /api/v1/*
                 │
                 ▼  (CORS-restricted localhost HTTP)
[ FastAPI Backend (:8000) ]
   ├── /api/v1/health          System health aggregator
   ├── /api/v1/health/database PostgreSQL + PostGIS check
   ├── /api/v1/ai/*            Ollama status, models, test, basic chat
   ├── /api/v1/geography/*     providers, search, location, area-data, sync, refresh, buildings, infrastructure, summary
   ├── /api/v1/projects        Project metadata (PostgreSQL or graceful empty)
   ├── geography/
   │     ├── config.py              Provider configuration & mirror endpoints
   │     ├── classification.py      Evidence-based building, road & facility classifiers
   │     ├── cache.py               Local TTL + stale-read disk/memory cache (data/cache/)
   │     ├── repository.py          Transactional PostGIS upserts, spatial queries & dedup
   │     ├── sync_service.py        Reusable Overpass -> PostGIS ingestion pipeline
   │     ├── location_store.py      Local-first state persistence (data/app_state.json)
   │     └── providers/             base.py, nominatim.py, overpass.py (mirrors + retries)
   └── intelligence/           OllamaClient, ModelManager, Orchestrator, Permissions (default-deny)
```

## Key Design Decisions

1. **Optional Dependencies Never Block Startup**
   - `DatabaseManager` constructs the SQLAlchemy engine lazily and catches connection errors cleanly.
   - `OllamaClient` uses explicit timeouts and maps transport/HTTP failures to structured JSON errors (`503 Service Unavailable` for chat; `200` diagnostics with `status: "unavailable"` for health/status endpoints).
2. **Separation of Geographical vs. Custom 3D Rendering**
   - `frontend/src/geography/CesiumViewer.tsx` owns the CesiumJS WebGL globe container (with `CESIUM_BASE_URL` copied via `vite-plugin-static-copy` and `Cesium.Ion.defaultAccessToken = ""`).
   - `frontend/src/geography/ThreeSceneBridge.ts` owns a separate `THREE.Scene`/`WebGLRenderer` mounted in a sibling pointer-events-none overlay container.
3. **Zero Cloud AI Dependency**
   - No OpenAI, Gemini, or Claude SDKs or API keys exist anywhere in the repository.
4. **No Fake Data**
   - The `projects` table has no seed rows.
   - The CesiumJS viewer displays an explicit empty state until `VITE_OSM_TILE_URL` is configured.
   - Future modules (Buildings, Traffic, Environment, Disaster Management, Energy, Urban Planning, Analytics) display transparent `not_implemented` placeholders.
5. **Security & Permission Boundaries**
   - `AIPermissionPolicy` enforces default-deny for `database_read`, `database_write`, `filesystem_read`, `filesystem_write`, `shell_execute`, `external_network`, and `tool_execution`.
   - Passwords in database URLs are masked before appearing in any API response or log line.
   - Secrets and datasets are excluded via `.gitignore`.
6. **Simulation Interface Contract**
   - `simulation/shared/interfaces.py` defines `SimulationAdapter`, `SimulationConfig`, `SimulationSnapshot`, `SimulationDomain`, and `SimulationRunState` for future SUMO/TraCI and physics engines. No simulations are executed in Step 0.
