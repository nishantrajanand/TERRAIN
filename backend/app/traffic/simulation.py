"""Deterministic native fixed-timestep traffic simulation engine."""

from __future__ import annotations

import math
import random
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from app.schemas.traffic import (
    CongestionLevel,
    DemandLevel,
    RoadTrafficSnapshot,
    SimStatus,
    SimulationOverviewMetrics,
    SimulationStartRequest,
    SimulationStateResponse,
    TrafficAnalyticsPoint,
    TrafficAnalyticsResponse,
    VehicleStateSnapshot,
    VehicleType,
)
from app.traffic.demand import (
    VEHICLE_SPECS,
    resolve_target_vehicles,
    sample_valid_trip,
)
from app.traffic.intersections import IntersectionController, build_intersection_controllers
from app.traffic.road_graph import RoadGraph, haversine_m, initial_bearing_deg


def _classify_congestion(speed_ratio: float, utilization: float) -> CongestionLevel:
    if utilization >= 0.90 or speed_ratio < 0.25:
        return "severe"
    if utilization >= 0.62 or speed_ratio < 0.50:
        return "heavy"
    if utilization >= 0.35 or speed_ratio < 0.78:
        return "moderate"
    return "free"


def _interpolate_edge_pose(
    geometry: list[list[float]],
    cum_lengths: list[float],
    dist_m: float,
) -> tuple[float, float, float]:
    """Return (lon, lat, heading_deg) along edge polyline at distance dist_m."""
    total = cum_lengths[-1]
    d = max(0.0, min(total, dist_m))
    if len(geometry) < 2 or total <= 0.0:
        return geometry[0][0], geometry[0][1], 0.0
    for i in range(len(cum_lengths) - 1):
        s0, s1 = cum_lengths[i], cum_lengths[i + 1]
        if d <= s1 or i == len(cum_lengths) - 2:
            seg_len = max(1e-6, s1 - s0)
            t = max(0.0, min(1.0, (d - s0) / seg_len))
            lon = geometry[i][0] + (geometry[i + 1][0] - geometry[i][0]) * t
            lat = geometry[i][1] + (geometry[i + 1][1] - geometry[i][1]) * t
            heading = initial_bearing_deg(
                geometry[i][0], geometry[i][1], geometry[i + 1][0], geometry[i + 1][1]
            )
            return lon, lat, heading
    return geometry[-1][0], geometry[-1][1], 0.0


@dataclass
class _ActiveVehicle:
    id: str
    vehicle_type: VehicleType
    origin_node: str
    destination_node: str
    route_edges: list[str]
    route_geometry: list[list[float]]
    edge_index: int = 0
    dist_on_edge_m: float = 0.0
    speed_mps: float = 0.0
    waiting_s: float = 0.0
    travel_time_s: float = 0.0
    status: str = "moving"  # moving | queued | stopped_signal | completed
    lon: float = 0.0
    lat: float = 0.0
    heading_deg: float = 0.0
    remaining_dist_m: float = 0.0
    eta_s: float = 0.0
    route_remaining_cache: list[float] = field(default_factory=list)


