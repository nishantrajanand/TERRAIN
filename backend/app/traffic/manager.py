"""Singleton traffic runtime manager coordinating road graph, simulation, and SUMO."""

from __future__ import annotations

import threading

from app.schemas.traffic import (
    RouteRequest,
    RouteResponse,
    SimulationStartRequest,
    SimulationStateResponse,
    TrafficAnalyticsResponse,
    TrafficNetworkBuildRequest,
    TrafficNetworkSummary,
    TrafficStatusResponse,
)
from app.traffic.road_graph import RoadGraph, build_road_graph
from app.traffic.routing import find_route
from app.traffic.simulation import TrafficSimulationEngine
from app.traffic.sumo_adapter import detect_sumo_availability

APPROVED_TRAFFIC_AI_TOOLS = [
    "get_traffic_overview",
    "get_congested_roads",
    "get_longest_queue_intersection",
    "set_traffic_demand",
    "compare_demand_scenarios",
]


class TrafficManager:
    """Thread-safe coordinator for the active TERRAIN traffic simulation session."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._graph: RoadGraph | None = None
        self._engine = TrafficSimulationEngine()

    def get_status(self) -> TrafficStatusResponse:
        with self._lock:
            sumo = detect_sumo_availability()
            summary = self._graph.summary() if self._graph is not None else None
            return TrafficStatusResponse(
                module="traffic",
                active_engine="native",
                sumo=sumo,
                network_built=bool(summary and summary.built),
                network_summary=summary,
                simulation_status=self._engine.status,
                sim_time_s=self._engine.sim_time_s,
                approved_ai_tools=list(APPROVED_TRAFFIC_AI_TOOLS),
            )

    def build_network(self, request: TrafficNetworkBuildRequest) -> TrafficNetworkSummary:
        graph = build_road_graph(
            request.roads,
            bridges=request.bridges,
            location_name=request.location_name,
        )
        with self._lock:
            self._graph = graph
            self._engine.set_graph(graph)
            return graph.summary()

    def get_network_summary(self) -> TrafficNetworkSummary:
        with self._lock:
            if self._graph is None:
                return TrafficNetworkSummary(built=False)
            return self._graph.summary()

    def compute_route(self, request: RouteRequest) -> RouteResponse:
        with self._lock:
            if self._graph is None:
                return RouteResponse(
                    reachable=False,
                    origin_node=request.origin_node,
                    destination_node=request.destination_node,
                    mode=request.mode,
                    message="No road network built yet. Build the road network first.",
                )
            delay_fn = None
            if request.use_live_congestion:
                snap = self._engine.get_state()
                by_edge = {r.edge_id: r for r in snap.roads}

                def _delay(eid: str) -> float:
                    r = by_edge.get(eid)
                    if r is None:
                        return 1.0
                    return 1.0 + r.utilization * 2.5

                delay_fn = _delay

            return find_route(
                self._graph,
                request.origin_node,
                request.destination_node,
                mode=request.mode,
                restricted_edges=set(request.restricted_edges),
                edge_delay_multiplier=delay_fn,
            )

    def start_simulation(self, request: SimulationStartRequest) -> SimulationStateResponse:
        with self._lock:
            return self._engine.start(request)

    def pause_simulation(self) -> SimulationStateResponse:
        with self._lock:
            return self._engine.pause()

    def resume_simulation(self) -> SimulationStateResponse:
        with self._lock:
            return self._engine.resume()

    def stop_simulation(self) -> SimulationStateResponse:
        with self._lock:
            return self._engine.stop()

    def step_simulation(self, steps: int = 1) -> SimulationStateResponse:
        with self._lock:
            return self._engine.step(steps, allow_when_paused=True)

    def reset_simulation(self) -> SimulationStateResponse:
        with self._lock:
            return self._engine.reset()

    def get_simulation_state(self, *, include_route_geometry: bool = False) -> SimulationStateResponse:
        with self._lock:
            return self._engine.get_state(include_route_geometry=include_route_geometry)

    def get_analytics(self) -> TrafficAnalyticsResponse:
        with self._lock:
            return self._engine.get_analytics()


_singleton: TrafficManager | None = None
_singleton_lock = threading.Lock()


def get_traffic_manager() -> TrafficManager:
    global _singleton
    if _singleton is None:
        with _singleton_lock:
            if _singleton is None:
                _singleton = TrafficManager()
    return _singleton
