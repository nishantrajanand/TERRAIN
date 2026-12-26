"""Read-only incident linking & immutable hazard-grid snapshot readers (Step 6.5.1).

Strictly read-only contract:
- Never modifies, advances, pauses, resets, or reconfigures linked hazard scenarios.
- Copies minimal immutable arrays under each source service's lock so assessment
  cannot race with or mutate source scenario runtime state.
- Reports explicit unavailable reasons when a linked scenario lacks usable output.
"""

from __future__ import annotations

import hashlib

import math
from dataclasses import dataclass

from app.disaster.earthquake.service import EarthquakeScreeningService
from app.disaster.evacuation.schemas import (
    IncidentConfig,
    LinkedHazardRef,
    ManualIncidentCircle,
    ManualIncidentPolygon,
)
from app.disaster.fire.service import FireScreeningService
from app.disaster.flood.service import FloodScreeningService
from app.disaster.manager import DisasterScenarioManager
from app.traffic.road_graph import haversine_m


def _point_in_ring_lonlat(lon: float, lat: float, ring: list[list[float]]) -> bool:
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


def _point_to_segment_dist_m(
    px: float, py: float, x1: float, y1: float, x2: float, y2: float
) -> float:
    dx, dy = x2 - x1, y2 - y1
    seg2 = dx * dx + dy * dy
    if seg2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _orient(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _on_segment(ax: float, ay: float, bx: float, by: float, px: float, py: float, eps: float = 1e-11) -> bool:
    return (
        min(ax, bx) - eps <= px <= max(ax, bx) + eps
        and min(ay, by) - eps <= py <= max(ay, by) + eps
    )


def _segments_intersect(
    ax: float, ay: float, bx: float, by: float,
    cx: float, cy: float, dx: float, dy: float,
    eps: float = 1e-11,
) -> bool:
    """Closed segment intersection including collinear overlap and boundary contact."""
    o1 = _orient(ax, ay, bx, by, cx, cy)
    o2 = _orient(ax, ay, bx, by, dx, dy)
    o3 = _orient(cx, cy, dx, dy, ax, ay)
    o4 = _orient(cx, cy, dx, dy, bx, by)

    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    ):
        return True
    if abs(o1) <= eps and _on_segment(ax, ay, bx, by, cx, cy, eps):
        return True
    if abs(o2) <= eps and _on_segment(ax, ay, bx, by, dx, dy, eps):
        return True
    if abs(o3) <= eps and _on_segment(cx, cy, dx, dy, ax, ay, eps):
        return True
    if abs(o4) <= eps and _on_segment(cx, cy, dx, dy, bx, by, eps):
        return True
    return False


def _point_on_polygon_boundary(lon: float, lat: float, ring: list[list[float]], eps: float = 1e-11) -> bool:
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % n][0], ring[(i + 1) % n][1]
        if abs(_orient(x1, y1, x2, y2, lon, lat)) <= eps and _on_segment(x1, y1, x2, y2, lon, lat, eps):
            return True
    return False


@dataclass(frozen=True)
class FloodGridSnapshot:
    scenario_id: str
    rows: int
    cols: int
    south: float
    west: float
    north: float
    east: float
    cell_height_m: float
    cell_width_m: float
    elevations: tuple[float | None, ...]
    depths: tuple[float, ...]
    model_version: str
    sim_time_s: float
    updated_at: str
    complete: bool = True

    def min_cell_dim_m(self) -> float:
        return max(1.0, min(self.cell_height_m, self.cell_width_m))

    def sample_depth(self, lat: float, lon: float) -> tuple[float | None, bool]:
        """Return (depth_m_or_None, covered). NoData or outside grid -> (None, False)."""
        if not (self.south <= lat <= self.north and self.west <= lon <= self.east):
            return None, False
        r = min(self.rows - 1, max(0, int((self.north - lat) / max(1e-12, self.north - self.south) * self.rows)))
        c = min(self.cols - 1, max(0, int((lon - self.west) / max(1e-12, self.east - self.west) * self.cols)))
        idx = r * self.cols + c
        if idx >= len(self.elevations) or self.elevations[idx] is None:
            return None, False
        if idx >= len(self.depths):
            return None, False
        return float(self.depths[idx]), True


