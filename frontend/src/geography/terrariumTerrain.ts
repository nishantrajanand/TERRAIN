import type { CesiumModule } from "@/geography/layerBuilder";

const TERRARIUM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png";
const MAX_DEM_ZOOM = 12;
const GRID_SIZE = 33;
const MAX_CACHE_TILES = 200;
const MAX_CONCURRENT_DEM_FETCHES = 4;

export interface TerrariumTerrainHandle {
  provider: import("cesium").TerrainProvider;
  /** Fast synchronous height lookup (meters above sea level) from already-fetched DEM cache. */
  sampleCachedHeight(lat: number, lon: number): number;
  /** Ensure the DEM tile covering (lat, lon) is loaded and return height in meters. */
  sampleHeightAsync(lat: number, lon: number): Promise<number>;
}

function latLonToTileXY(lat: number, lon: number, z: number): { x: number; y: number; px: number; py: number } {
  const n = 1 << z;
  const clampedLat = Math.max(-85.0511, Math.min(85.0511, lat));
  const fx = ((lon + 180) / 360) * n;
  const latRad = (clampedLat * Math.PI) / 180;
  const fy = ((1 - Math.asinh(Math.tan(latRad)) / Math.PI) / 2) * n;
  const x = Math.max(0, Math.min(n - 1, Math.floor(fx)));
  const y = Math.max(0, Math.min(n - 1, Math.floor(fy)));
  return { x, y, px: fx - x, py: fy - y };
}

/**
 * Keyless global 3D elevation provider backed by AWS Terrain Tiles (Terrarium PNG).
 * Uses Cesium 1.124's native CustomHeightmapTerrainProvider with WebMercatorTilingScheme.
 * Attribution required: Mapzen / Tilezen, USGS, SRTM, ASTER, AWS Open Data.
 */
