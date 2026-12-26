"""Building, road, and vegetation exposure screening (Step 6.3).

Uses feature centroids (buildings) and midpoints (roads) against active fire cells,
burned cells, and relative heat index cells. Explicitly discloses centroid limitations
and NEVER claims structural collapse, destruction, or official road closures.
"""

from __future__ import annotations

import math

from app.disaster.fire.fuel import STATE_BURNED, STATE_BURNING, FireGrid
from app.disaster.fire.heat import classify_heat_index
from app.disaster.fire.schemas import (
    FireBuildingExposureItem,
    FireExposureSummary,
    FireFeaturePointInput,
    FireRoadExposureItem,
    FireScenarioMode,
)


def _min_distance_to_cells_m(
    grid: FireGrid, lat: float, lon: float, target_indices: list[int]
) -> float | None:
    if not target_indices:
        return None
    best = float("inf")
    cos_lat = max(0.05, math.cos(math.radians(lat)))
    cols = grid.cols
    for idx in target_indices:
        r, c = divmod(idx, cols)
        clat, clon = grid.cell_center(r, c)
        dx = (clon - lon) * 111320.0 * cos_lat
        dy = (clat - lat) * 111320.0
        d = math.hypot(dx, dy)
        if d < best:
            best = d
    return round(best, 1) if math.isfinite(best) else None


def evaluate_fire_exposure(
    scenario_id: str,
    mode: FireScenarioMode,
    grid: FireGrid,
    states: list[int],
    heat_indices: list[float],
    min_dist_grid_m: list[float],
    exp_duration_s: list[float],
    *,
    buildings: list[FireFeaturePointInput],
    roads: list[FireFeaturePointInput],
    active_source_indices: list[int],
) -> FireExposureSummary:
    b_items: list[FireBuildingExposureItem] = []
    b_exposed = 0
    b_in_fire = 0

    for b in buildings:
        rc = grid.latlon_to_rc(b.center_lat, b.center_lon)
        if rc is None:
            continue
        idx = rc[0] * grid.cols + rc[1]
        st = states[idx] if idx < len(states) else 0
        h_val = heat_indices[idx] if idx < len(heat_indices) else 0.0
        h_cat = classify_heat_index(h_val)
        in_fire = st in (STATE_BURNING, STATE_BURNED)
        dist = min_dist_grid_m[idx] if idx < len(min_dist_grid_m) else float("inf")
        dist_out = (
            round(dist, 1)
            if math.isfinite(dist)
            else _min_distance_to_cells_m(grid, b.center_lat, b.center_lon, active_source_indices)
        )
        is_exp = in_fire or h_cat != "none"
        if in_fire:
            b_in_fire += 1
        if is_exp:
            b_exposed += 1
        b_items.append(
            FireBuildingExposureItem(
                building_id=b.id,
                name=b.name,
                classification=b.category,
                exposed=is_exp,
                in_fire_zone=in_fire,
                exposure_category=h_cat if h_cat != "none" else ("extreme" if in_fire else "none"),
                relative_heat_index=round(h_val, 1),
                distance_to_fire_m=dist_out,
                exposure_duration_s=round(exp_duration_s[idx], 1) if idx < len(exp_duration_s) else 0.0,
                provenance="SIMULATED",
            )
        )

    r_items: list[FireRoadExposureItem] = []
    r_exposed = 0
    r_in_fire = 0

    for rd in roads:
        rc = grid.latlon_to_rc(rd.center_lat, rd.center_lon)
        if rc is None:
            continue
        idx = rc[0] * grid.cols + rc[1]
        st = states[idx] if idx < len(states) else 0
        h_val = heat_indices[idx] if idx < len(heat_indices) else 0.0
        h_cat = classify_heat_index(h_val)
        in_fire = st in (STATE_BURNING, STATE_BURNED)
        dist = min_dist_grid_m[idx] if idx < len(min_dist_grid_m) else float("inf")
        dist_out = (
            round(dist, 1)
            if math.isfinite(dist)
            else _min_distance_to_cells_m(grid, rd.center_lat, rd.center_lon, active_source_indices)
        )
        is_exp = in_fire or h_cat != "none"
        if in_fire:
            r_in_fire += 1
        if is_exp:
            r_exposed += 1
        r_items.append(
            FireRoadExposureItem(
                road_id=rd.id,
                name=rd.name,
                road_class=rd.category,
                exposed=is_exp,
                in_fire_zone=in_fire,
                exposure_category=h_cat if h_cat != "none" else ("extreme" if in_fire else "none"),
                relative_heat_index=round(h_val, 1),
                distance_to_fire_m=dist_out,
                exposure_duration_s=round(exp_duration_s[idx], 1) if idx < len(exp_duration_s) else 0.0,
                provenance="SIMULATED",
            )
        )

    # Exposed vegetation cells (wooded/grass cells either burning/burned or heat >= 15)
    veg_exposed = 0
    for idx, fc in enumerate(grid.fuel_class):
        if fc in ("vegetation_wooded", "vegetation_grass_park"):
            if (idx < len(states) and states[idx] in (STATE_BURNING, STATE_BURNED)) or (
                idx < len(heat_indices) and heat_indices[idx] >= 15.0
            ):
                veg_exposed += 1

    b_items.sort(key=lambda x: (x.in_fire_zone, x.exposed, x.relative_heat_index), reverse=True)
    r_items.sort(key=lambda x: (x.in_fire_zone, x.exposed, x.relative_heat_index), reverse=True)

    return FireExposureSummary(
        scenario_id=scenario_id,
        mode=mode,
        total_buildings_checked=len(b_items),
        exposed_buildings_count=b_exposed,
        in_fire_zone_buildings_count=b_in_fire,
        buildings=b_items[:250],
        total_roads_checked=len(r_items),
        exposed_roads_count=r_exposed,
        in_fire_zone_roads_count=r_in_fire,
        roads=r_items[:250],
        exposed_vegetation_cells=veg_exposed,
        provenance="SIMULATED",
    )
