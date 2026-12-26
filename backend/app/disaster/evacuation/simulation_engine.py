"""Step 6.5.4: deterministic queue-based evacuation engine (no service or TrafficManager access).

Each directed edge is a FIFO queue with
  * free-flow traversal time = length / speed limit x hazard delay multiplier,
  * an exit headway of 3600 / capacity_vph seconds (ESTIMATED capacity),
  * room for floor(lanes x length / 7.5 m) vehicles, at least one (ESTIMATED storage),
so queues and spillback emerge from demand exceeding throughput. Events inside a timestep are
processed in time order, so the timestep sets the reporting resolution, not the travel times.
"""

from __future__ import annotations

import heapq
import math
import random
from collections import deque
from dataclasses import dataclass, field

from app.disaster.evacuation.allocation_routing import slice_polyline_between
from app.disaster.evacuation.simulation_schemas import VEHICLE_SPACE_M, SimulationConfig


@dataclass(frozen=True)
class Segment:
    edge_id: str
    start_t: float
    end_t: float
    length_m: float
    free_s: float


@dataclass(frozen=True)
class EdgeSpec:
    edge_id: str
    from_node: str
    to_node: str
    geometry: tuple
    length_m: float
    lanes: int
    speed_limit_kph: float
    capacity_vph: float
    speed_status: str
    lanes_status: str


@dataclass(frozen=True)
class RoutePlan:
    route_id: str
    zone_id: str
    cohort_id: str | None
    shelter_id: str
    segments: tuple[Segment, ...]
    persons: int
    vehicles: int


@dataclass(frozen=True)
class SimulationInputs:
    """Immutable copy of one validated allocation."""

    routes: tuple[RoutePlan, ...]
    edges: dict[str, EdgeSpec]
    blocked_edges: frozenset[str]
    release_schedules: dict[tuple[str, str | None], tuple]  # (start_s, end_s, fraction) bins
    shelters: dict[str, tuple[str, int]]  # shelter_id -> (name, capacity_persons)
    cohort_persons: dict[tuple[str, str | None], int]  # total known persons, allocated or not
    cohort_vehicles: dict[tuple[str, str | None], int]  # likewise for vehicles


@dataclass
class Vehicle:
    vehicle_id: str
    route: int
    persons: int
    release_s: float
    seg: int = 0
    ready_s: float = 0.0  # earliest time it can leave the current segment
    entered_s: float = 0.0
    depart_s: float | None = None
    arrive_s: float | None = None


@dataclass
class _Edge:
    headway_s: float
    storage: int
    queue: deque = field(default_factory=deque)  # vehicle indexes on the edge
    origin: deque = field(default_factory=deque)  # released, waiting to enter
    next_exit_s: float = 0.0
    delay_s: float = 0.0
    max_queue: int = 0
    exits: int = 0


def release_times(count: int, schedule: tuple) -> list[float]:
    """Spread `count` departures over the cohort's release bins, in order."""
    out: list[float] = []
    cum, done = 0.0, 0
    for i, (start, end, fraction) in enumerate(schedule):
        cum += fraction
        upto = count if i == len(schedule) - 1 else min(count, round(cum * count))
        n = upto - done
        out.extend(start + j * (end - start) / n for j in range(n))
        done = upto
    return out if schedule else [0.0] * count


def validate_inputs(inputs: SimulationInputs) -> None:
    """Refuse routes that are blocked, discontinuous or against an edge's direction."""
    for route in inputs.routes:
        prev = None
        for i, seg in enumerate(route.segments):
            if seg.edge_id in inputs.blocked_edges:
                raise ValueError(f"Route {route.route_id} uses blocked edge {seg.edge_id}.")
            edge = inputs.edges[seg.edge_id]
            if prev is not None and prev.to_node != edge.from_node:
                raise ValueError(f"Route {route.route_id} is not a continuous directed path.")
            if seg.end_t < seg.start_t or (i and seg.start_t != 0.0):
                raise ValueError(f"Route {route.route_id} travels an edge backwards.")
            prev = edge
    per_shelter: dict[str, int] = {}
    for route in inputs.routes:
        per_shelter[route.shelter_id] = per_shelter.get(route.shelter_id, 0) + route.persons
    for shelter_id, persons in per_shelter.items():
        if persons > inputs.shelters[shelter_id][1]:
            raise ValueError(f"Allocation exceeds the capacity of shelter {shelter_id}.")


