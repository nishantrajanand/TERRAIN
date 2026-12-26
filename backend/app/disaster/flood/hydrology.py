"""Pure-Python CPU-first D8 terrain routing and flood screening algorithms (Step 6.2).

Transparent engineering screening model:
1. Optional 1-pass single-cell pit filling (reports exact pit count).
2. Slope magnitude (degrees) via finite differences.
3. D8 steepest-descent flow direction (-1 for sinks/boundaries/NoData).
4. Topological-order D8 flow accumulation (contributing upstream cells).
5. Pluvial fixed-timestep surface-water accumulation with simplified infiltration & sink ponding.
6. Water-level inundation depth = max(0, water_level_m - elev_m) on valid cells only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.disaster.flood.schemas import DepthCategory, FloodFlowVector

# 8-neighbor D8 offsets: (drow, dcol, distance_factor)
D8_NEIGHBORS: tuple[tuple[int, int, float], ...] = (
    (0, 1, 1.0),
    (1, 1, math.sqrt(2.0)),
    (1, 0, 1.0),
    (1, -1, math.sqrt(2.0)),
    (0, -1, 1.0),
    (-1, -1, math.sqrt(2.0)),
    (-1, 0, 1.0),
    (-1, 1, math.sqrt(2.0)),
)


def classify_depth(depth_m: float) -> DepthCategory:
    if depth_m < 0.05:
        return "none"
    if depth_m < 0.15:
        return "shallow"
    if depth_m < 0.50:
        return "moderate"
    if depth_m < 1.50:
        return "significant"
    return "deep"


@dataclass
class TerrainGrid:
    rows: int
    cols: int
    south: float
    west: float
    north: float
    east: float
    cell_size_m: float  # mean spacing (kept for convenience)
    elevations: list[float | None]  # row-major, None = NoData
    conditioned: list[float | None]
    pits_filled: int
    flow_dir: list[int]  # 0..7 index into D8_NEIGHBORS, or -1 (sink/NoData)
    slope_deg: list[float]
    flow_acc: list[int]
    cell_height_m: float = 0.0
    cell_width_m: float = 0.0

    def __post_init__(self) -> None:
        if self.cell_height_m <= 0.0 or self.cell_width_m <= 0.0:
            mean_lat = (self.south + self.north) * 0.5
            self.cell_height_m = abs(self.north - self.south) * 111320.0 / max(1, self.rows)
            self.cell_width_m = (
                abs(self.east - self.west)
                * 111320.0
                * max(0.05, math.cos(math.radians(mean_lat)))
                / max(1, self.cols)
            )

    @property
    def cell_area_m2(self) -> float:
        return self.cell_height_m * self.cell_width_m

    @property
    def bbox_area_km2(self) -> float:
        return (self.rows * self.cols * self.cell_area_m2) / 1_000_000.0

    def cell_bounds(self, r: int, c: int) -> tuple[float, float, float, float]:
        dlat = (self.north - self.south) / self.rows
        dlon = (self.east - self.west) / self.cols
        # Row 0 is northernmost row (matches raster convention)
        n = self.north - r * dlat
        s = n - dlat
        w = self.west + c * dlon
        e = w + dlon
        return s, w, n, e

    def cell_center(self, r: int, c: int) -> tuple[float, float]:
        s, w, n, e = self.cell_bounds(r, c)
        return (s + n) * 0.5, (w + e) * 0.5

    def latlon_to_rc(self, lat: float, lon: float) -> tuple[int, int] | None:
        if not (self.south <= lat <= self.north and self.west <= lon <= self.east):
            return None
        r = int(((self.north - lat) / (self.north - self.south)) * self.rows)
        c = int(((lon - self.west) / (self.east - self.west)) * self.cols)
        r = max(0, min(self.rows - 1, r))
        c = max(0, min(self.cols - 1, c))
        return r, c


def condition_single_cell_pits(
    elev: list[float | None], rows: int, cols: int
) -> tuple[list[float | None], int]:
    """Raise isolated 1-cell noise pits slightly below lowest valid neighbor."""
    out = list(elev)
    filled = 0
    for r in range(1, rows - 1):
        for c in range(1, cols - 1):
            idx = r * cols + c
            h = elev[idx]
            if h is None:
                continue
            neighbor_vals: list[float] = []
            for dr, dc, _ in D8_NEIGHBORS:
                nh = elev[(r + dr) * cols + (c + dc)]
                if nh is not None:
                    neighbor_vals.append(nh)
            if not neighbor_vals:
                continue
            min_n = min(neighbor_vals)
            # Only fill tiny noise pits (<= 1.0 m) so genuine basins/valleys stay intact!
            if h < min_n and (min_n - h) <= 1.0:
                out[idx] = min_n
                filled += 1
    return out, filled


def compute_d8_and_accumulation(
    conditioned: list[float | None],
    rows: int,
    cols: int,
    cell_height_m: float,
    cell_width_m: float,
) -> tuple[list[int], list[float], list[int]]:
    """Compute acyclic D8 flow direction (strict drop > 0), slope (deg), and upstream cell count."""
    n = rows * cols
    flow_dir = [-1] * n
    slope_deg = [0.0] * n
    flow_acc = [1 if h is not None else 0 for h in conditioned]

    valid_indices: list[tuple[float, int]] = []
    for r in range(rows):
        for c in range(cols):
            idx = r * cols + c
            h = conditioned[idx]
            if h is None:
                continue
            valid_indices.append((h, idx))
            best_drop = 0.0
            best_dir = -1
            for d_i, (dr, dc, _dfac) in enumerate(D8_NEIGHBORS):
                nr, nc = r + dr, c + dc
                if 0 <= nr < rows and 0 <= nc < cols:
                    nh = conditioned[nr * cols + nc]
                    if nh is None:
                        continue
                    dist_m = math.hypot(dr * cell_height_m, dc * cell_width_m)
                    drop = (h - nh) / dist_m if dist_m > 0.0 else 0.0
                    if drop > best_drop:
                        best_drop = drop
                        best_dir = d_i
            flow_dir[idx] = best_dir
            if best_drop > 0.0:
                slope_deg[idx] = round(math.degrees(math.atan(best_drop)), 2)

    # Strict drop > 0 guarantees a DAG (no cycles). Descending elevation sort is a valid topological order.
    valid_indices.sort(key=lambda item: item[0], reverse=True)
    for _, idx in valid_indices:
        d_i = flow_dir[idx]
        if d_i < 0:
            continue
        r, c = divmod(idx, cols)
        dr, dc, _ = D8_NEIGHBORS[d_i]
        nr, nc = r + dr, c + dc
        n_idx = nr * cols + nc
        if 0 <= nr < rows and 0 <= nc < cols and conditioned[n_idx] is not None:
            flow_acc[n_idx] += flow_acc[idx]

    return flow_dir, slope_deg, flow_acc


def build_terrain_grid(
    *,
    rows: int,
    cols: int,
    south: float,
    west: float,
    north: float,
    east: float,
    cell_size_m: float,
    elevations: list[float | None],
    cell_height_m: float | None = None,
    cell_width_m: float | None = None,
) -> TerrainGrid:
    mean_lat = (south + north) * 0.5
    ch = cell_height_m if cell_height_m is not None else abs(north - south) * 111320.0 / max(1, rows)
    cw = (
        cell_width_m
        if cell_width_m is not None
        else abs(east - west) * 111320.0 * max(0.05, math.cos(math.radians(mean_lat))) / max(1, cols)
    )
    eff_mean = (ch + cw) * 0.5
    conditioned, pits = condition_single_cell_pits(elevations, rows, cols)
    flow_dir, slope_deg, flow_acc = compute_d8_and_accumulation(conditioned, rows, cols, ch, cw)
    return TerrainGrid(
        rows=rows,
        cols=cols,
        south=south,
        west=west,
        north=north,
        east=east,
        cell_size_m=eff_mean,
        cell_height_m=ch,
        cell_width_m=cw,
        elevations=elevations,
        conditioned=conditioned,
        pits_filled=pits,
        flow_dir=flow_dir,
        slope_deg=slope_deg,
        flow_acc=flow_acc,
    )


@dataclass
class PluvialStepDelta:
    depths: list[float]
    rain_depth_m: float
    rain_volume_m3: float
    infiltration_depth_m: float
    infiltration_volume_m3: float
    boundary_outflow_m3: float
    clamped_overflow_m3: float


def step_pluvial_depths_tracked(
    grid: TerrainGrid,
    depths: list[float],
    *,
    sim_time_s: float,
    time_step_s: float,
    rainfall_intensity_mm_hr: float,
    rainfall_duration_min: float,
    infiltration_mm_hr: float,
) -> PluvialStepDelta:
    """Mass-conservative fixed-timestep D8 screening update (full float64 precision).

    Explicitly accounts for:
    - Partial final rainfall overlap: min(sim_time + dt, rain_dur) - sim_time
    - Exact gross rainfall input volume across valid (non-NoData) cells
    - Exact infiltration loss volume (bounded by available surface water so never creates negative water)
    - Exact boundary outflow volume across domain edges
    - Any depth clamping overflow (never silently discarded)
    """
    n = grid.rows * grid.cols
    cell_area = grid.cell_area_m2
    next_d = [float(x) for x in depths]

    rain_dur_s = max(0.0, rainfall_duration_min * 60.0)
    rain_overlap_s = max(0.0, min(sim_time_s + time_step_s, rain_dur_s) - sim_time_s)
    dry_overlap_s = max(0.0, time_step_s - rain_overlap_s)

    # Unit conversion: mm/hr -> m/s = rate / (3600 * 1000)
    rain_m_per_s = max(0.0, rainfall_intensity_mm_hr) / 3_600_000.0
    infil_m_per_s = max(0.0, infiltration_mm_hr) / 3_600_000.0

    gross_rain_m = rain_m_per_s * rain_overlap_s
    pot_infil_during_rain_m = infil_m_per_s * rain_overlap_s
    pot_infil_after_rain_m = infil_m_per_s * dry_overlap_s * 0.5
    pot_infil_total_m = pot_infil_during_rain_m + pot_infil_after_rain_m

    rain_vol_m3 = 0.0
    infil_vol_m3 = 0.0
    outflow_m3 = 0.0
    clamped_m3 = 0.0

    for i in range(n):
        if grid.elevations[i] is None:
            next_d[i] = 0.0
            continue
        if gross_rain_m > 0.0:
            next_d[i] += gross_rain_m
            rain_vol_m3 += gross_rain_m * cell_area
        if pot_infil_total_m > 0.0:
            actual_loss = min(next_d[i], pot_infil_total_m)
            next_d[i] -= actual_loss
            infil_vol_m3 += actual_loss * cell_area

    # Conservative D8 steepest-descent redistribution (no rounding inside simulation state!).
    transfers = [0.0] * n
    for i in range(n):
        if grid.elevations[i] is None:
            continue
        d = next_d[i]
        if d <= 0.005:
            continue
        d_i = grid.flow_dir[i]
        if d_i < 0:
            continue  # sink retains water
        r, c = divmod(i, grid.cols)
        dr, dc, _ = D8_NEIGHBORS[d_i]
        nr, nc = r + dr, c + dc
        slope_fac = min(0.55, 0.12 + grid.slope_deg[i] * 0.03)
        moved = d * slope_fac * min(1.0, time_step_s / 60.0)
        if not (0 <= nr < grid.rows and 0 <= nc < grid.cols):
            # Outflow tracked explicitly so mass balance reconciles exactly.
            next_d[i] -= moved
            outflow_m3 += moved * cell_area
            continue
        ni = nr * grid.cols + nc
        if grid.elevations[ni] is None:
            # NoData boundary acts as domain outflow tracked explicitly.
            next_d[i] -= moved
            outflow_m3 += moved * cell_area
            continue
        next_d[i] -= moved
        transfers[ni] += moved

    for i in range(n):
        if grid.elevations[i] is None:
            continue
        val = next_d[i] + transfers[i]
        if val > 15.0:
            clamped_m3 += (val - 15.0) * cell_area
            val = 15.0
        if val < 0.0:
            val = 0.0
        next_d[i] = val

    return PluvialStepDelta(
        depths=next_d,
        rain_depth_m=gross_rain_m,
        rain_volume_m3=rain_vol_m3,
        infiltration_depth_m=infil_vol_m3 / (sum(1 for h in grid.elevations if h is not None) * cell_area)
        if any(h is not None for h in grid.elevations)
        else 0.0,
        infiltration_volume_m3=infil_vol_m3,
        boundary_outflow_m3=outflow_m3,
        clamped_overflow_m3=clamped_m3,
    )


def step_pluvial_depths(
    grid: TerrainGrid,
    depths: list[float],
    *,
    sim_time_s: float,
    time_step_s: float,
    rainfall_intensity_mm_hr: float,
    rainfall_duration_min: float,
    infiltration_mm_hr: float,
) -> list[float]:
    """Convenience wrapper returning updated depths list."""
    return step_pluvial_depths_tracked(
        grid,
        depths,
        sim_time_s=sim_time_s,
        time_step_s=time_step_s,
        rainfall_intensity_mm_hr=rainfall_intensity_mm_hr,
        rainfall_duration_min=rainfall_duration_min,
        infiltration_mm_hr=infiltration_mm_hr,
    ).depths


def compute_water_level_depths(grid: TerrainGrid, water_level_m: float) -> list[float]:
    """Static bathtub inundation depth = max(0, water_level_m - elev) on valid DEM cells."""
    out: list[float] = []
    for h in grid.elevations:
        if h is None:
            out.append(0.0)
        else:
            out.append(round(max(0.0, water_level_m - h), 4))
    return out


def sample_flow_vectors(grid: TerrainGrid, *, max_vectors: int = 240) -> list[FloodFlowVector]:
    """Subsample D8 flow arrows evenly for clean, performant Cesium rendering."""
    candidates = [
        i
        for i, d_i in enumerate(grid.flow_dir)
        if d_i >= 0 and grid.elevations[i] is not None
    ]
    if not candidates:
        return []
    stride = max(1, len(candidates) // max_vectors)
    vectors: list[FloodFlowVector] = []
    for idx in candidates[::stride][:max_vectors]:
        r, c = divmod(idx, grid.cols)
        d_i = grid.flow_dir[idx]
        dr, dc, _ = D8_NEIGHBORS[d_i]
        lat0, lon0 = grid.cell_center(r, c)
        lat1, lon1 = grid.cell_center(r + dr, c + dc)
        vectors.append(
            FloodFlowVector(
                lat=round(lat0, 6),
                lon=round(lon0, 6),
                to_lat=round(lat1, 6),
                to_lon=round(lon1, 6),
                slope_deg=grid.slope_deg[idx],
                accumulation=grid.flow_acc[idx],
            )
        )
    return vectors
