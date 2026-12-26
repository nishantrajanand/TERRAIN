import { fetchGlobalTile } from "@/services/geographyService";
import type { AreaDataResponse, BuildingFeature, VectorFeature } from "@/types/geography";

export interface TileCoord {
  z: number;
  x: number;
  y: number;
  key: string;
}

export interface TileStreamResult {
  merged: AreaDataResponse | null;
  loadedTiles: number;
  failedTiles: number;
  activeTileKeys: string[];
  lastError: string | null;
  receivedBuildings: number;
  uniqueBuildings: number;
  retainedBuildings: number;
  cappedBuildings: number;
  coverageStatus:
    | "procedural_buildings"
    | "terrain_and_imagery_only"
    | "unavailable";
}

export const GLOBAL_TILE_ZOOM = 14;
const MAX_CONCURRENT_FETCHES = 4;
const MAX_CACHED_TILES = 28;

export function latLonToSlippy(lat: number, lon: number, z = GLOBAL_TILE_ZOOM): TileCoord {
  const n = 1 << z;
  const clampedLat = Math.max(-85.0511, Math.min(85.0511, lat));
  const x = Math.max(0, Math.min(n - 1, Math.floor(((lon + 180) / 360) * n)));
  const latRad = (clampedLat * Math.PI) / 180;
  const y = Math.max(
    0,
    Math.min(n - 1, Math.floor(((1 - Math.asinh(Math.tan(latRad)) / Math.PI) / 2) * n)),
  );
  return { z, x, y, key: `${z}/${x}/${y}` };
}

/**
 * Compute prioritized slippy tile grid covering the active viewport pivot.
 * Returns [] when camera is zoomed out to global/regional altitude (> 4500 m).
 */
export function getViewportTiles(lat: number, lon: number, rangeM: number): TileCoord[] {
  if (rangeM > 4500) {
    return [];
  }
  const center = latLonToSlippy(lat, lon, GLOBAL_TILE_ZOOM);
  const n = 1 << GLOBAL_TILE_ZOOM;
  // 1-tile ring at street/block (< 950 m) or 3x3 (radius 1) at city overview (covers ~15-45 km²!)
  const radius = rangeM < 420 ? 1 : 1;
  const coords: { dist: number; tile: TileCoord }[] = [];
  for (let dy = -radius; dy <= radius; dy++) {
    for (let dx = -radius; dx <= radius; dx++) {
      const tx = (center.x + dx + n) % n;
      const ty = center.y + dy;
      if (ty < 0 || ty >= n) continue;
      coords.push({
        dist: dx * dx + dy * dy,
        tile: { z: GLOBAL_TILE_ZOOM, x: tx, y: ty, key: `${GLOBAL_TILE_ZOOM}/${tx}/${ty}` },
      });
    }
  }
  coords.sort((a, b) => a.dist - b.dist);
  return coords.map((c) => c.tile);
}

/**
 * Location-independent viewport tile streaming manager with LRU caching,
 * AbortController cancellation, concurrency limiting, and stale-generation protection.
 */
export class GlobalTileStreamer {
  private readonly cache = new Map<string, AreaDataResponse>();
  private activeControllers = new Map<string, AbortController>();
  private generation = 0;

  private touchLRU(key: string, data: AreaDataResponse): void {
    if (this.cache.has(key)) this.cache.delete(key);
    this.cache.set(key, data);
    while (this.cache.size > MAX_CACHED_TILES) {
      const oldest = this.cache.keys().next().value;
      if (oldest === undefined) break;
      this.cache.delete(oldest);
    }
  }

  public cancelAll(): void {
    this.generation += 1;
    for (const ctrl of this.activeControllers.values()) {
      ctrl.abort();
    }
    this.activeControllers.clear();
  }

  public clearCache(): void {
    this.cancelAll();
    this.cache.clear();
  }

  public getCachedTileCount(): number {
    return this.cache.size;
  }