class TrafficSimulationEngine:
    """Thread-safe, deterministic micro/mesoscopic traffic simulation engine."""

    def __init__(self, graph: RoadGraph | None = None) -> None:
        self._lock = threading.RLock()
        self._graph: RoadGraph | None = graph
        self._edge_cum_lengths: dict[str, list[float]] = {}
        self._signals: dict[str, IntersectionController] = {}
        self._vehicles: dict[str, _ActiveVehicle] = {}
        self._edge_vehicles: dict[str, list[_ActiveVehicle]] = defaultdict(list)
        self._edge_flow_recent: dict[str, list[float]] = defaultdict(list)

        self._status: SimStatus = "idle"
        self._sim_time_s: float = 0.0
        self._duration_s: float = 600.0
        self._step_size_s: float = 0.5
        self._seed: int = 42
        self._demand_level: DemandLevel = "medium"
        self._target_active: int = 0
        self._vehicle_mix: dict[VehicleType, float] | None = None
        self._rng: random.Random = random.Random(42)

        self._next_vehicle_num: int = 1
        self._total_generated: int = 0
        self._completed_count: int = 0
        self._completed_travel_times: list[float] = []
        self._completed_wait_times: list[float] = []
        self._last_history_t: float = -10.0
        self._history: list[TrafficAnalyticsPoint] = []
        self._vehicle_type_totals: Counter[VehicleType] = Counter()

        if graph is not None:
            self._index_graph(graph)

    def _index_graph(self, graph: RoadGraph) -> None:
        self._edge_cum_lengths.clear()
        for eid, edge in graph.edges.items():
            cum = [0.0]
            for i in range(len(edge.geometry) - 1):
                cum.append(
                    cum[-1]
                    + haversine_m(
                        edge.geometry[i][0],
                        edge.geometry[i][1],
                        edge.geometry[i + 1][0],
                        edge.geometry[i + 1][1],
                    )
                )
            self._edge_cum_lengths[eid] = cum

    def set_graph(self, graph: RoadGraph) -> None:
        with self._lock:
            self._graph = graph
            self._index_graph(graph)
            self.reset()

    @property
    def status(self) -> SimStatus:
        with self._lock:
            return self._status

    @property
    def sim_time_s(self) -> float:
        with self._lock:
            return self._sim_time_s

    def _spawn_vehicle(self) -> bool:
        if self._graph is None:
            return False
        trip = sample_valid_trip(
            self._graph,
            self._rng,
            vehicle_mix=self._vehicle_mix,
            max_attempts=10,
        )
        if trip is None:
            return False
        first_eid = trip.route.edge_ids[0]
        first_edge = self._graph.edges[first_eid]
        spec = VEHICLE_SPECS[trip.vehicle_type]
        # Avoid spawning directly on top of another vehicle near the start of the same edge.
        existing = self._edge_vehicles.get(first_eid, ())
        if any(v.dist_on_edge_m < spec.length_m + spec.min_gap_m + 3.0 for v in existing):
            return False

        # Precompute cumulative remaining distance at start of each route edge.
        rem_cache = [0.0] * (len(trip.route.edge_ids) + 1)
        for i in range(len(trip.route.edge_ids) - 1, -1, -1):
            rem_cache[i] = rem_cache[i + 1] + self._graph.edges[trip.route.edge_ids[i]].length_m

        vid = f"v:{self._next_vehicle_num:04d}"
        self._next_vehicle_num += 1
        lon, lat, heading = _interpolate_edge_pose(
            first_edge.geometry, self._edge_cum_lengths[first_eid], 0.0
        )
        init_speed = min(spec.max_speed_mps, (first_edge.speed_limit_kph / 3.6) * 0.65)
        veh = _ActiveVehicle(
            id=vid,
            vehicle_type=trip.vehicle_type,
            origin_node=trip.origin_node,
            destination_node=trip.destination_node,
            route_edges=list(trip.route.edge_ids),
            route_geometry=list(trip.route.geometry),
            edge_index=0,
            dist_on_edge_m=0.0,
            speed_mps=init_speed,
            lon=lon,
            lat=lat,
            heading_deg=heading,
            remaining_dist_m=rem_cache[0],
            eta_s=rem_cache[0] / max(2.0, init_speed),
            route_remaining_cache=rem_cache,
        )
        self._vehicles[vid] = veh
        self._edge_vehicles[first_eid].append(veh)
        self._total_generated += 1
        self._vehicle_type_totals[trip.vehicle_type] += 1
        return True

    def start(self, config: SimulationStartRequest) -> SimulationStateResponse:
        with self._lock:
            if self._graph is None or len(self._graph.edges) < 2:
                raise ValueError("Build a road network before starting the traffic simulation.")
            self.reset()
            self._status = "running"
            self._duration_s = config.duration_s
            self._step_size_s = config.step_size_s
            self._seed = config.seed
            self._demand_level = config.demand_level
            self._vehicle_mix = dict(config.vehicle_mix) if config.vehicle_mix else None
            self._rng = random.Random(config.seed)
            self._target_active = resolve_target_vehicles(
                config.demand_level,
                config.custom_vehicle_count,
                config.max_active_vehicles,
                self._graph,
            )
            self._signals = build_intersection_controllers(
                self._graph,
                green_s=config.signal_green_s,
                yellow_s=config.signal_yellow_s,
            )
            # Initial staggered spawn batch so map shows immediate realistic traffic.
            initial_spawn = min(self._target_active, max(6, int(self._target_active * 0.72)))
            for _ in range(initial_spawn * 2):
                if len(self._vehicles) >= initial_spawn:
                    break
                self._spawn_vehicle()
            self._record_history_point(force=True)
            return self.get_state(include_route_geometry=False)

    def pause(self) -> SimulationStateResponse:
        with self._lock:
            if self._status == "running":
                self._status = "paused"
            return self.get_state(include_route_geometry=False)

    def resume(self) -> SimulationStateResponse:
        with self._lock:
            if self._status == "paused":
                self._status = "running"
            return self.get_state(include_route_geometry=False)

    def stop(self) -> SimulationStateResponse:
        with self._lock:
            if self._status in ("running", "paused"):
                self._status = "stopped"
            return self.get_state(include_route_geometry=False)

    def reset(self) -> SimulationStateResponse:
        with self._lock:
            self._vehicles.clear()
            self._edge_vehicles.clear()
            self._edge_flow_recent.clear()
            for sig in self._signals.values():
                sig.reset_stats()
            self._status = "idle"
            self._sim_time_s = 0.0
            self._next_vehicle_num = 1
            self._total_generated = 0
            self._completed_count = 0
            self._completed_travel_times.clear()
            self._completed_wait_times.clear()
            self._last_history_t = -10.0
            self._history.clear()
            self._vehicle_type_totals.clear()
            return self.get_state(include_route_geometry=False)

    def step(self, steps: int = 1, *, allow_when_paused: bool = True) -> SimulationStateResponse:
        with self._lock:
            if self._graph is None:
                return self.get_state(include_route_geometry=False)
            if self._status == "idle":
                return self.get_state(include_route_geometry=False)
            if self._status == "completed" or self._status == "stopped":
                return self.get_state(include_route_geometry=False)
            if self._status == "paused" and not allow_when_paused:
                return self.get_state(include_route_geometry=False)

            for _ in range(max(1, min(60, steps))):
                if self._sim_time_s >= self._duration_s:
                    self._status = "completed"
                    break
                self._advance_one_tick()
            return self.get_state(include_route_geometry=False)

    def _advance_one_tick(self) -> None:
        assert self._graph is not None
        dt = self._step_size_s
        self._sim_time_s = round(self._sim_time_s + dt, 2)

        # Reset instantaneous intersection queue counters for this tick.
        for sig in self._signals.values():
            sig.queue_length = 0

        # Prune flow history window (last 60 s simulated time).
        cutoff = self._sim_time_s - 60.0
        for eid in list(self._edge_flow_recent.keys()):
            arr = [ts for ts in self._edge_flow_recent[eid] if ts >= cutoff]
            if arr:
                self._edge_flow_recent[eid] = arr
            else:
                del self._edge_flow_recent[eid]

        # Respawn up to target active fleet.
        deficit = self._target_active - len(self._vehicles)
        if deficit > 0:
            for _ in range(min(deficit, 4)):
                self._spawn_vehicle()

        completed_ids: list[str] = []
        edge_transitions: list[tuple[_ActiveVehicle, str, str | None]] = []

        # Update vehicles sorted back-to-front per edge for accurate car-following & queuing.
        for eid, veh_list in list(self._edge_vehicles.items()):
            edge = self._graph.edges[eid]
            veh_list.sort(key=lambda v: v.dist_on_edge_m, reverse=True)
            edge_speed_limit_mps = max(2.0, edge.speed_limit_kph / 3.6)
            edge_len = self._edge_cum_lengths[eid][-1]
            dest_sig = self._signals.get(edge.to_node)

            for idx, v in enumerate(veh_list):
                spec = VEHICLE_SPECS[v.vehicle_type]
                desired_speed = min(spec.max_speed_mps, edge_speed_limit_mps)

                # Compute distance to obstacle ahead (leader vehicle or red/yellow stop-line).
                gap_ahead = math.inf
                leader_speed = desired_speed
                if idx > 0:
                    leader = veh_list[idx - 1]
                    leader_spec = VEHICLE_SPECS[leader.vehicle_type]
                    gap_ahead = (
                        leader.dist_on_edge_m - v.dist_on_edge_m - leader_spec.length_m
                    )
                    leader_speed = leader.speed_mps

                stop_for_signal = False
                if dest_sig is not None and v.vehicle_type != "emergency":
                    sig_state = dest_sig.signal_for_edge(eid, self._sim_time_s)
                    dist_to_line = edge_len - v.dist_on_edge_m
                    if sig_state in ("red", "yellow") and 0.0 <= dist_to_line <= 22.0:
                        if sig_state == "red" or v.speed_mps < 6.5:
                            if dist_to_line - spec.min_gap_m < gap_ahead:
                                gap_ahead = max(0.0, dist_to_line - 2.0)
                                leader_speed = 0.0
                                stop_for_signal = True

                # IDM-inspired car following / acceleration calculation.
                safe_gap = spec.min_gap_m + v.speed_mps * 1.1
                if gap_ahead < safe_gap:
                    if gap_ahead <= spec.min_gap_m * 0.85:
                        accel = -spec.decel_mps2 * 1.4
                    else:
                        ratio = max(0.0, gap_ahead / max(0.5, safe_gap))
                        target_v = min(desired_speed, leader_speed * ratio)
                        accel = max(-spec.decel_mps2, (target_v - v.speed_mps) / dt)
                elif v.speed_mps < desired_speed:
                    accel = spec.accel_mps2 * (1.0 - (v.speed_mps / desired_speed) ** 2)
                else:
                    accel = -min(spec.decel_mps2 * 0.5, (v.speed_mps - desired_speed) / dt)

                v.speed_mps = max(0.0, min(desired_speed, v.speed_mps + accel * dt))
                # Prevent jumping past the vehicle immediately ahead.
                step_dist = v.speed_mps * dt
                if idx > 0:
                    leader = veh_list[idx - 1]
                    leader_spec = VEHICLE_SPECS[leader.vehicle_type]
                    max_dist = max(0.0, leader.dist_on_edge_m - leader_spec.length_m - spec.min_gap_m)
                    if v.dist_on_edge_m + step_dist > max_dist:
                        step_dist = max(0.0, max_dist - v.dist_on_edge_m)
                        v.speed_mps = step_dist / dt if dt > 0 else 0.0

                v.dist_on_edge_m += step_dist
                v.travel_time_s += dt

                # Track stopped / queued state and intersection metrics.
                if v.speed_mps < 0.8:
                    v.waiting_s += dt
                    if stop_for_signal and dest_sig is not None:
                        v.status = "stopped_signal"
                        dest_sig.queue_length += 1
                        dest_sig.total_wait_s += dt
                        dest_sig.wait_samples += 1
                    else:
                        v.status = "queued"
                        if dest_sig is not None and edge_len - v.dist_on_edge_m <= 45.0:
                            dest_sig.queue_length += 1
                else:
                    v.status = "moving"

                # Handle edge exit / transition to next route edge.
                if v.dist_on_edge_m >= edge_len:
                    overflow = v.dist_on_edge_m - edge_len
                    self._edge_flow_recent[eid].append(self._sim_time_s)
                    if dest_sig is not None:
                        dest_sig.throughput += 1
                    if v.edge_index + 1 >= len(v.route_edges):
                        v.status = "completed"
                        completed_ids.append(v.id)
                        edge_transitions.append((v, eid, None))
                    else:
                        next_eid = v.route_edges[v.edge_index + 1]
                        v.edge_index += 1
                        v.dist_on_edge_m = min(
                            overflow, self._edge_cum_lengths[next_eid][-1] * 0.5
                        )
                        edge_transitions.append((v, eid, next_eid))
                else:
                    lon, lat, heading = _interpolate_edge_pose(
                        edge.geometry, self._edge_cum_lengths[eid], v.dist_on_edge_m
                    )
                    v.lon = lon
                    v.lat = lat
                    v.heading_deg = heading
                    tail_rem = (
                        v.route_remaining_cache[v.edge_index + 1]
                        if v.edge_index + 1 < len(v.route_remaining_cache)
                        else 0.0
                    )
                    v.remaining_dist_m = max(0.0, (edge_len - v.dist_on_edge_m) + tail_rem)
                    est_spd = max(2.5, (v.speed_mps + desired_speed * 0.5) / 1.5)
                    v.eta_s = v.remaining_dist_m / est_spd

        # Apply edge transitions cleanly.
        for v, old_eid, new_eid in edge_transitions:
            if old_eid in self._edge_vehicles and v in self._edge_vehicles[old_eid]:
                self._edge_vehicles[old_eid].remove(v)
                if not self._edge_vehicles[old_eid]:
                    del self._edge_vehicles[old_eid]
            if new_eid is not None:
                self._edge_vehicles[new_eid].append(v)
                ne = self._graph.edges[new_eid]
                lon, lat, heading = _interpolate_edge_pose(
                    ne.geometry, self._edge_cum_lengths[new_eid], v.dist_on_edge_m
                )
                v.lon, v.lat, v.heading_deg = lon, lat, heading

        for vid in completed_ids:
            v = self._vehicles.pop(vid, None)
            if v is not None:
                self._completed_count += 1
                self._completed_travel_times.append(v.travel_time_s)
                self._completed_wait_times.append(v.waiting_s)
                if len(self._completed_travel_times) > 250:
                    self._completed_travel_times.pop(0)
                if len(self._completed_wait_times) > 250:
                    self._completed_wait_times.pop(0)

        self._record_history_point(force=False)

    def _compute_snapshots(
        self, include_route_geometry: bool = False
    ) -> tuple[
        SimulationOverviewMetrics,
        list[VehicleStateSnapshot],
        list[RoadTrafficSnapshot],
        dict[CongestionLevel, int],
    ]:
        vehicles_out: list[VehicleStateSnapshot] = []
        roads_out: list[RoadTrafficSnapshot] = []
        cong_dist: dict[CongestionLevel, int] = {
            "free": 0,
            "moderate": 0,
            "heavy": 0,
            "severe": 0,
        }
        if self._graph is None:
            return SimulationOverviewMetrics(), vehicles_out, roads_out, cong_dist

        speed_sum_kph = 0.0
        for v in self._vehicles.values():
            eid = v.route_edges[v.edge_index]
            edge = self._graph.edges[eid]
            spd_kph = round(v.speed_mps * 3.6, 1)
            speed_sum_kph += spd_kph
            vehicles_out.append(
                VehicleStateSnapshot(
                    id=v.id,
                    vehicle_type=v.vehicle_type,
                    status=v.status,  # type: ignore[arg-type]
                    current_edge_id=eid,
                    current_road_name=edge.name or edge.road_class,
                    origin_node=v.origin_node,
                    destination_node=v.destination_node,
                    lat=round(v.lat, 6),
                    lon=round(v.lon, 6),
                    heading_deg=round(v.heading_deg, 1),
                    speed_mps=round(v.speed_mps, 2),
                    speed_kph=spd_kph,
                    waiting_s=round(v.waiting_s, 1),
                    travel_time_s=round(v.travel_time_s, 1),
                    remaining_distance_m=round(v.remaining_dist_m, 1),
                    eta_s=round(v.eta_s, 1),
                    route_edge_ids=v.route_edges[v.edge_index :],
                    route_geometry=v.route_geometry if include_route_geometry else None,
                )
            )

        total_flow_vph = 0.0
        congested_edges = 0
        for eid, veh_list in self._edge_vehicles.items():
            edge = self._graph.edges[eid]
            count = len(veh_list)
            avg_spd_kph = sum(v.speed_mps * 3.6 for v in veh_list) / max(1, count)
            len_km = max(0.015, edge.length_m / 1000.0)
            density_vpk = count / len_km
            recent_exits = len(self._edge_flow_recent.get(eid, ()))
            flow_vph = recent_exits * 60.0  # 60s rolling window -> veh/hr
            total_flow_vph += flow_vph
            # Utilization combines density relative to jam spacing (~125 veh/km/lane) and flow.
            jam_cap = max(3.0, (edge.length_m / 7.5) * edge.lanes)
            util = min(1.0, max(count / jam_cap, flow_vph / max(100.0, edge.capacity_vph)))
            speed_ratio = avg_spd_kph / max(5.0, edge.speed_limit_kph)
            cong = _classify_congestion(speed_ratio, util)
            cong_dist[cong] += 1
            if cong in ("heavy", "severe"):
                congested_edges += 1
            queue_len = sum(1 for v in veh_list if v.speed_mps < 0.8)
            roads_out.append(
                RoadTrafficSnapshot(
                    edge_id=eid,
                    name=edge.name or edge.road_class,
                    road_class=edge.road_class,
                    geometry=edge.geometry,
                    length_m=edge.length_m,
                    lanes=edge.lanes,
                    speed_limit_kph=edge.speed_limit_kph,
                    vehicle_count=count,
                    avg_speed_kph=round(avg_spd_kph, 1),
                    density_vpk=round(density_vpk, 1),
                    capacity_vph=edge.capacity_vph,
                    utilization=round(util, 3),
                    congestion_level=cong,
                    queue_length=queue_len,
                    is_oneway=edge.is_oneway,
                )
            )

        # Include unpopulated edges as "free" in congestion distribution summary.
        cong_dist["free"] += max(0, len(self._graph.edges) - len(self._edge_vehicles))
        roads_out.sort(key=lambda r: (r.utilization, r.queue_length, r.vehicle_count), reverse=True)

        avg_speed_all = round(speed_sum_kph / len(vehicles_out), 1) if vehicles_out else 0.0
        avg_tt = (
            round(sum(self._completed_travel_times) / len(self._completed_travel_times), 1)
            if self._completed_travel_times
            else (
                round(sum(v.travel_time_s for v in self._vehicles.values()) / len(self._vehicles), 1)
                if self._vehicles
                else 0.0
            )
        )
        avg_wait = (
            round(sum(self._completed_wait_times) / len(self._completed_wait_times), 1)
            if self._completed_wait_times
            else (
                round(sum(v.waiting_s for v in self._vehicles.values()) / len(self._vehicles), 1)
                if self._vehicles
                else 0.0
            )
        )
        max_q = max((s.queue_length for s in self._signals.values()), default=0)
        cong_ratio = round(congested_edges / max(1, len(roads_out)), 3) if roads_out else 0.0

        overview = SimulationOverviewMetrics(
            active_vehicles=len(vehicles_out),
            total_generated_vehicles=self._total_generated,
            completed_vehicles=self._completed_count,
            avg_speed_kph=avg_speed_all,
            avg_travel_time_s=avg_tt,
            avg_wait_s=avg_wait,
            congested_edge_count=congested_edges,
            total_flow_vph=round(total_flow_vph, 1),
            congestion_ratio=cong_ratio,
            max_queue_length=max_q,
        )
        return overview, vehicles_out, roads_out, cong_dist

    def _record_history_point(self, *, force: bool = False) -> None:
        if not force and (self._sim_time_s - self._last_history_t) < 2.0:
            return
        self._last_history_t = self._sim_time_s
        overview, _, _, _ = self._compute_snapshots(include_route_geometry=False)
        self._history.append(
            TrafficAnalyticsPoint(
                sim_time_s=self._sim_time_s,
                avg_speed_kph=overview.avg_speed_kph,
                active_vehicles=overview.active_vehicles,
                completed_vehicles=overview.completed_vehicles,
                traffic_flow_vph=overview.total_flow_vph,
                congestion_ratio=overview.congestion_ratio,
                avg_travel_time_s=overview.avg_travel_time_s,
                avg_wait_s=overview.avg_wait_s,
                max_queue_length=overview.max_queue_length,
            )
        )
        if len(self._history) > 360:
            self._history.pop(0)

    def get_state(self, *, include_route_geometry: bool = False) -> SimulationStateResponse:
        with self._lock:
            overview, vehicles, roads, _ = self._compute_snapshots(
                include_route_geometry=include_route_geometry
            )
            intersections = [
                sig.snapshot(self._sim_time_s) for sig in self._signals.values()
            ]
            return SimulationStateResponse(
                status=self._status,
                engine="native",
                data_label="simulated",
                sim_time_s=self._sim_time_s,
                duration_s=self._duration_s,
                step_size_s=self._step_size_s,
                seed=self._seed,
                demand_level=self._demand_level,
                overview=overview,
                vehicles=vehicles,
                roads=roads[:120],
                intersections=intersections,
            )

    def get_analytics(self) -> TrafficAnalyticsResponse:
        with self._lock:
            overview, _, roads, cong_dist = self._compute_snapshots(include_route_geometry=False)
            intersections = sorted(
                (sig.snapshot(self._sim_time_s) for sig in self._signals.values()),
                key=lambda s: (s.queue_length, s.avg_wait_s, s.throughput),
                reverse=True,
            )
            vt_dist: dict[VehicleType, int] = {
                "car": self._vehicle_type_totals.get("car", 0),
                "motorcycle": self._vehicle_type_totals.get("motorcycle", 0),
                "bus": self._vehicle_type_totals.get("bus", 0),
                "truck": self._vehicle_type_totals.get("truck", 0),
                "emergency": self._vehicle_type_totals.get("emergency", 0),
            }
            return TrafficAnalyticsResponse(
                data_label="simulated",
                status=self._status,
                sim_time_s=self._sim_time_s,
                seed=self._seed,
                demand_level=self._demand_level,
                overview=overview,
                history=list(self._history),
                congestion_distribution=cong_dist,
                vehicle_type_distribution=vt_dist,
                top_congested_roads=roads[:12],
                top_queue_intersections=intersections[:12],
            )