class EvacuationSimulation:
    def __init__(self, inputs: SimulationInputs, config: SimulationConfig) -> None:
        validate_inputs(inputs)
        self.inputs = inputs
        self.config = config
        self.step_count = 0
        self.time_s = 0.0
        self.end_reason: str | None = None
        self.events: deque = deque(maxlen=config.max_events)
        self.event_count = 0
        self.arrived = 0
        self.occupancy = {sid: 0 for sid in inputs.shelters}
        self.edges: dict[str, _Edge] = {}
        for eid in sorted({s.edge_id for r in inputs.routes for s in r.segments}):
            e = inputs.edges[eid]
            self.edges[eid] = _Edge(
                headway_s=3600.0 / e.capacity_vph,
                storage=max(1, int(e.lanes * e.length_m // VEHICLE_SPACE_M)),
            )
        self.vehicles = self._build_vehicles()
        self._heap: list = []  # (time, order, kind, key)
        self._order = 0
        self._waiting: dict[str, dict] = {}  # full edge -> actors blocked on it, oldest first
        for i, v in enumerate(self.vehicles):
            self._push(v.release_s, "release", i)

    def _build_vehicles(self) -> list[Vehicle]:
        by_cohort: dict[tuple, list[tuple[int, int]]] = {}
        for ri, route in enumerate(self.inputs.routes):
            share, extra = divmod(route.persons, route.vehicles)
            by_cohort.setdefault((route.zone_id, route.cohort_id), []).extend(
                (ri, share + (1 if k < extra else 0)) for k in range(route.vehicles)
            )
        rows = []
        for key in sorted(by_cohort, key=lambda k: (k[0], k[1] or "")):
            seats = by_cohort[key]
            rng = random.Random(f"{self.config.seed}:{key[0]}:{key[1]}")
            rng.shuffle(seats)
            times = release_times(len(seats), self.inputs.release_schedules.get(key, ()))
            rows.extend((t, rng.random(), ri, persons) for t, (ri, persons) in zip(times, seats))
        rows.sort(key=lambda r: (r[0], r[1]))  # seed decides who goes first at equal times
        return [
            Vehicle(vehicle_id=f"v-{i + 1:05d}", route=ri, persons=persons, release_s=t)
            for i, (t, _, ri, persons) in enumerate(rows)
        ]

    # ---- event machinery ----
    def _push(self, at: float, kind: str, key) -> None:
        self._order += 1
        heapq.heappush(self._heap, (at, self._order, kind, key))

    def _log(self, at: float, kind: str, **data) -> None:
        self.event_count += 1
        self.events.append({"seq": self.event_count, "t_s": round(at, 3), "type": kind, **data})

    def log_lifecycle(self, kind: str) -> None:
        self._log(self.time_s, kind)

    def _enter(self, vi: int, eid: str, at: float) -> None:
        v = self.vehicles[vi]
        seg = self.inputs.routes[v.route].segments[v.seg]
        v.entered_s, v.ready_s = at, at + seg.free_s
        edge = self.edges[eid]
        edge.queue.append(vi)
        if len(edge.queue) == 1:
            self._push(max(v.ready_s, edge.next_exit_s), "exit", eid)

    def _arrive(self, vi: int, at: float) -> None:
        v = self.vehicles[vi]
        shelter_id = self.inputs.routes[v.route].shelter_id
        if v.arrive_s is not None:
            raise RuntimeError(f"Duplicate arrival of {v.vehicle_id}.")
        v.arrive_s = at
        self.arrived += 1
        self.occupancy[shelter_id] += v.persons
        if self.occupancy[shelter_id] > self.inputs.shelters[shelter_id][1]:
            raise RuntimeError(f"Shelter capacity exceeded: {shelter_id}.")
        self._log(at, "arrived", vehicle_id=v.vehicle_id, shelter_id=shelter_id)

    def _depart(self, vi: int, at: float) -> None:
        v = self.vehicles[vi]
        if v.depart_s is not None:
            raise RuntimeError(f"Duplicate dispatch of {v.vehicle_id}.")
        v.depart_s = at
        self._log(at, "dispatched", vehicle_id=v.vehicle_id)

    def _try_insert(self, eid: str, at: float) -> None:
        edge = self.edges[eid]
        while edge.origin:
            if len(edge.queue) >= edge.storage:
                self._waiting.setdefault(eid, {})[("insert", eid)] = None
                return
            vi = edge.origin.popleft()
            self._depart(vi, at)
            self._enter(vi, eid, at)

    def _try_exit(self, eid: str, at: float) -> None:
        edge = self.edges[eid]
        vi = edge.queue[0]
        v = self.vehicles[vi]
        segments = self.inputs.routes[v.route].segments
        nxt = segments[v.seg + 1].edge_id if v.seg + 1 < len(segments) else None
        if nxt is not None and nxt != eid and len(self.edges[nxt].queue) >= self.edges[nxt].storage:
            self._waiting.setdefault(nxt, {})[("exit", eid)] = None
            return
        edge.queue.popleft()
        edge.delay_s += at - v.ready_s
        edge.exits += 1
        edge.next_exit_s = at + edge.headway_s
        if nxt is None:
            self._arrive(vi, at)
        else:
            v.seg += 1
            self._enter(vi, nxt, at)
        if edge.queue and not (nxt == eid and len(edge.queue) == 1):
            self._push(max(self.vehicles[edge.queue[0]].ready_s, edge.next_exit_s), "exit", eid)
        for kind, key in self._waiting.pop(eid, {}):  # a slot opened: wake in blocking order
            if kind == "exit":
                head = self.vehicles[self.edges[key].queue[0]]
                self._push(max(at, head.ready_s, self.edges[key].next_exit_s), "exit", key)
            else:
                self._push(at, "insert", key)

    def _release(self, vi: int, at: float) -> None:
        segments = self.inputs.routes[self.vehicles[vi].route].segments
        if not segments:  # already at the shelter access point
            self._depart(vi, at)
            self._arrive(vi, at)
            return
        eid = segments[0].edge_id
        self.edges[eid].origin.append(vi)
        if ("insert", eid) not in self._waiting.get(eid, {}):
            self._try_insert(eid, at)

    # ---- public API ----
    @property
    def done(self) -> bool:
        return self.end_reason is not None

    def step(self) -> None:
        if self.done:
            return
        target = min((self.step_count + 1) * self.config.timestep_s, self.config.max_duration_s)
        while self._heap and self._heap[0][0] <= target:
            at, _, kind, key = heapq.heappop(self._heap)
            if kind == "release":
                self._release(key, at)
            elif kind == "insert":
                self._try_insert(key, at)
            else:
                self._try_exit(key, at)
        self.step_count += 1
        self.time_s = target
        for edge in self.edges.values():
            queued = len(edge.origin) + sum(1 for i in edge.queue if self.vehicles[i].ready_s <= target)
            edge.max_queue = max(edge.max_queue, queued)
        if self.arrived == len(self.vehicles):
            self.end_reason = "all_arrived"
        elif not self._heap:
            self.end_reason = "gridlock"  # nothing can ever move again
        elif target >= self.config.max_duration_s:
            self.end_reason = "time_limit"
        if self.end_reason:
            self._log(target, "completed", reason=self.end_reason)

    def queue_lengths(self) -> dict[str, int]:
        out = {}
        for eid, edge in self.edges.items():
            n = len(edge.origin) + sum(1 for i in edge.queue if self.vehicles[i].ready_s <= self.time_s)
            if n:
                out[eid] = n
        return out

    def position(self, vi: int) -> dict | None:
        """[lon, lat] of a vehicle currently on an edge."""
        v = self.vehicles[vi]
        if v.depart_s is None or v.arrive_s is not None:
            return None
        seg = self.inputs.routes[v.route].segments[v.seg]
        span = v.ready_s - v.entered_s
        frac = 1.0 if span <= 0 else max(0.0, min(1.0, (self.time_s - v.entered_s) / span))
        t = seg.start_t + (seg.end_t - seg.start_t) * frac
        line = slice_polyline_between(list(self.inputs.edges[seg.edge_id].geometry), seg.start_t, t)
        return {"edge_id": seg.edge_id, "coord": line[-1] if line else None}


def travel_stats(values: list[float]) -> dict:
    if not values:
        return {"count": 0, "average_s": None, "max_s": None}
    return {"count": len(values), "average_s": round(math.fsum(values) / len(values), 2),
            "max_s": round(max(values), 2)}
