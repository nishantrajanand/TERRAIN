"""Geographic distance & bounded spatial-grid helpers (Step 6.4).

Uses spherical Haversine great-circle distance (km) and hypocentral distance (km).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.disaster.earthquake.schemas import AttenuationProfile, EarthquakeGridMeta

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle epicentral distance between two WGS84 points in kilometres."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl * 0.5) ** 2
    a = max(0.0, min(1.0, a))
    return 2.0 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def hypocentral_distance_km(epicentral_km: float, focal_depth_km: float) -> float:
    """3D Euclidean-approximated hypocentral distance (km)."""
    return math.hypot(max(0.0, epicentral_km), max(0.0, focal_depth_km))


@dataclass
class EarthquakeGrid:
    rows: int
    cols: int
    south: float
    west: float
    north: float
    east: float
    cell_height_m: float
    cell_width_m: float
    cell_area_m2: float
    epicentre_lat: float
    epicentre_lon: float
    analysis_radius_km: float

    def cell_bounds(self, r: int, c: int) -> tuple[float, float, float, float]:
        dlat = (self.north - self.south) / self.rows
        dlon = (self.east - self.west) / self.cols
        n = self.north - r * dlat
        s = n - dlat
        w = self.west + c * dlon
        e = w + dlon
        return s, w, n, e

    def cell_center(self, r: int, c: int) -> tuple[float, float]:
        s, w, n, e = self.cell_bounds(r, c)
        return (s + n) * 0.5, (w + e) * 0.5


def build_earthquake_grid(
    epicentre_lat: float,
    epicentre_lon: float,
    analysis_radius_km: float,
    *,
    target_res_m: float,
    max_cells: int,
    attenuation_profile: AttenuationProfile,
    attenuation_exponent: float,
) -> tuple[EarthquakeGrid, EarthquakeGridMeta]:
    """Build a bounded geographic grid centered on the epicentre honoring max_cells."""
    cos_lat = max(0.05, math.cos(math.radians(epicentre_lat)))
    dlat_half = analysis_radius_km / 111.32
    dlon_half = analysis_radius_km / (111.32 * cos_lat)
    south = max(-89.5, epicentre_lat - dlat_half)
    north = min(89.5, epicentre_lat + dlat_half)
    west = max(-180.0, epicentre_lon - dlon_half)
    east = min(180.0, epicentre_lon + dlon_half)

    height_m = abs(north - south) * 111320.0
    width_m = abs(east - west) * 111320.0 * cos_lat
    res = max(50.0, target_res_m)
    rows = max(5, int(round(height_m / res)))
    cols = max(5, int(round(width_m / res)))
    if rows * cols > max_cells:
        scale = math.sqrt((rows * cols) / max_cells)
        rows = max(5, int(rows / scale))
        cols = max(5, int(cols / scale))

    ch = height_m / rows
    cw = width_m / cols
    cell_area = ch * cw
    grid = EarthquakeGrid(
        rows=rows,
        cols=cols,
        south=south,
        west=west,
        north=north,
        east=east,
        cell_height_m=ch,
        cell_width_m=cw,
        cell_area_m2=cell_area,
        epicentre_lat=epicentre_lat,
        epicentre_lon=epicentre_lon,
        analysis_radius_km=analysis_radius_km,
    )

    inside = 0
    for r in range(rows):
        for c in range(cols):
            clat, clon = grid.cell_center(r, c)
            if haversine_km(epicentre_lat, epicentre_lon, clat, clon) <= analysis_radius_km:
                inside += 1

    meta = EarthquakeGridMeta(
        rows=rows,
        cols=cols,
        total_cells=rows * cols,
        cells_within_radius=inside,
        cell_height_m=round(ch, 2),
        cell_width_m=round(cw, 2),
        cell_area_m2=round(cell_area, 2),
        grid_footprint_km2=round((rows * cols * cell_area) / 1_000_000.0, 4),
        analysis_radius_km=analysis_radius_km,
        attenuation_exponent=attenuation_exponent,
        attenuation_profile=attenuation_profile,
    )
    return grid, meta
