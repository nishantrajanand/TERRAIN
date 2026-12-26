"""Real AWS Terrarium DEM tile fetcher and bounded terrain-grid builder (Step 6.2).

Reuses the same AWS Terrain Tiles (Terrarium PNG) source as CesiumJS:
https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png

Honesty rules:
- Zoom z=12 gives ~29-38 m/px native WebMercator resolution (NOT street-level LiDAR!).
- Missing/failed tiles or out-of-range pixels stay None (NoData) — NEVER silently filled with 0.
- Local disk cache under data/cache/dem/ stores PNG bytes with timestamp to avoid repeat traffic.
"""

from __future__ import annotations

import hashlib
import logging
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from app.disaster.flood.hydrology import TerrainGrid, build_terrain_grid
from app.disaster.flood.png_decoder import PNGDecodeError, decode_png_rgb, terrarium_rgb_to_metres
from app.disaster.flood.schemas import FloodTerrainDiagnostics
from app.schemas.disaster import GeoBoundingBox

logger = logging.getLogger("mirror.disaster.flood.terrain")

TERRARIUM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
DEM_ZOOM = 12


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def latlon_to_tile_fxy(lat: float, lon: float, z: int) -> tuple[float, float]:
    n = 1 << z
    clamped = max(-85.0511, min(85.0511, lat))
    fx = ((lon + 180.0) / 360.0) * n
    rad = math.radians(clamped)
    fy = ((1.0 - math.asinh(math.tan(rad)) / math.pi) / 2.0) * n
    return fx, fy


def native_terrarium_resolution_m(lat: float, z: int = DEM_ZOOM) -> float:
    """Actual WebMercator ground resolution in metres/pixel at latitude `lat`."""
    return round(156543.03392 * max(0.05, math.cos(math.radians(lat))) / (1 << z), 1)


def compute_grid_dimensions(
    bbox: GeoBoundingBox, target_res_m: float, max_cells: int
) -> tuple[int, int, float]:
    """Compute bounded (rows, cols, effective_cell_size_m) respecting max_cells."""
    mean_lat = (bbox.south + bbox.north) * 0.5
    height_m = abs(bbox.north - bbox.south) * 111320.0
    width_m = abs(bbox.east - bbox.west) * 111320.0 * max(0.05, math.cos(math.radians(mean_lat)))
    res = max(20.0, target_res_m)
    rows = max(4, int(round(height_m / res)))
    cols = max(4, int(round(width_m / res)))
    if rows * cols > max_cells:
        scale = math.sqrt((rows * cols) / max_cells)
        rows = max(4, int(rows / scale))
        cols = max(4, int(cols / scale))
        res = max(height_m / rows, width_m / cols)
    return rows, cols, round(res, 1)


