# MIRROR — Map Data Sources, Licenses & Usage Restrictions

This document summarizes every 3D, terrain, imagery, vector, and geocoding provider integrated into MIRROR, including licenses, attribution requirements, usage/caching restrictions, and availability limits.

---

## 1. Provider Priority Chain (Free-First)

MIRROR never requires paid APIs or automatic billing activation. It automatically selects the best available configured provider for every viewport:

1. **Google Photorealistic 3D Tiles** (`google_3d_tiles`) — Optional; requires `VITE_GOOGLE_3D_TILES_ENABLED=true` and `VITE_GOOGLE_MAPS_API_KEY` (or `VITE_CESIUM_ION_TOKEN`).
2. **Custom Cesium 3D Tiles** (`custom_3d_tiles`) — Optional; requires `VITE_CUSTOM_3D_TILES_URL`.
3. **Cesium OSM Buildings** (`cesium_osm_buildings`) — Optional; requires `VITE_CESIUM_ION_TOKEN` (free Community tier).
4. **OpenFreeMap Global 3D** (`osm_extrusion`) — **Default completely-free keyless winner** (`z=14` global OpenMapTiles vector tiles with procedural glazed facades, setbacks, roof caps, Feature Inspector, and shadows).
5. **Re:Earth Buildings** (`reearth_buildings`) — Selectable free keyless `3D Tiles 1.1` stream (`https://buildings.reearth.land/tileset.json`, Overture Maps + OSM).
6. **Local GLB / glTF Model** (`local_gltf`) — Optional local site asset (`VITE_LOCAL_GLTF_MODEL_URL`).

When any external 3D Tiles provider (`google_3d_tiles`, `custom_3d_tiles`, `cesium_osm_buildings`, or `reearth_buildings`) is active, MIRROR automatically hides procedural building extrusions to prevent duplicate geometry and overlapping roofs while retaining independent vector overlays (roads, railways, bridges, water, parks).

---

## 2. Complete Provider License, Attribution & Restriction Matrix

| Provider | License | Required Attribution | Usage Restrictions | Disk Caching Allowed? | Known Availability Limits |
|---|---|---|---|---|---|
| **OpenFreeMap** (`tiles.openfreemap.org`) | ODbL v1.0 | `© OpenStreetMap contributors · OpenFreeMap / OpenMapTiles` | Free, no API key, no request limit; commercial use permitted | **Yes** (`data/cache/mvt/`) — ODbL open data | `render_height` merges OSM `height` + `levels` (labeled `estimated`); omits building names/addresses |
| **Re:Earth Buildings** (`buildings.reearth.land/tileset.json`) | ODbL v1.0 (OSM + Overture Maps) | `Re:Earth Buildings — Buildings © OpenStreetMap contributors, Overture Maps Foundation (ODbL)` | Free keyless Cloudflare edge worker; respect fair community use | **No** — streamed in memory only (`cacheBytes`) | Untextured matte geometry; rare transient tile 4xx/5xx; `terrain.reearth.land/layer.json` returned HTTP 404 |
| **AWS Terrain Tiles** (`elevation-tiles-prod/terrarium`) | AWS Open Data / Mapzen permissive | `Mapzen / Tilezen, USGS, SRTM, ASTER` | Free, no key, commercial use permitted | **Memory LRU only** (up to 200 tiles) | Native resolution up to `z=12` (upsampled smoothly to `z=16` for imagery refinement) |
| **Esri World Imagery** (`server.arcgisonline.com`) | Esri Master License / ArcGIS Terms | `Tiles © Esri — Esri, Maxar, Earthstar Geographics, GIS User Community` | Non-abusive interactive viewing; check terms before large-scale commercial redistribution | **No** — streamed in browser memory only | Satellite freshness & resolution vary by region; cloud cover in some rural tiles |
| **OpenStreetMap Raster** (`tile.openstreetmap.org`) | ODbL v1.0 / OSMF Tile Policy | `© OpenStreetMap contributors` | Light/fair usage only; no heavy scraping or bulk downloads | **Browser HTTP cache only** | Not intended for high-volume production traffic |
| **Overpass API** (`overpass.*`) | ODbL v1.0 | `© OpenStreetMap contributors (Overpass API)` | Strict public rate limits; small bbox queries only | **Yes** (`data/cache/osm/`) | Public mirrors frequently return HTTP 502 / `Unix_Socket::7` at peak load |
| **Nominatim** (`nominatim.openstreetmap.org`) | ODbL v1.0 / Nominatim Policy | `© OpenStreetMap contributors` | Max 1 req/sec, valid `User-Agent`, debounce & cache required | **Yes** (`data/cache/geocode/`) | Strict throttling on rapid uncached queries |
| **Cesium OSM Buildings** (ion) | ODbL + Cesium ion Terms | `© OpenStreetMap contributors / Cesium ion` | Free Community tier: **15 GB/month streaming**, 10 GB storage, **non-commercial / personal / unfunded edu only** | **No** — streamed in memory only | Requires account token; commercial use requires paid plan |
| **Google Photorealistic 3D Tiles** | Google Maps Platform ToS | **Google Maps logo + dynamic copyright text** (`showCreditsOnScreen: true`) | Billing-enabled GCP project; HTTP-referrer + Map Tiles API restriction; quota-based | **No** — strictly forbidden outside permitted terms | Coverage varies (2,500+ cities); not available in all rural/mountainous areas |

---

## 3. Google Photorealistic 3D Tiles Setup (Optional)

Official docs: <https://developers.google.com/maps/documentation/tile/3d-tiles>
Policies: <https://developers.google.com/maps/documentation/tile/policies>

```env
VITE_GOOGLE_3D_TILES_ENABLED=true
VITE_GOOGLE_MAPS_API_KEY=your_restricted_api_key
```

1. Enable **Map Tiles API** on a billing-enabled Google Cloud project.
2. Restrict the key by **HTTP referrer** (`http://localhost:5173/*`, `http://127.0.0.1:5173/*`, production origin) and restrict API scope strictly to **Map Tiles API**.
3. Never commit `.env` or expose unrestricted keys.
4. Keep the Cesium/Google attribution container permanently visible on screen.

---

## 4. Re:Earth Buildings Diagnostics Notes

- `totalMemoryUsageInBytes` is polled live during `tileLoad`, `allTilesLoaded`, and camera movement; when a provider reports `0` or does not expose memory usage, Diagnostics honestly displays **`Unavailable`**.
- Individual building picking is wired via `Cesium.Cesium3DTileFeature` (`getPropertyIds()` / `getProperty()`). Only actual returned attributes are shown in `FeatureInspector` — missing names, heights, and addresses are never fabricated.