@dataclass(frozen=True)
class FireGridSnapshot:
    scenario_id: str
    rows: int
    cols: int
    south: float
    west: float
    north: float
    east: float
    cell_height_m: float
    cell_width_m: float
    states: tuple[int, ...]
    heat_indices: tuple[float, ...]
    model_version: str
    sim_time_s: float
    updated_at: str
    complete: bool = True

    def min_cell_dim_m(self) -> float:
        return max(1.0, min(self.cell_height_m, self.cell_width_m))

    def sample_fire(self, lat: float, lon: float) -> tuple[int | None, float | None, bool]:
        """Return (state_int, heat_index_0_100, covered). Outside/NoData(4) -> (None, None, False)."""
        if not (self.south <= lat <= self.north and self.west <= lon <= self.east):
            return None, None, False
        r = min(self.rows - 1, max(0, int((self.north - lat) / max(1e-12, self.north - self.south) * self.rows)))
        c = min(self.cols - 1, max(0, int((lon - self.west) / max(1e-12, self.east - self.west) * self.cols)))
        idx = r * self.cols + c
        if idx >= len(self.states) or self.states[idx] == 4:  # STATE_NODATA
            return None, None, False
        heat = float(self.heat_indices[idx]) if idx < len(self.heat_indices) else 0.0
        return int(self.states[idx]), heat, True


@dataclass(frozen=True)
class EarthquakeGridSnapshot:
    scenario_id: str
    rows: int
    cols: int
    south: float
    west: float
    north: float
    east: float
    cell_height_m: float
    cell_width_m: float
    cell_index: dict[tuple[int, int], float]
    model_version: str
    sim_time_s: float
    updated_at: str
    complete: bool = True

    def min_cell_dim_m(self) -> float:
        return max(1.0, min(self.cell_height_m, self.cell_width_m))

    def sample_shaking(self, lat: float, lon: float) -> tuple[float | None, bool]:
        """Return (shaking_index_0_100, covered). Outside radius/grid -> (None, False)."""
        if not (self.south <= lat <= self.north and self.west <= lon <= self.east):
            return None, False
        r = min(self.rows - 1, max(0, int((self.north - lat) / max(1e-12, self.north - self.south) * self.rows)))
        c = min(self.cols - 1, max(0, int((lon - self.west) / max(1e-12, self.east - self.west) * self.cols)))
        val = self.cell_index.get((r, c))
        if val is None:
            return None, False
        return float(val), True


@dataclass(frozen=True)
class ManualZoneSnapshot:
    circle: ManualIncidentCircle | None
    polygon_ring: tuple[tuple[float, float], ...] | None

    def _core_ring(self) -> list[list[float]]:
        if not self.polygon_ring:
            return []
        pts = [[p[0], p[1]] for p in self.polygon_ring]
        if len(pts) >= 4 and pts[0] == pts[-1]:
            return pts[:-1]
        return pts

    def contains(self, lat: float, lon: float) -> bool:
        if self.circle is not None:
            d_m = haversine_m(self.circle.center_lon, self.circle.center_lat, lon, lat)
            return d_m <= self.circle.radius_m
        core = self._core_ring()
        if core:
            return _point_in_ring_lonlat(lon, lat, core) or _point_on_polygon_boundary(lon, lat, core)
        return False

    def intersects_segment(self, lat1: float, lon1: float, lat2: float, lon2: float) -> bool:
        """Exact closed segment intersection against circle or polygon (catches crossings & tangency)."""
        if self.circle is not None:
            c_lat, c_lon, r_m = self.circle.center_lat, self.circle.center_lon, self.circle.radius_m
            cos_lat = max(0.05, math.cos(math.radians(c_lat)))
            x1 = (lon1 - c_lon) * 111320.0 * cos_lat
            y1 = (lat1 - c_lat) * 111320.0
            x2 = (lon2 - c_lon) * 111320.0 * cos_lat
            y2 = (lat2 - c_lat) * 111320.0
            dist_m = _point_to_segment_dist_m(0.0, 0.0, x1, y1, x2, y2)
            if dist_m <= r_m + 1e-6:
                return True
            return (
                haversine_m(c_lon, c_lat, lon1, lat1) <= r_m
                or haversine_m(c_lon, c_lat, lon2, lat2) <= r_m
            )

        core = self._core_ring()
        if not core:
            return False
        if (
            _point_in_ring_lonlat(lon1, lat1, core)
            or _point_in_ring_lonlat(lon2, lat2, core)
            or _point_on_polygon_boundary(lon1, lat1, core)
            or _point_on_polygon_boundary(lon2, lat2, core)
        ):
            return True
        n = len(core)
        for i in range(n):
            cx, cy = core[i][0], core[i][1]
            dx, dy = core[(i + 1) % n][0], core[(i + 1) % n][1]
            if _segments_intersect(lon1, lat1, lon2, lat2, cx, cy, dx, dy):
                return True
        return False

    def intersecting_segment_count(self, geometry: list[list[float]]) -> int:
        if not geometry:
            return 0
        if len(geometry) == 1:
            return 1 if self.contains(float(geometry[0][1]), float(geometry[0][0])) else 0
        hits = 0
        for i in range(len(geometry) - 1):
            lon1, lat1 = float(geometry[i][0]), float(geometry[i][1])
            lon2, lat2 = float(geometry[i + 1][0]), float(geometry[i + 1][1])
            if self.intersects_segment(lat1, lon1, lat2, lon2):
                hits += 1
        return hits