export function createTerrariumTerrainProvider(Cesium: CesiumModule): TerrariumTerrainHandle {
  const gridCache = new Map<string, Float32Array>();
  const rawCanvasCache = new Map<string, Float32Array>(); // 256x256 decoded heights for fast point sampling
  const inflight = new Map<string, Promise<Float32Array | null>>();
  let activeDemFetches = 0;
  const demWaiters: (() => void)[] = [];

  const acquireDemSlot = async () => {
    if (activeDemFetches < MAX_CONCURRENT_DEM_FETCHES) {
      activeDemFetches += 1;
      return;
    }
    await new Promise<void>((resolve) => demWaiters.push(resolve));
    activeDemFetches += 1;
  };

  const releaseDemSlot = () => {
    activeDemFetches = Math.max(0, activeDemFetches - 1);
    const next = demWaiters.shift();
    if (next) next();
  };

  const touchLRU = (map: Map<string, Float32Array>, key: string, val: Float32Array) => {
    if (map.has(key)) map.delete(key);
    map.set(key, val);
    while (map.size > MAX_CACHE_TILES) {
      const oldest = map.keys().next().value;
      if (oldest === undefined) break;
      map.delete(oldest);
    }
  };

  async function fetchTileGrid(x: number, y: number, z: number): Promise<Float32Array | null> {
    const key = `${z}/${x}/${y}`;
    const hit = gridCache.get(key);
    if (hit) return hit;

    const existing = inflight.get(key);
    if (existing) return existing;

    const promise = (async (): Promise<Float32Array | null> => {
      await acquireDemSlot();
      try {
        const url = TERRARIUM_URL.replace("{z}", String(z))
          .replace("{x}", String(x))
          .replace("{y}", String(y));
        const res = await fetch(url, { mode: "cors" });
        if (!res.ok) return null;
        const blob = await res.blob();
        const bitmap = await createImageBitmap(blob);

        const canvas = document.createElement("canvas");
        canvas.width = GRID_SIZE;
        canvas.height = GRID_SIZE;
        const ctx = canvas.getContext("2d", { willReadFrequently: true });
        if (!ctx) {
          bitmap.close();
          return null;
        }
        ctx.drawImage(bitmap, 0, 0, GRID_SIZE, GRID_SIZE);
        bitmap.close();

        const img = ctx.getImageData(0, 0, GRID_SIZE, GRID_SIZE).data;
        const heights = new Float32Array(GRID_SIZE * GRID_SIZE);
        for (let i = 0; i < heights.length; i++) {
          const r = img[i * 4];
          const g = img[i * 4 + 1];
          const b = img[i * 4 + 2];
          // Terrarium formula: (R * 256 + G + B / 256) - 32768
          const h = r * 256 + g + b / 256 - 32768;
          heights[i] = Number.isFinite(h) && h > -500 && h < 9000 ? h : 0;
        }
        touchLRU(gridCache, key, heights);
        touchLRU(rawCanvasCache, key, heights);
        return heights;
      } catch {
        return null;
      } finally {
        releaseDemSlot();
        inflight.delete(key);
      }
    })();

    inflight.set(key, promise);
    return promise;
  }

  function bilinearSample(grid: Float32Array, px: number, py: number): number {
    const gx = Math.max(0, Math.min(GRID_SIZE - 1.001, px * (GRID_SIZE - 1)));
    const gy = Math.max(0, Math.min(GRID_SIZE - 1.001, py * (GRID_SIZE - 1)));
    const x0 = Math.floor(gx);
    const y0 = Math.floor(gy);
    const dx = gx - x0;
    const dy = gy - y0;
    const i00 = grid[y0 * GRID_SIZE + x0];
    const i10 = grid[y0 * GRID_SIZE + (x0 + 1)];
    const i01 = grid[(y0 + 1) * GRID_SIZE + x0];
    const i11 = grid[(y0 + 1) * GRID_SIZE + (x0 + 1)];
    const top = i00 + (i10 - i00) * dx;
    const bot = i01 + (i11 - i01) * dx;
    return top + (bot - top) * dy;
  }

  function sampleCachedHeight(lat: number, lon: number): number {
    for (const z of [MAX_DEM_ZOOM, 10, 8, 6]) {
      const { x, y, px, py } = latLonToTileXY(lat, lon, z);
      const grid = rawCanvasCache.get(`${z}/${x}/${y}`);
      if (grid) return bilinearSample(grid, px, py);
    }
    return 0;
  }

  async function sampleHeightAsync(lat: number, lon: number): Promise<number> {
    const { x, y, px, py } = latLonToTileXY(lat, lon, MAX_DEM_ZOOM);
    const grid = await fetchTileGrid(x, y, MAX_DEM_ZOOM);
    return grid ? bilinearSample(grid, px, py) : 0;
  }

  async function fetchUpsampledFromMaxZoom(
    x: number,
    y: number,
    level: number,
  ): Promise<Float32Array> {
    const scale = 1 << (level - MAX_DEM_ZOOM);
    const parentX = Math.floor(x / scale);
    const parentY = Math.floor(y / scale);
    const parent = await fetchTileGrid(parentX, parentY, MAX_DEM_ZOOM);
    const out = new Float32Array(GRID_SIZE * GRID_SIZE);
    if (!parent) return out;
    const subX0 = (x - parentX * scale) / scale;
    const subY0 = (y - parentY * scale) / scale;
    const subSpan = 1 / scale;
    for (let row = 0; row < GRID_SIZE; row++) {
      const py = subY0 + (row / (GRID_SIZE - 1)) * subSpan;
      for (let col = 0; col < GRID_SIZE; col++) {
        const px = subX0 + (col / (GRID_SIZE - 1)) * subSpan;
        out[row * GRID_SIZE + col] = bilinearSample(parent, px, py);
      }
    }
    return out;
  }

  const provider = new Cesium.CustomHeightmapTerrainProvider({
    width: GRID_SIZE,
    height: GRID_SIZE,
    tilingScheme: new Cesium.WebMercatorTilingScheme(),
    credit: new Cesium.Credit("Terrain: AWS Open Data / Mapzen Terrarium (SRTM, USGS, ASTER)"),
    callback: (x: number, y: number, level: number) => {
      if (level === 0) {
        return new Float32Array(GRID_SIZE * GRID_SIZE);
      }
      if (level > MAX_DEM_ZOOM) {
        // Upsample from cached z=12 parent so Cesium refines Esri/OSM imagery all the way to z=19!
        if (level > 19) {
          return undefined;
        }
        return fetchUpsampledFromMaxZoom(x, y, level);
      }
      return fetchTileGrid(x, y, level).then((res) => res ?? new Float32Array(GRID_SIZE * GRID_SIZE));
    },
  });

  return { provider, sampleCachedHeight, sampleHeightAsync };
}
