# Geographical Engine (Step 1)

This document explains MIRROR's Step 1 interactive 3D geographical engine, dynamic location selection workflow, and data-quality guarantees.

## 1. Dynamic Location Selection (No Hardcoded City)

MIRROR is not locked to a single predefined city.

- **First launch:** Displays the Location Selection modal (`LocationSearchModal.tsx`). Searching resolves any supported city, town, or geographical place worldwide (e.g., Nashik, Pune, Mumbai, London, New York).
- **Returning launch:** Restores the previously selected location and last camera position automatically from local storage (`mirror.active_location.v1`) reconciled with `data/app_state.json` on the backend.
- **Change Location:** Available at any time in the top bar.

## 2. Backend Provider Architecture

Located under `backend/app/geography/`:

- `config.py` — Reads provider selection, rate limits, bbox caps, and optional keys from environment variables.
- `cache.py` — Local TTL JSON cache stored in `data/cache/` (`geocode/` and `osm/`, gitignored).
- `location_store.py` — Local-first persistence (`data/app_state.json`, gitignored) storing active location, camera state, and up to 8 recent locations.
- `providers/base.py` — Abstract `GeocodingProvider` and `VectorDataProvider` interfaces.
- `providers/nominatim.py` — Rate-limited (≥ 1.0 s spacing), cached OpenStreetMap Nominatim client with custom `User-Agent`.
- `providers/overpass.py` — OpenStreetMap Overpass API client with bounding-box guard (`MAX_OVERPASS_AREA_KM2=16.0`), feature cap for 8 GB VRAM / 16 GB RAM, and strict real-vs-estimated tagging.

## 3. Progressive Loading & Performance

- On location selection, the frontend computes a conservative ~1.2 km radius bounding box (`computeSafeBBox`, ~5.7–6.8 km²) centered on the chosen coordinates.
- Feature counts are capped per request (`max_features=1800` default) to prevent exhausting 8 GB VRAM or 16 GB system RAM.
- Users can pan elsewhere and click the **Load Current View** refresh icon in the overlaid map controls to load OSM layers around the new viewport center.
- Previous CesiumJS entities are cleared via `entities.removeAll()` before loading new regions, and `viewer.destroy()` + `ThreeSceneBridge.dispose()` run on unmount.

## 4. Building Heights & Data Honesty

OpenStreetMap does not guarantee complete 3D height coverage:

| `height_source` | `height_quality` | Meaning | Visual Hint |
| --- | --- | --- | --- |
| `osm_height` | `real` | Verified from OSM `height` tag (supports `m`/`ft`) | Lighter slate `#9fb3c8` |
| `osm_levels_estimated` | `estimated` | Derived as `building:levels × 3.2 m` | Muted charcoal-blue `#6b7788` |
| `default_estimated` | `estimated` | Low-rise fallback (`6.0 m`) when neither tag exists | Muted charcoal-blue `#6b7788` |

Clicking any building or feature highlights it in restrained blue and opens the floating **Feature Inspector** with coordinates, tags, source attribution, and explicit `real` vs `estimated` badge.

## 5. API Endpoints (`/api/v1/geography`)

- `GET /api/v1/geography/providers` — Non-secret provider configuration metadata & Overpass mirror list.
- `GET /api/v1/geography/search?q=...&limit=6` — Debounced/cached geocoding search.
- `GET /api/v1/geography/location` — Read active persisted location + recent history.
- `PUT /api/v1/geography/location` — Persist active location and optional camera state.
- `DELETE /api/v1/geography/location` — Clear active location (keeps recent history).
- `POST /api/v1/geography/area-data` — Retrieve normalized OSM vector features (with optional PostGIS sync).
- `POST /api/v1/geography/sync` — Synchronize a bounded area into PostgreSQL/PostGIS.
- `POST /api/v1/geography/refresh` — Clear stale database records in bbox and force fresh live fetch.
- `GET /api/v1/geography/buildings` — Paginated bounded spatial query (`south/west/north/east`, `category`, `height_quality`).
- `GET /api/v1/geography/buildings/{osm_id}` — Individual building details.
- `GET /api/v1/geography/infrastructure` — Paginated bounded spatial query (`layer`, `category`, bbox).
- `GET /api/v1/geography/infrastructure/{osm_id}` — Individual infrastructure details.
- `GET /api/v1/geography/summary` — Category counts, real vs. estimated height totals, and sync freshness.

## 6. PostGIS Persistence & Overpass Resilience (Step 2)

- **Overpass mirrors:** Rotates through `OVERPASS_BASE_URL` and `OVERPASS_FALLBACK_URLS` with bounded exponential backoff retries (`OVERPASS_MAX_RETRIES`) and falls back to expired local cache (`data_origin="stale_cache"`) if every live mirror fails (e.g., HTTP 502).
- **PostGIS schema (`0002_buildings_and_infrastructure`):** Creates `buildings`, `infrastructure_features`, and `sync_regions` tables with SRID 4326 `geometry` columns, `GIST` spatial indexes, and unique constraints preventing duplicates on repeated syncs.
- **Honest persistence reporting:** Every sync response includes `database_sync.persisted` (`true`/`false`) and `status` (`saved`, `not_configured`, `unavailable`, `error`, `skipped`) so the app never silently pretends data was saved when PostgreSQL is offline.