@dataclass(frozen=True)
class ResolvedIncidentSnapshot:
    incident_type: str
    linked_ref: LinkedHazardRef | None
    flood: FloodGridSnapshot | None = None
    fire: FireGridSnapshot | None = None
    earthquake: EarthquakeGridSnapshot | None = None
    manual: ManualZoneSnapshot | None = None
    warnings: tuple[str, ...] = ()

    def min_grid_cell_dim_m(self) -> float | None:
        if self.flood is not None:
            return self.flood.min_cell_dim_m()
        if self.fire is not None:
            return self.fire.min_cell_dim_m()
        if self.earthquake is not None:
            return self.earthquake.min_cell_dim_m()
        return None


def _cities_compatible(parent_loc: str, parent_id: str | None, target_loc: str, target_id: str | None) -> bool:
    if parent_id and target_id and parent_id.strip() != target_id.strip():
        return False
    return parent_loc.strip().lower() == target_loc.strip().lower()


def resolve_incident_snapshot(**kwargs) -> ResolvedIncidentSnapshot:
    """Snapshot a linked hazard and stamp its scenario configuration digest."""
    snap = _resolve_snapshot(**kwargs)
    if snap.linked_ref is not None:
        rec = kwargs["manager"].get_scenario(snap.linked_ref.scenario_id)
        payload = rec.config.model_dump_json() + rec.bbox.model_dump_json()
        snap.linked_ref.config_digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
    return snap


