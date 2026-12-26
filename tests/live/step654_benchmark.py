"""Benchmark the evacuation simulation on a SYNTHETIC grid. Run from backend/:
    python ../tests/live/step654_benchmark.py
"""
import statistics
import sys
import time
import tracemalloc
from pathlib import Path

sys.path[:0] = [".", str(Path(__file__).resolve().parents[1] / "backend")]

from app.disaster.evacuation.simulation_schemas import SimulationConfig, SimulationStepRequest  # noqa: E402
from app.disaster.evacuation.simulation_service import EvacuationSimulationService  # noqa: E402
from app.schemas.traffic import TrafficNetworkInputRoad  # noqa: E402
from test_step6535_release_gate import (  # noqa: E402
    DemandZoneInput, EvacuationConfigureRequest, EvacuationDemandRequest, EvacuationSheltersRequest,
    IncidentConfig, ShelterInput, _mk, _stack, build_road_graph,
)


def grid(n):
    step = 0.001
    at = lambda i, j: [73.840 + i * step * 10 / n, 18.510 + j * step * 10 / n]
    roads = []
    for i in range(n):
        for name, line in (("h", [at(k, i) for k in range(n)]), ("v", [at(i, k) for k in range(n)])):
            for k in range(n - 1):
                roads.append(TrafficNetworkInputRoad(id=f"{name}{i}_{k}", name="r", category="residential",
                                                     coordinates=[line[k], line[k + 1]]))
    return build_road_graph(roads, location_name="Pune"), at


def world(n, cars):
    manager, _, _, _, ev = _stack()
    graph, at = grid(n)
    sid = _mk(manager, "EVACUATION", "Evac").scenario_id
    # A manual zone far from the grid: every road screens as covered and passable.
    ev.configure(sid, EvacuationConfigureRequest(incident=IncidentConfig(
        incident_type="OTHER", manual_circle={"center_lat": 18.9, "center_lon": 74.2, "radius_m": 10.0})))
    ev.assess_roads(sid, graph)
    ev.set_demand(sid, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id=f"z{i}", name=f"z{i}", center_lat=at(0, i * 2)[1], center_lon=at(0, i * 2)[0],
                        vehicle_count=cars // 4) for i in range(4)]))
    ev.set_shelters(sid, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id=f"s{i}", name=f"s{i}", lat=at(n - 1, i * 3)[1], lon=at(n - 1, i * 3)[0],
                     capacity_persons=cars, operational_status="OPEN") for i in range(3)]), graph)
    res = ev.run_allocation(sid, graph)
    assert res.summary.allocated_vehicles == cars, res.summary
    return EvacuationSimulationService(ev), sid, graph


def run(n, cars):
    svc, sid, graph = world(n, cars)
    cfg = SimulationConfig(max_vehicles=5000, max_events=20000)
    t0 = time.perf_counter()
    svc.configure(sid, graph, cfg)
    init_ms = (time.perf_counter() - t0) * 1000
    svc.start(sid, graph)
    eng = svc._sessions[sid].sim
    ticks, t0 = [], time.perf_counter()
    while not eng.done:
        a = time.perf_counter()
        eng.step()
        ticks.append((time.perf_counter() - a) * 1000)
    total_ms = (time.perf_counter() - t0) * 1000
    events, end, sim_s = eng.event_count, eng.end_reason, eng.time_s

    svc.reset(sid, graph)
    svc.start(sid, graph)
    api = []
    for _ in range(5):
        a = time.perf_counter()
        svc.step(sid, graph, SimulationStepRequest(steps=1))
        api.append((time.perf_counter() - a) * 1000)

    tracemalloc.start()
    svc.pause(sid, graph)
    svc.configure(sid, graph, cfg)
    e2 = svc._sessions[sid].sim
    while not e2.done:
        e2.step()
    peak = tracemalloc.get_traced_memory()[1] / 1e6
    tracemalloc.stop()
    print(f"{cars:5d} veh {len(graph.edges):6d} edges | init {init_ms:7.1f} ms | tick med "
          f"{statistics.median(ticks):.3f} max {max(ticks):.2f} ms | run {total_ms:7.1f} ms for {sim_s:.0f} s "
          f"sim ({end}) | one-step request {statistics.median(api):6.1f} ms | peak {peak:5.1f} MB | events {events}")


for size in (17, 51):
    for cars in (100, 500, 1000, 5000):
        run(size, cars)
