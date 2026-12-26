"""Intersection signal controllers (explicitly marked simulated timings)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from app.schemas.traffic import IntersectionSignalState, SignalState
from app.traffic.road_graph import RoadGraph


def _phase_for_heading(heading_deg: float) -> str:
    """Assign incoming approach to Phase A (N-S corridor) or Phase B (E-W corridor)."""
    h = heading_deg % 180.0
    return "A" if (h < 45.0 or h >= 135.0) else "B"


@dataclass
class IntersectionController:
    intersection_id: str
    lat: float
    lon: float
    green_s: float
    yellow_s: float
    all_red_s: float
    phase_offset_s: float
    incoming_phase: dict[str, str]
    queue_length: int = 0
    total_wait_s: float = 0.0
    wait_samples: int = 0
    throughput: int = 0

    @property
    def cycle_s(self) -> float:
        return 2.0 * (self.green_s + self.yellow_s + self.all_red_s)

    def states_at(self, sim_time_s: float) -> tuple[SignalState, SignalState, float]:
        cycle = self.cycle_s
        t = (sim_time_s + self.phase_offset_s) % cycle
        half = self.green_s + self.yellow_s + self.all_red_s
        if t < self.green_s:
            return "green", "red", round(self.green_s - t, 1)
        if t < self.green_s + self.yellow_s:
            return "yellow", "red", round(self.green_s + self.yellow_s - t, 1)
        if t < half:
            return "red", "red", round(half - t, 1)
        tb = t - half
        if tb < self.green_s:
            return "red", "green", round(self.green_s - tb, 1)
        if tb < self.green_s + self.yellow_s:
            return "red", "yellow", round(self.green_s + self.yellow_s - tb, 1)
        return "red", "red", round(half - tb, 1)

    def signal_for_edge(self, edge_id: str, sim_time_s: float) -> SignalState:
        pa, pb, _ = self.states_at(sim_time_s)
        phase = self.incoming_phase.get(edge_id, "A")
        return pa if phase == "A" else pb

    def reset_stats(self) -> None:
        self.queue_length = 0
        self.total_wait_s = 0.0
        self.wait_samples = 0
        self.throughput = 0

    def snapshot(self, sim_time_s: float) -> IntersectionSignalState:
        pa, pb, rem = self.states_at(sim_time_s)
        avg_wait = round(self.total_wait_s / self.wait_samples, 1) if self.wait_samples > 0 else 0.0
        return IntersectionSignalState(
            intersection_id=self.intersection_id,
            lat=self.lat,
            lon=self.lon,
            phase_a_state=pa,
            phase_b_state=pb,
            cycle_remaining_s=rem,
            queue_length=self.queue_length,
            avg_wait_s=avg_wait,
            throughput=self.throughput,
            timing_source="simulated",
        )


def build_intersection_controllers(
    graph: RoadGraph,
    *,
    green_s: float = 22.0,
    yellow_s: float = 3.0,
    all_red_s: float = 1.5,
    max_signals: int = 80,
) -> dict[str, IntersectionController]:
    """Create deterministic simulated traffic signal controllers for major intersections."""
    candidates = [n for n in graph.nodes.values() if n.has_signal]
    candidates.sort(key=lambda n: (n.in_degree + n.out_degree, n.id), reverse=True)
    controllers: dict[str, IntersectionController] = {}
    cycle = 2.0 * (green_s + yellow_s + all_red_s)

    for node in candidates[:max_signals]:
        incoming_phase: dict[str, str] = {}
        for eid in graph.in_adj.get(node.id, ()):
            e = graph.edges[eid]
            incoming_phase[eid] = _phase_for_heading(graph.edge_heading_deg(e, at_start=False))
        # Deterministic phase offset derived from node ID (reproducible across runs).
        digest = hashlib.blake2b(node.id.encode("utf-8"), digest_size=2).digest()
        offset = (int.from_bytes(digest, "big") / 65535.0) * cycle
        controllers[node.id] = IntersectionController(
            intersection_id=node.id,
            lat=node.lat,
            lon=node.lon,
            green_s=green_s,
            yellow_s=yellow_s,
            all_red_s=all_red_s,
            phase_offset_s=offset,
            incoming_phase=incoming_phase,
        )
    return controllers