  public async syncViewport(
    lat: number,
    lon: number,
    rangeM: number,
    maxBuildingsPerTile: number,
    onProgress?: (partial: TileStreamResult) => void,
  ): Promise<TileStreamResult | null> {
    const tiles = getViewportTiles(lat, lon, rangeM);
    if (tiles.length === 0) {
      this.cancelAll();
      return {
        merged: null,
        loadedTiles: 0,
        failedTiles: 0,
        activeTileKeys: [],
        lastError: null,
        receivedBuildings: 0,
        uniqueBuildings: 0,
        retainedBuildings: 0,
        cappedBuildings: 0,
        coverageStatus: "terrain_and_imagery_only",
      };
    }

    const wantedKeys = new Set(tiles.map((t) => t.key));
    // Cancel in-flight tiles that moved outside the viewport.
    for (const [k, ctrl] of this.activeControllers.entries()) {
      if (!wantedKeys.has(k)) {
        ctrl.abort();
        this.activeControllers.delete(k);
      }
    }

    const myGen = ++this.generation;
    const missing = tiles.filter((t) => !this.cache.has(t.key));
    let failedTiles = 0;
    let lastError: string | null = null;

    // Emit cached tiles immediately so panning back or zooming feels instant!
    const buildMerged = (): TileStreamResult => {
      const activeData = tiles
        .map((t) => this.cache.get(t.key))
        .filter((d): d is AreaDataResponse => Boolean(d));
      if (activeData.length === 0) {
        return {
          merged: null,
          loadedTiles: 0,
          failedTiles,
          activeTileKeys: [],
          lastError,
          receivedBuildings: 0,
          uniqueBuildings: 0,
          retainedBuildings: 0,
          cappedBuildings: 0,
          coverageStatus: failedTiles > 0 ? "unavailable" : "terrain_and_imagery_only",
        };
      }

      const bldgs: BuildingFeature[] = [];
      const seenB = new Set<string>();
      const roads: VectorFeature[] = [];
      const railways: VectorFeature[] = [];
      const bridges: VectorFeature[] = [];
      const tunnels: VectorFeature[] = [];
      const parks: VectorFeature[] = [];
      const water: VectorFeature[] = [];
      const bCats: Record<string, number> = {};
      const iCats: Record<string, number> = {};
      let south = 90,
        west = 180,
        north = -90,
        east = -180;
      let totalArea = 0;
      let anyLive = false;
      let receivedBuildings = 0;

      // Prioritize center tile first so cap keeps nearest buildings intact.
      for (const td of activeData) {
        south = Math.min(south, td.bbox.south);
        west = Math.min(west, td.bbox.west);
        north = Math.max(north, td.bbox.north);
        east = Math.max(east, td.bbox.east);
        totalArea += td.area_km2;
        if (td.data_origin === "live") anyLive = true;
        receivedBuildings += td.buildings.length;

        for (const b of td.buildings) {
          if (seenB.has(b.id)) continue;
          seenB.add(b.id);
          if (bldgs.length >= 8000) continue;
          bldgs.push(b);
          bCats[b.category] = (bCats[b.category] ?? 0) + 1;
        }
        if (roads.length < 3600) roads.push(...td.roads);
        if (railways.length < 600) railways.push(...td.railways);
        if (bridges.length < 600) bridges.push(...td.bridges);
        if (tunnels.length < 300) tunnels.push(...td.tunnels);
        if (parks.length < 300) parks.push(...td.parks);
        if (water.length < 320) water.push(...td.water);
        for (const [k, v] of Object.entries(td.infrastructure_category_counts ?? {})) {
          iCats[k] = (iCats[k] ?? 0) + v;
        }
      }

      const first = activeData[0];
      const merged: AreaDataResponse = {
        bbox: { south, west, north, east },
        area_km2: Number(totalArea.toFixed(2)),
        provider: "openfreemap",
        provider_endpoint: first.provider_endpoint,
        data_origin: anyLive ? "live" : "cache",
        cached: !anyLive,
        truncated: bldgs.length >= 8000,
        last_fetched_at: first.last_fetched_at,
        buildings: bldgs,
        roads,
        railways,
        bridges,
        tunnels,
        parks,
        water,
        facilities: [],
        layers: [
          { id: "buildings", label: "Buildings", available: bldgs.length > 0, feature_count: bldgs.length, quality: "estimated", source: "OpenFreeMap (OpenMapTiles)", attribution: first.attribution, note: null },
          { id: "roads", label: "Roads", available: roads.length > 0, feature_count: roads.length, quality: "real", source: "OpenFreeMap (OpenMapTiles)", attribution: first.attribution, note: null },
          { id: "railways", label: "Railways", available: railways.length > 0, feature_count: railways.length, quality: "real", source: "OpenFreeMap (OpenMapTiles)", attribution: first.attribution, note: null },
          { id: "bridges", label: "Bridges", available: bridges.length > 0, feature_count: bridges.length, quality: "real", source: "OpenFreeMap (OpenMapTiles)", attribution: first.attribution, note: null },
          { id: "tunnels", label: "Tunnels", available: tunnels.length > 0, feature_count: tunnels.length, quality: "real", source: "OpenFreeMap (OpenMapTiles)", attribution: first.attribution, note: null },
          { id: "parks", label: "Parks & Green", available: parks.length > 0, feature_count: parks.length, quality: "real", source: "OpenFreeMap (OpenMapTiles)", attribution: first.attribution, note: null },
          { id: "water", label: "Water Bodies", available: water.length > 0, feature_count: water.length, quality: "real", source: "OpenFreeMap (OpenMapTiles)", attribution: first.attribution, note: null },
        ],
        building_category_counts: bCats,
        infrastructure_category_counts: iCats,
        warnings: [],
        database_sync: null,
        attribution: first.attribution,
      };

      const uniqueBuildings = seenB.size;
      const cappedBuildings = Math.max(0, uniqueBuildings - bldgs.length);

      return {
        merged,
        loadedTiles: activeData.length,
        failedTiles,
        activeTileKeys: tiles.filter((t) => this.cache.has(t.key)).map((t) => t.key),
        lastError,
        receivedBuildings,
        uniqueBuildings,
        retainedBuildings: bldgs.length,
        cappedBuildings,
        coverageStatus: bldgs.length > 0 ? "procedural_buildings" : "terrain_and_imagery_only",
      };
    };

    if (onProgress && tiles.some((t) => this.cache.has(t.key))) {
      onProgress(buildMerged());
    }

    // Fetch missing tiles with bounded concurrency (max 4 parallel).
    let cursor = 0;
    const worker = async () => {
      while (cursor < missing.length) {
        if (this.generation !== myGen) return;
        const tile = missing[cursor++];
        const ctrl = new AbortController();
        this.activeControllers.set(tile.key, ctrl);
        try {
          const data = await fetchGlobalTile(tile.z, tile.x, tile.y, {
            signal: ctrl.signal,
            maxBuildings: maxBuildingsPerTile,
          });
          if (this.generation !== myGen || ctrl.signal.aborted) return;
          this.touchLRU(tile.key, data);
        } catch (err) {
          if (ctrl.signal.aborted || this.generation !== myGen) return;
          failedTiles += 1;
          lastError = err instanceof Error ? err.message : `Failed tile ${tile.key}`;
        } finally {
          this.activeControllers.delete(tile.key);
        }
      }
    };

    const workers = Array.from(
      { length: Math.min(MAX_CONCURRENT_FETCHES, missing.length) },
      () => worker(),
    );
    await Promise.all(workers);

    if (this.generation !== myGen) return null; // Stale viewport request discarded!
    return buildMerged();
  }
}
