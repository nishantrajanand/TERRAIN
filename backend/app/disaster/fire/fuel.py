"""Fuel eligibility & classification grid builder (Step 6.3).

Rules:
- Uses actual OSM/TERRAIN polygons & tags where provided (water, parks/woodland, buildings, arterial roads).
- Never fabricates building materials, vegetation density, or fuel moisture.
- Unknown cells without OSM evidence remain UNBURNABLE/unknown unless the user
  explicitly opts in (`assume_vegetation_fuel=True` or `assume_urban_fuel=True`).
- Every cell carries explicit fuel class and provenance.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.disaster.fire.schemas import (
    FireFeaturePointInput,
    FireGridMeta,
    FireLineInput,
    FirePolygonInput,
    FireProvenance,
    FireScenarioConfig,
    FuelClass,
)
from app.disaster.flood.terrain import compute_grid_dimensions
from app.schemas.disaster import GeoBoundingBox

# Integer cell burn states (compact, zero per-cell object overhead)
STATE_UNBURNABLE = 0
STATE_UNBURNED = 1
STATE_BURNING = 2
STATE_BURNED = 3
STATE_NODATA = 4

STATE_TO_LABEL: dict[int, str] = {
    STATE_UNBURNABLE: "UNBURNABLE",
    STATE_UNBURNED: "UNBURNED",
    STATE_BURNING: "BURNING",
    STATE_BURNED: "BURNED",
    STATE_NODATA: "NODATA",
}

_WOODED_TAGS = frozenset({"wood", "forest", "scrub", "orchard", "heath", "tree_row"})
_GRASS_PARK_TAGS = frozenset(
    {"grass", "grassland", "meadow", "park", "garden", "recreation_ground", "farmland", "pitch", "golf_course"}
)
_MAJOR_ROAD_CLASSES = frozenset({"motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link", "secondary"})


def _point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    """Standard ray-casting point-in-polygon check on [lon, lat] vertices."""
    n = len(ring)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _ring_bbox(ring: list[list[float]]) -> tuple[float, float, float, float]:
    lons = [p[0] for p in ring]
    lats = [p[1] for p in ring]
    return min(lats), min(lons), max(lats), max(lons)


def _classify_vegetation_polygon(poly: FirePolygonInput) -> tuple[FuelClass, float, str]:
    """Return (fuel_class, screening_fuel_load_factor, source_tag_note)."""
    cat = (poly.category or "").lower()
    tags = {str(k).lower(): str(v).lower() for k, v in poly.tags.items()}
    candidates = {cat, tags.get("natural", ""), tags.get("landuse", ""), tags.get("leisure", ""), tags.get("class", ""), tags.get("subclass", "")}
    candidates.discard("")
    if candidates & _WOODED_TAGS:
        return "vegetation_wooded", 0.90, f"OSM wooded/forest tag ({','.join(sorted(candidates & _WOODED_TAGS))})"
    if candidates & _GRASS_PARK_TAGS:
        return "vegetation_grass_park", 0.62, f"OSM park/grass tag ({','.join(sorted(candidates & _GRASS_PARK_TAGS))})"
    return "vegetation_grass_park", 0.50, f"OSM vegetation/park polygon (category={cat or 'unspecified'})"


def _dist_point_to_segment_m(
    lat: float, lon: float, lat1: float, lon1: float, lat2: float, lon2: float, cos_lat: float
) -> float:
    px = (lon - lon1) * 111320.0 * cos_lat
    py = (lat - lat1) * 111320.0
    dx = (lon2 - lon1) * 111320.0 * cos_lat
    dy = (lat2 - lat1) * 111320.0
    seg_len2 = dx * dx + dy * dy
    if seg_len2 <= 1e-9:
        return math.hypot(px, py)
    t = max(0.0, min(1.0, (px * dx + py * dy) / seg_len2))
    return math.hypot(px - t * dx, py - t * dy)


@dataclass
class FireGrid:
    rows: int
    cols: int
    south: float
    west: float
    north: float
    east: float
    cell_height_m: float
    cell_width_m: float
    cell_area_m2: float
    fuel_class: list[FuelClass]
    fuel_load: list[float]  # 0.0 for non-fuel/nodata, dimensionless screening factor otherwise
    fuel_provenance: list[FireProvenance]
    eligible: list[bool]
    elevations: list[float | None] = field(default_factory=list)
    dem_source_resolution_m: float | None = None
    missing_fuel_reason: str | None = None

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

    def latlon_to_rc(self, lat: float, lon: float) -> tuple[int, int] | None:
        if not (self.south <= lat <= self.north and self.west <= lon <= self.east):
            return None
        if self.north <= self.south or self.east <= self.west:
            return None
        r = int(((self.north - lat) / (self.north - self.south)) * self.rows)
        c = int(((lon - self.west) / (self.east - self.west)) * self.cols)
        return max(0, min(self.rows - 1, r)), max(0, min(self.cols - 1, c))

    def cell_distance_m(self, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        mean_lat = (lat1 + lat2) * 0.5
        dx = (lon2 - lon1) * 111320.0 * max(0.05, math.cos(math.radians(mean_lat)))
        dy = (lat2 - lat1) * 111320.0
        return math.hypot(dx, dy)

    @property
    def mean_cell_size_m(self) -> float:
        return (self.cell_height_m + self.cell_width_m) * 0.5

    @property
    def grid_footprint_km2(self) -> float:
        return (self.rows * self.cols * self.cell_area_m2) / 1_000_000.0


def build_fire_grid(
    bbox: GeoBoundingBox,
    config: FireScenarioConfig,
    *,
    buildings: list[FireFeaturePointInput] | None = None,
    roads: list[FireLineInput] | None = None,
    vegetation_polygons: list[FirePolygonInput] | None = None,
    water_polygons: list[FirePolygonInput] | None = None,
    elevations: list[float | None] | None = None,
    dem_source_resolution_m: float | None = None,
) -> tuple[FireGrid, FireGridMeta]:
    """Construct a bounded, latitude-adjusted fuel classification grid."""
    rows, cols, _eff = compute_grid_dimensions(bbox, config.grid_resolution_m, config.max_cells)
    mean_lat = (bbox.south + bbox.north) * 0.5
    cos_lat = max(0.05, math.cos(math.radians(mean_lat)))
    cell_h = abs(bbox.north - bbox.south) * 111320.0 / rows
    cell_w = abs(bbox.east - bbox.west) * 111320.0 * cos_lat / cols
    cell_area = cell_h * cell_w
    n_cells = rows * cols

    fuel_class: list[FuelClass] = ["unavailable"] * n_cells
    fuel_load: list[float] = [0.0] * n_cells
    fuel_prov: list[FireProvenance] = ["UNAVAILABLE"] * n_cells
    eligible: list[bool] = [False] * n_cells

    dlat = (bbox.north - bbox.south) / rows
    dlon = (bbox.east - bbox.west) / cols

    def _cell_center(r: int, c: int) -> tuple[float, float]:
        return bbox.north - (r + 0.5) * dlat, bbox.west + (c + 0.5) * dlon

    def _rc_range_for_bbox(s: float, w: float, n: float, e: float) -> tuple[int, int, int, int]:
        r0 = max(0, int(((bbox.north - n) / (bbox.north - bbox.south)) * rows))
        r1 = min(rows - 1, int(((bbox.north - s) / (bbox.north - bbox.south)) * rows))
        c0 = max(0, int(((w - bbox.west) / (bbox.east - bbox.west)) * cols))
        c1 = min(cols - 1, int(((e - bbox.west) / (bbox.east - bbox.west)) * cols))
        return r0, r1, c0, c1

    # 1. Vegetation / park polygons from OSM tags
    veg_list = vegetation_polygons or []
    for poly in veg_list:
        s, w, n, e = _ring_bbox(poly.coordinates)
        if n < bbox.south or s > bbox.north or e < bbox.west or w > bbox.east:
            continue
        fcls, base_load, _note = _classify_vegetation_polygon(poly)
        r0, r1, c0, c1 = _rc_range_for_bbox(s, w, n, e)
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                lat, lon = _cell_center(r, c)
                if _point_in_ring(lon, lat, poly.coordinates):
                    idx = r * cols + c
                    fuel_class[idx] = fcls
                    fuel_load[idx] = base_load
                    fuel_prov[idx] = "DERIVED"
                    eligible[idx] = config.mode in ("VEGETATION_FIRE", "URBAN_FIRE", "HEAT_EXPOSURE")

    # 2. If user explicitly opted into assumed fuel on unmapped cells
    if config.assume_vegetation_fuel:
        for idx in range(n_cells):
            if fuel_class[idx] == "unavailable":
                fuel_class[idx] = "mixed_assumed" if config.mode != "URBAN_FIRE" else "urban_assumed"
                fuel_load[idx] = config.default_fuel_load_factor
                fuel_prov[idx] = "USER_DEFINED"
                eligible[idx] = True

    # 3. Buildings: classified as urban_assumed (NEVER claiming verified building material!)
    bldg_list = buildings or []
    bldg_cells_seen: set[int] = set()
    for b in bldg_list:
        if not (bbox.south <= b.center_lat <= bbox.north and bbox.west <= b.center_lon <= bbox.east):
            continue
        r = max(0, min(rows - 1, int(((bbox.north - b.center_lat) / (bbox.north - bbox.south)) * rows)))
        c = max(0, min(cols - 1, int(((b.center_lon - bbox.west) / (bbox.east - bbox.west)) * cols)))
        idx = r * cols + c
        bldg_cells_seen.add(idx)
        if config.mode == "URBAN_FIRE" and config.assume_urban_fuel:
            fuel_class[idx] = "urban_assumed"
            fuel_load[idx] = config.default_fuel_load_factor
            fuel_prov[idx] = "USER_DEFINED"
            eligible[idx] = True
        elif config.mode == "HEAT_EXPOSURE":
            fuel_class[idx] = "urban_assumed"
            fuel_load[idx] = config.default_fuel_load_factor
            fuel_prov[idx] = "USER_DEFINED"
            eligible[idx] = True
        elif config.mode == "VEGETATION_FIRE":
            # In vegetation fire, buildings remain exposed urban footprints (not confirmed forest fuel)
            if fuel_class[idx] == "unavailable":
                fuel_class[idx] = "unknown"
                fuel_load[idx] = 0.0
                fuel_prov[idx] = "UNAVAILABLE"
                eligible[idx] = False

    # In URBAN_FIRE mode without explicit building footprints, keep unmapped cells UNAVAILABLE
    # unless user explicitly enabled `assume_urban_fuel` AND `assume_vegetation_fuel` fallback
    if config.mode == "URBAN_FIRE" and config.assume_urban_fuel and not bldg_cells_seen and config.assume_vegetation_fuel:
        for idx in range(n_cells):
            if fuel_class[idx] == "unavailable":
                fuel_class[idx] = "urban_assumed"
                fuel_load[idx] = config.default_fuel_load_factor
                fuel_prov[idx] = "USER_DEFINED"
                eligible[idx] = True

    # 4. Wide arterial roads act as non-fuel breaks when enabled in VEGETATION_FIRE mode
    if config.roads_as_barriers and roads:
        half_thresh = max(12.0, min(cell_h, cell_w) * 0.48)
        for rd in roads:
            cat = (rd.category or "").lower()
            if cat not in _MAJOR_ROAD_CLASSES:
                continue
            coords = rd.coordinates
            for k in range(len(coords) - 1):
                lon1, lat1 = coords[k][0], coords[k][1]
                lon2, lat2 = coords[k + 1][0], coords[k + 1][1]
                s, n = min(lat1, lat2) - 0.0005, max(lat1, lat2) + 0.0005
                w, e = min(lon1, lon2) - 0.0005, max(lon1, lon2) + 0.0005
                if n < bbox.south or s > bbox.north or e < bbox.west or w > bbox.east:
                    continue
                r0, r1, c0, c1 = _rc_range_for_bbox(s, w, n, e)
                for r in range(r0, r1 + 1):
                    for c in range(c0, c1 + 1):
                        idx = r * cols + c
                        if idx in bldg_cells_seen and config.mode == "URBAN_FIRE":
                            continue
                        lat, lon = _cell_center(r, c)
                        if _dist_point_to_segment_m(lat, lon, lat1, lon1, lat2, lon2, cos_lat) <= half_thresh:
                            if config.mode == "VEGETATION_FIRE" or fuel_class[idx] == "unavailable":
                                fuel_class[idx] = "non_fuel_road"
                                fuel_load[idx] = 0.0
                                fuel_prov[idx] = "DERIVED"
                                eligible[idx] = False

    # 5. Water bodies ALWAYS act as hard non-fuel barriers (never burnable!)
    for poly in water_polygons or []:
        s, w, n, e = _ring_bbox(poly.coordinates)
        if n < bbox.south or s > bbox.north or e < bbox.west or w > bbox.east:
            continue
        r0, r1, c0, c1 = _rc_range_for_bbox(s, w, n, e)
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                lat, lon = _cell_center(r, c)
                if _point_in_ring(lon, lat, poly.coordinates):
                    idx = r * cols + c
                    fuel_class[idx] = "non_fuel_water"
                    fuel_load[idx] = 0.0
                    fuel_prov[idx] = "DERIVED"
                    eligible[idx] = False

    # Align optional DEM elevations
    elev_out: list[float | None] = (
        list(elevations[:n_cells]) + [None] * max(0, n_cells - len(elevations))
        if elevations is not None
        else [None] * n_cells
    )
    dem_valid = sum(1 for h in elev_out if h is not None)

    fuel_counts: dict[str, int] = {}
    prov_counts: dict[str, int] = {}
    elig_count = 0
    unburn_count = 0
    nodata_count = 0
    unknown_count = 0
    veg_count = 0
    urban_count = 0
    water_count = 0
    road_count = 0

    for idx in range(n_cells):
        fc = fuel_class[idx]
        pv = fuel_prov[idx]
        fuel_counts[fc] = fuel_counts.get(fc, 0) + 1
        prov_counts[pv] = prov_counts.get(pv, 0) + 1
        if fc in ("vegetation_wooded", "vegetation_grass_park"):
            veg_count += 1
        elif fc in ("urban_assumed", "mixed_assumed"):
            urban_count += 1
        elif fc == "non_fuel_water":
            water_count += 1
        elif fc == "non_fuel_road":
            road_count += 1
        elif fc == "unknown":
            unknown_count += 1
        elif fc == "unavailable":
            nodata_count += 1

        if eligible[idx]:
            elig_count += 1
        else:
            unburn_count += 1

    missing_reason: str | None = None
    if config.mode == "VEGETATION_FIRE" and elig_count == 0:
        missing_reason = (
            "No OSM vegetation polygons found in bounding box and 'assume_vegetation_fuel' is disabled. "
            "TERRAIN will not fabricate vegetation fuel cells."
        )
    elif config.mode == "URBAN_FIRE" and elig_count == 0:
        missing_reason = (
            "No eligible urban fuel cells (missing building footprints or 'assume_urban_fuel' disabled)."
        )

    grid = FireGrid(
        rows=rows,
        cols=cols,
        south=bbox.south,
        west=bbox.west,
        north=bbox.north,
        east=bbox.east,
        cell_height_m=cell_h,
        cell_width_m=cell_w,
        cell_area_m2=cell_area,
        fuel_class=fuel_class,
        fuel_load=fuel_load,
        fuel_provenance=fuel_prov,
        eligible=eligible,
        elevations=elev_out,
        dem_source_resolution_m=dem_source_resolution_m,
        missing_fuel_reason=missing_reason,
    )

    meta = FireGridMeta(
        rows=rows,
        cols=cols,
        total_cells=n_cells,
        cell_height_m=round(cell_h, 2),
        cell_width_m=round(cell_w, 2),
        cell_area_m2=round(cell_area, 2),
        bbox_area_km2=bbox.area_km2,
        grid_footprint_km2=round(grid.grid_footprint_km2, 4),
        eligible_fuel_cells=elig_count,
        unburnable_cells=unburn_count,
        nodata_cells=nodata_count,
        unknown_fuel_cells=unknown_count,
        vegetation_cells=veg_count,
        urban_assumed_cells=urban_count,
        water_barrier_cells=water_count,
        road_barrier_cells=road_count,
        fuel_counts=fuel_counts,
        dem_attached=dem_valid > 0,
        dem_valid_cells=dem_valid,
        dem_source_resolution_m=dem_source_resolution_m,
        provenance_summary=prov_counts,
    )
    return grid, meta
