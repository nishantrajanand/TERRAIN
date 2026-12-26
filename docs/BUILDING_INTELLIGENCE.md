# MIRROR — Step 3: Building Intelligence

This document describes the implemented **Step 3 Building Intelligence** architecture in MIRROR (`C:\Mirror`).

## 1. Architecture Overview

Every selectable building across both **OpenFreeMap Global 3D** (procedural extrusions) and external **3D Tiles providers** (such as **Re:Earth Buildings**) is normalized into a single `BuildingIntelligenceRecord` contract without fabricating missing attributes or mixing provider metadata.

- **Backend module:** `backend/app/geography/building_intelligence.py`
- **Backend schemas:** `backend/app/schemas/building_intelligence.py`
- **Backend routes:** `backend/app/api/v1/endpoints/geography.py` (under `/api/v1/geography/buildings/...`)
- **Frontend engine:** `frontend/src/geography/buildingIntelligence.ts`
- **Frontend types:** `frontend/src/types/buildingIntelligence.ts`
- **Inspector UI:** `frontend/src/components/geography/FeatureInspector.tsx`
- **Loaded-area Search UI:** `frontend/src/components/geography/BuildingSearch.tsx`

The architecture is **local-first**: PostgreSQL/PostGIS is optional. When PostGIS is not configured, backend intelligence endpoints serve normalized records and nearby-infrastructure calculations from bounded in-memory LRU caches (`256` entries).

## 2. Normalized Data Model

Each `BuildingIntelligenceRecord` contains:

- **Identity:** `building_id`, `id_scheme`, `id_is_stable`, `name`, `address`, `coordinates` (`[lon, lat]`), `building_type`, `building_subtype`.
- **Classification:** `residential`, `commercial`, `industrial`, `institutional`, `educational`, `healthcare`, `government`, `mixed_use`, `other`, or `unknown` — always paired with `classification_inferred` and `classification_evidence` (exact source tag).
- **Physical Details:** `height_m`, `floors`, `min_height_m`, `ground_elevation_m`, `footprint_area_m2`, `roof_shape`, `roof_material`, `roof_colour`.
- **Provenance & Raw Metadata:** `provider`, `source_attribution`, `source_identifiers`, `provenance` map per property, and preserved `raw_tags`.
- **Infrastructure Relations:** `nearby_infrastructure` array of real-geometry `roads`, `railways`, `bridges`, `water`, `facilities`, and `parks` within the search radius.

## 3. Stable Identifiers

Identifiers are extracted strictly from genuine source metadata in priority order:

1. `osm:<id>` — OpenStreetMap ID (from Overpass or explicit `osm_id` property).
2. `overture:<gers_id>` — Overture Maps GERS UUID (exposed by Re:Earth 3D Tiles).
3. `feature:<feature_id>` — Provider feature ID.
4. `openfreemap:<id>` — OpenFreeMap tile feature ID (stable per tile feature).
5. `session:<id>` — Temporary session identifier (`id_is_stable = false`), explicitly labeled when a provider exposes no stable ID.

## 4. Confidence Classifications

Every key property carries a `PropertyProvenance` object (`value`, `unit`, `source`, `status`, `note`):

| Status | Meaning | Examples |
|---|---|---|
| `VERIFIED` | Directly supported by explicit source metadata | Explicit OSM `height` tag, explicit `building:levels`, explicit `name` / `addr:*` / `roof:*` tags |
| `DERIVED` | Calculated from real geometry or inferred from explicit source tags | Planar shoelace footprint area from polygon ring, classification inferred from `class=hotel` or `building=hospital` |
| `ESTIMATED` | Estimated from incomplete metadata or unverified 3D Tiles attributes | OpenFreeMap `render_height`, Re:Earth 3D Tiles `height` (`height_method=explicit` noted as not independently surveyed), footprint-area fallback height, `floors` derived via `height ÷ 3.2 m`, EGM2008 `ground_elev` |
| `UNAVAILABLE` | No reliable source information available | Missing address, unmapped floors, untagged `building=yes` classification, missing footprint polygon |

## 5. Infrastructure Relationships

Using local equirectangular metric projection, distances are computed to actual `Point`, `LineString`, and `Polygon` geometries in the currently loaded area (`roads`, `railways`, `bridges`, `water`, `facilities`, `parks`).

- **`directly_connected`:** Assigned **only** when supported by explicit source evidence (matching `osm_id`, or building center inside a mapped `facilities`/`parks` polygon).
- **`nearby`:** Spatial proximity only. Proximity to a road is **never** presented as a verified physical road/driveway connection.

## 6. API Endpoints

All endpoints live under `/api/v1/geography/buildings`:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/buildings/inspect` | Normalize metadata from any provider and optionally compute nearby infrastructure (updates LRU cache). |
| `POST` | `/buildings/search` | Search buildings by name, ID, or classification within `loaded_area` (or optional PostGIS fallback when configured). |
| `POST` | `/buildings/nearby-infrastructure` | Compute LRU-cached exact distances & relationship types to nearby loaded infrastructure. |
| `GET` | `/buildings/{building_id}/intelligence` | Retrieve cached intelligence (or optional PostGIS record). |
| `GET` | `/buildings/{building_id}/provenance` | Retrieve focused provenance matrix, source identifiers, and raw tags. |

## 7. Provider Compatibility

- **OpenFreeMap Global 3D:** Exposes polygon footprints (`DERIVED` footprint area), procedural heights (`ESTIMATED`), tile IDs (`openfreemap:<id>`), and no semantic building tags for untagged footprints (`classification = unknown`, never guessed from massing heuristics). Clicking a search result flies directly to, highlights, and inspects the building.
- **Re:Earth Buildings (3D Tiles 1.1):** Picking reads strictly Re:Earth/Overture per-feature attributes (e.g., `gers_id`, `feature_id`, `name`, `class`, `subtype`, `height`, `height_method`, `ground_elev`, raw OSM tags). Nearby infrastructure is computed from the picked world coordinates against loaded independent overlay layers (`roads`, `railways`, `bridges`, `water`, `facilities`, `parks`). OpenFreeMap building metadata is never merged onto Re:Earth geometry.
- **Automatic fallback:** When paid API keys are unset, MIRROR automatically uses `OpenFreeMap Global 3D` with full Building Intelligence, search, and inspector support.

## 8. Search Scope & Known Limitations

- **Loaded-area scope:** Building search indexes **only the currently loaded viewport** (or persisted PostGIS records if configured) — it never claims to search the entire planet.
- **External 3D Tiles search:** Re:Earth 3D Tiles do not expose a global search index; when Re:Earth is active, the search bar explicitly notes that results come from the loaded OpenFreeMap metadata footprints and flies to their coordinates without confusing them with Re:Earth tiles.
- **Optional PostgreSQL/PostGIS:** Not installed on the local development machine; MIRROR runs fully via local-first JSON/LRU caches.
- **Vertical datum:** Re:Earth's `ground_elev` uses EGM2008 geoid elevation (e.g., `-16.02 m` in Manhattan vs. WGS84 ellipsoid).