class TerrariumDEMFetcher:
    """Async Terrarium PNG fetcher with disk caching and explicit NoData preservation."""

    def __init__(
        self,
        cache_dir: str | Path | None = None,
        *,
        ttl_seconds: int = 86400 * 7,
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._cache_dir = Path(cache_dir) / "dem" if cache_dir else None
        self._ttl = ttl_seconds
        self._timeout = timeout_seconds
        self._transport = transport

    def _tile_path(self, z: int, x: int, y: int) -> Path | None:
        if self._cache_dir is None:
            return None
        digest = hashlib.sha256(f"{z}/{x}/{y}".encode("utf-8")).hexdigest()[:16]
        return self._cache_dir / f"z{z}_{x}_{y}_{digest}.png"

    async def _fetch_tile(
        self, client: httpx.AsyncClient, z: int, x: int, y: int
    ) -> tuple[int, int, int, bytearray] | None:
        path = self._tile_path(z, x, y)
        if path is not None and path.is_file():
            try:
                if (time.time() - path.stat().st_mtime) < self._ttl:
                    return decode_png_rgb(path.read_bytes())
            except (OSError, PNGDecodeError):
                pass

        url = TERRARIUM_URL.format(z=z, x=x, y=y)
        try:
            resp = await client.get(url)
            if resp.status_code != 200:
                logger.warning("Terrarium DEM returned HTTP %s for %s", resp.status_code, url)
                return None
            decoded = decode_png_rgb(resp.content)
            if path is not None:
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(resp.content)
                except OSError:
                    pass
            return decoded
        except (httpx.HTTPError, PNGDecodeError) as exc:
            logger.warning("Terrarium DEM fetch failed for %s: %s", url, exc)
            return None

    async def build_grid(
        self,
        bbox: GeoBoundingBox,
        *,
        target_res_m: float = 65.0,
        max_cells: int = 3600,
    ) -> tuple[TerrainGrid, FloodTerrainDiagnostics]:
        retrieved_at = _now_iso()
        rows, cols, eff_res_m = compute_grid_dimensions(bbox, target_res_m, max_cells)
        mean_lat = (bbox.south + bbox.north) * 0.5
        native_res_m = native_terrarium_resolution_m(mean_lat, DEM_ZOOM)

        fx_w, fy_n = latlon_to_tile_fxy(bbox.north, bbox.west, DEM_ZOOM)
        fx_e, fy_s = latlon_to_tile_fxy(bbox.south, bbox.east, DEM_ZOOM)
        max_idx = (1 << DEM_ZOOM) - 1
        x0, x1 = max(0, int(math.floor(fx_w))), min(max_idx, int(math.floor(fx_e)))
        y0, y1 = max(0, int(math.floor(fy_n))), min(max_idx, int(math.floor(fy_s)))

        tile_coords = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
        tiles: dict[tuple[int, int], tuple[int, int, int, bytearray]] = {}
        failed = 0

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout),
            headers={"User-Agent": "TERRAIN-DigitalTwin/0.6.2"},
            transport=self._transport,
        ) as client:
            for tx, ty in tile_coords:
                decoded = await self._fetch_tile(client, DEM_ZOOM, tx, ty)
                if decoded is not None:
                    tiles[(tx, ty)] = decoded
                else:
                    failed += 1

        def sample_latlon(lat: float, lon: float) -> float | None:
            fx, fy = latlon_to_tile_fxy(lat, lon, DEM_ZOOM)
            tx = int(math.floor(fx))
            ty = int(math.floor(fy))
            tile = tiles.get((tx, ty))
            if tile is None:
                return None
            tw, th, ch, buf = tile
            if ch < 3:
                return None
            px = (fx - tx) * (tw - 1)
            py = (fy - ty) * (th - 1)
            ix0 = max(0, min(tw - 2, int(math.floor(px))))
            iy0 = max(0, min(th - 2, int(math.floor(py))))
            dx = px - ix0
            dy = py - iy0
            vals: list[float | None] = []
            for ox, oy in ((0, 0), (1, 0), (0, 1), (1, 1)):
                idx = ((iy0 + oy) * tw + (ix0 + ox)) * ch
                vals.append(terrarium_rgb_to_metres(buf[idx], buf[idx + 1], buf[idx + 2]))
            if any(v is None for v in vals):
                return None
            v00, v10, v01, v11 = vals  # type: ignore[misc]
            top = v00 + (v10 - v00) * dx
            bot = v01 + (v11 - v01) * dx
            return round(top + (bot - top) * dy, 2)

        dlat = (bbox.north - bbox.south) / rows
        dlon = (bbox.east - bbox.west) / cols
        elevations: list[float | None] = []
        valid_elevs: list[float] = []
        for r in range(rows):
            lat = bbox.north - (r + 0.5) * dlat
            for c in range(cols):
                lon = bbox.west + (c + 0.5) * dlon
                val = sample_latlon(lat, lon)
                elevations.append(val)
                if val is not None:
                    valid_elevs.append(val)

        grid = build_terrain_grid(
            rows=rows,
            cols=cols,
            south=bbox.south,
            west=bbox.west,
            north=bbox.north,
            east=bbox.east,
            cell_size_m=eff_res_m,
            elevations=elevations,
        )

        total_cells = rows * cols
        valid_count = len(valid_elevs)
        missing_count = total_cells - valid_count
        coverage_pct = round((valid_count / total_cells) * 100.0, 1) if total_cells else 0.0
        cell_h_m = round(grid.cell_height_m, 2)
        cell_w_m = round(grid.cell_width_m, 2)
        cell_a_m2 = round(grid.cell_area_m2, 2)
        bbox_km2 = round(bbox.area_km2, 4)
        grid_km2 = round(grid.bbox_area_km2, 4)
        valid_km2 = round((valid_count * grid.cell_area_m2) / 1_000_000.0, 4)
        is_ds = min(grid.cell_height_m, grid.cell_width_m) > native_res_m
        warnings: list[str] = [
            f"Source AWS Terrarium z={DEM_ZOOM} native resolution is ~{native_res_m} m/pixel; "
            f"this scenario resamples onto a {cell_h_m}×{cell_w_m} m grid ({'downsampled' if is_ds else 'upsampled'}). "
            "NOT street-level LiDAR or bathymetry."
        ]
        if failed > 0:
            warnings.append(f"{failed}/{len(tile_coords)} DEM tile(s) failed to load; affected cells remain NoData (never filled with 0).")
        if missing_count > 0:
            warnings.append(f"{missing_count} terrain cell(s) have missing/invalid elevation.")

        diag = FloodTerrainDiagnostics(
            tile_zoom=DEM_ZOOM,
            native_resolution_m=native_res_m,
            source_dem_resolution_m=native_res_m,
            grid_resolution_m=round((grid.cell_height_m + grid.cell_width_m) * 0.5, 2),
            grid_cell_height_m=cell_h_m,
            grid_cell_width_m=cell_w_m,
            cell_area_m2=cell_a_m2,
            is_downsampled=is_ds,
            bbox_area_km2=bbox_km2,
            grid_footprint_km2=grid_km2,
            valid_terrain_area_km2=valid_km2,
            rows=rows,
            cols=cols,
            total_cells=total_cells,
            valid_cells=valid_count,
            missing_cells=missing_count,
            coverage_pct=coverage_pct,
            min_elevation_m=min(valid_elevs) if valid_elevs else None,
            max_elevation_m=max(valid_elevs) if valid_elevs else None,
            pits_filled=grid.pits_filled,
            tiles_requested=len(tile_coords),
            tiles_loaded=len(tiles),
            tiles_failed=failed,
            retrieved_at=retrieved_at,
            provenance="estimated" if valid_count > 0 else "unavailable",
            warnings=warnings,
        )
        return grid, diag
