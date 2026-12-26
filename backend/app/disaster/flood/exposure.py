"""Building and road exposure screening against inundation depth grid (Step 6.2).

Never claims structural damage, building collapse, or road closure/impassability.
"""

from __future__ import annotations

from app.disaster.flood.hydrology import TerrainGrid
from app.disaster.flood.schemas import (
    BuildingExposureItem,
    ExposureCategory,
    ExposureFeatureInput,
    FloodExposureSummary,
    RoadExposureItem,
)


def _depth_to_exposure(depth_m: float) -> ExposureCategory:
    if depth_m < 0.05:
        return "none"
    if depth_m < 0.15:
        return "low"
    if depth_m < 0.50:
        return "moderate"
    return "high"


def compute_exposure(
    scenario_id: str,
    grid: TerrainGrid,
    depths: list[float],
    *,
    buildings: list[ExposureFeatureInput],
    roads: list[ExposureFeatureInput],
) -> FloodExposureSummary:
    b_out: list[BuildingExposureItem] = []
    exposed_b = 0
    for b in buildings:
        rc = grid.latlon_to_rc(b.center_lat, b.center_lon)
        if rc is None:
            continue
        r, c = rc
        idx = r * grid.cols + c
        elev = grid.elevations[idx]
        if elev is None:
            b_out.append(
                BuildingExposureItem(
                    building_id=b.id,
                    name=b.name,
                    classification=b.category,
                    exposed=False,
                    exposure_category="none",
                    estimated_depth_m=None,
                    terrain_elevation_m=None,
                    note="Terrain elevation unavailable (NoData) at building location.",
                    provenance="unavailable",
                )
            )
            continue
        d = depths[idx]
        exp_cat = _depth_to_exposure(d)
        is_exp = exp_cat != "none"
        if is_exp:
            exposed_b += 1
        b_out.append(
            BuildingExposureItem(
                building_id=b.id,
                name=b.name,
                classification=b.category,
                exposed=is_exp,
                exposure_category=exp_cat,
                estimated_depth_m=round(d, 3) if is_exp else 0.0,
                terrain_elevation_m=round(elev, 2),
                provenance="estimated",
            )
        )

    r_out: list[RoadExposureItem] = []
    exposed_r = 0
    for rd in roads:
        rc = grid.latlon_to_rc(rd.center_lat, rd.center_lon)
        if rc is None:
            continue
        r, c = rc
        idx = r * grid.cols + c
        elev = grid.elevations[idx]
        if elev is None:
            r_out.append(
                RoadExposureItem(
                    road_id=rd.id,
                    name=rd.name,
                    road_class=rd.category,
                    exposed=False,
                    exposure_category="none",
                    estimated_depth_m=None,
                    terrain_elevation_m=None,
                    note="Terrain elevation unavailable (NoData) at road location.",
                    provenance="unavailable",
                )
            )
            continue
        d = depths[idx]
        exp_cat = _depth_to_exposure(d)
        is_exp = exp_cat != "none"
        if is_exp:
            exposed_r += 1
        r_out.append(
            RoadExposureItem(
                road_id=rd.id,
                name=rd.name,
                road_class=rd.category,
                exposed=is_exp,
                exposure_category=exp_cat,
                estimated_depth_m=round(d, 3) if is_exp else 0.0,
                terrain_elevation_m=round(elev, 2),
                provenance="estimated",
            )
        )

    # Sort exposed items deepest-first and keep bounded lists for UI responsiveness
    b_out.sort(key=lambda x: (x.exposed, x.estimated_depth_m or 0.0), reverse=True)
    r_out.sort(key=lambda x: (x.exposed, x.estimated_depth_m or 0.0), reverse=True)

    return FloodExposureSummary(
        scenario_id=scenario_id,
        total_buildings_checked=len(b_out),
        exposed_buildings_count=exposed_b,
        buildings=b_out[:250],
        total_roads_checked=len(r_out),
        exposed_roads_count=exposed_r,
        roads=r_out[:250],
        provenance="estimated",
    )