def _resolve_snapshot(
    *,
    parent_scenario_id: str,
    incident: IncidentConfig,
    manager: DisasterScenarioManager,
    flood_service: FloodScreeningService,
    fire_service: FireScreeningService,
    earthquake_service: EarthquakeScreeningService,
) -> ResolvedIncidentSnapshot:
    """Validate incident link & capture an immutable read-only snapshot of hazard data."""
    parent = manager.get_scenario(parent_scenario_id)

    if incident.incident_type == "OTHER":
        ring = None
        if incident.manual_polygon is not None:
            ring = tuple((p[0], p[1]) for p in incident.manual_polygon.coordinates)
        return ResolvedIncidentSnapshot(
            incident_type="OTHER",
            linked_ref=None,
            manual=ManualZoneSnapshot(circle=incident.manual_circle, polygon_ring=ring),
            warnings=("Manual OTHER incident zone uses USER_DEFINED geometry only; no physical hazard measurements fabricated.",),
        )

    assert incident.linked_scenario_id is not None
    if incident.linked_scenario_id == parent_scenario_id:
        raise ValueError("An evacuation scenario cannot link to itself.")

    # Raises ScenarioNotFoundError (404) if missing.
    target = manager.get_scenario(incident.linked_scenario_id)
    if target.scenario_type != incident.incident_type:
        raise ValueError(
            f"Incident type '{incident.incident_type}' does not match linked scenario "
            f"'{target.scenario_id}' type '{target.scenario_type}'."
        )
    if not _cities_compatible(parent.location_name, parent.location_id, target.location_name, target.location_id):
        raise ValueError(
            f"Cross-city link rejected: evacuation scenario is in '{parent.location_name}' "
            f"but linked {target.scenario_type} scenario is in '{target.location_name}'."
        )

    warnings: list[str] = []
    if target.status in ("stopped", "error"):
        warnings.append(
            f"Linked {target.scenario_type} scenario '{target.scenario_id}' lifecycle status is '{target.status}'."
        )

    if target.scenario_type == "FLOOD":
        with flood_service._lock:  # read-only snapshot under source lock
            sess = flood_service._sessions.get(target.scenario_id)
            if sess is None or sess.grid is None or not sess.depths:
                ref = LinkedHazardRef(
                    scenario_id=target.scenario_id,
                    scenario_type="FLOOD",
                    location_name=target.location_name,
                    lifecycle_status=target.status,
                    usable=False,
                    unavailable_reason="Linked flood scenario has no prepared terrain grid or depth output.",
                )
                return ResolvedIncidentSnapshot("FLOOD", ref, warnings=tuple(warnings))
            g = sess.grid
            snap = FloodGridSnapshot(
                scenario_id=target.scenario_id,
                rows=g.rows,
                cols=g.cols,
                south=g.south,
                west=g.west,
                north=g.north,
                east=g.east,
                cell_height_m=g.cell_height_m,
                cell_width_m=g.cell_width_m,
                elevations=tuple(g.elevations),
                depths=tuple(sess.depths),
                model_version="flood-d8-screening-0.2.0",
                sim_time_s=sess.sim_time_s,
                updated_at=sess.updated_at,
                complete=True,
            )
            ref = LinkedHazardRef(
                scenario_id=target.scenario_id,
                scenario_type="FLOOD",
                location_name=target.location_name,
                lifecycle_status=target.status,
                model_version=snap.model_version,
                output_updated_at=snap.updated_at,
                sim_time_s=snap.sim_time_s,
                grid_complete=True,
                usable=True,
            )
            return ResolvedIncidentSnapshot("FLOOD", ref, flood=snap, warnings=tuple(warnings))

    if target.scenario_type == "FIRE":
        with fire_service._lock:  # read-only snapshot under source lock
            sess = fire_service._sessions.get(target.scenario_id)
            if sess is None or sess.grid is None or not sess.states:
                ref = LinkedHazardRef(
                    scenario_id=target.scenario_id,
                    scenario_type="FIRE",
                    location_name=target.location_name,
                    lifecycle_status=target.status,
                    usable=False,
                    unavailable_reason="Linked fire scenario has no prepared fuel/spread grid output.",
                )
                return ResolvedIncidentSnapshot("FIRE", ref, warnings=tuple(warnings))
            g = sess.grid
            mean_lat = (g.south + g.north) * 0.5
            ch = getattr(g, "cell_height_m", 0.0) or (abs(g.north - g.south) * 111320.0 / max(1, g.rows))
            cw = getattr(g, "cell_width_m", 0.0) or (
                abs(g.east - g.west) * 111320.0 * max(0.05, math.cos(math.radians(mean_lat))) / max(1, g.cols)
            )
            snap = FireGridSnapshot(
                scenario_id=target.scenario_id,
                rows=g.rows,
                cols=g.cols,
                south=g.south,
                west=g.west,
                north=g.north,
                east=g.east,
                cell_height_m=float(ch),
                cell_width_m=float(cw),
                states=tuple(sess.states),
                heat_indices=tuple(sess.heat_indices),
                model_version="fire-heat-screening-0.3.0",
                sim_time_s=sess.sim_time_s,
                updated_at=sess.updated_at,
                complete=True,
            )
            ref = LinkedHazardRef(
                scenario_id=target.scenario_id,
                scenario_type="FIRE",
                location_name=target.location_name,
                lifecycle_status=target.status,
                model_version=snap.model_version,
                output_updated_at=snap.updated_at,
                sim_time_s=snap.sim_time_s,
                grid_complete=True,
                usable=True,
            )
            return ResolvedIncidentSnapshot("FIRE", ref, fire=snap, warnings=tuple(warnings))

    # EARTHQUAKE
    with earthquake_service._lock:  # read-only snapshot under source lock
        sess = earthquake_service._sessions.get(target.scenario_id)
        if sess is None or sess.grid is None or not sess.shaking_cells:
            ref = LinkedHazardRef(
                scenario_id=target.scenario_id,
                scenario_type="EARTHQUAKE",
                location_name=target.location_name,
                lifecycle_status=target.status,
                usable=False,
                unavailable_reason="Linked earthquake scenario has no prepared shaking grid output.",
            )
            return ResolvedIncidentSnapshot("EARTHQUAKE", ref, warnings=tuple(warnings))
        g = sess.grid
        c_index = {(c.row, c.col): float(c.shaking_index) for c in sess.shaking_cells}
        snap = EarthquakeGridSnapshot(
            scenario_id=target.scenario_id,
            rows=g.rows,
            cols=g.cols,
            south=g.south,
            west=g.west,
            north=g.north,
            east=g.east,
            cell_height_m=g.cell_height_m,
            cell_width_m=g.cell_width_m,
            cell_index=c_index,
            model_version="eq-shaking-screening-0.4.0",
            sim_time_s=sess.sim_time_s,
            updated_at=sess.updated_at,
            complete=True,
        )
        ref = LinkedHazardRef(
            scenario_id=target.scenario_id,
            scenario_type="EARTHQUAKE",
            location_name=target.location_name,
            lifecycle_status=target.status,
            model_version=snap.model_version,
            output_updated_at=snap.updated_at,
            sim_time_s=snap.sim_time_s,
            grid_complete=True,
            usable=True,
        )
        return ResolvedIncidentSnapshot("EARTHQUAKE", ref, earthquake=snap, warnings=tuple(warnings))
