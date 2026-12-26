"""Step 6.5.4: evacuation simulation. SYNTHETIC road, demand and hazard fixtures."""
import math
import random
import threading

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.v1.endpoints import disaster as api
from app.disaster.evacuation.simulation_engine import (
    EdgeSpec, EvacuationSimulation, RoutePlan, Segment, SimulationInputs, release_times,
)
from app.disaster.evacuation.simulation_schemas import SimulationConfig, SimulationStepRequest
from app.disaster.evacuation.simulation_service import EvacuationSimulationService
from app.disaster.lifecycle import InvalidTransitionError
from app.disaster.manager import ResourceLimitError, ScenarioNotFoundError
from app.main import create_app
from app.schemas.traffic import TrafficNetworkInputRoad
from app.traffic.manager import get_traffic_manager
from test_step6535_release_gate import (
    LAT, DemandZoneInput, EvacuationConfigureRequest, EvacuationDemandRequest,
    EvacuationSheltersRequest, IncidentConfig, ShelterInput, _attach_flood, _mk, _stack,
    build_road_graph,
)

END = 73.853


def road(rid, a, b, oneway="yes", maxspeed="36", category="residential", lanes=1):
    return TrafficNetworkInputRoad(id=rid, name=rid, category=category, oneway=oneway,
                                   maxspeed=maxspeed, lanes=lanes, coordinates=[[a, LAT], [b, LAT]])


ROADS = [road("a", 73.850, 73.851), road("b", 73.851, 73.852), road("c", 73.852, END)]


class World:
    def __init__(self, roads=ROADS, demand=None, shelters=((END, 100),), closures=()):
        self.manager, self.flood, self.fire, self.eq, self.evac = _stack()
        self.graph = build_road_graph(roads, location_name="Pune")
        self.flood_id = _mk(self.manager, "FLOOD", "Flood").scenario_id
        _attach_flood(self.flood, self.flood_id, [0.0] * 16)
        self.sid = _mk(self.manager, "EVACUATION", "Evac").scenario_id
        self.evac.configure(self.sid, EvacuationConfigureRequest(
            incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=self.flood_id)))
        self.evac.assess_roads(self.sid, self.graph)
        if closures:
            self.close(*closures)
        self.set_demand(demand or {"vehicle_count": 10, "persons_per_vehicle": 2.0})
        self.shelter_list = list(shelters)
        self.set_shelters(self.shelter_list)
        self.result = self.evac.run_allocation(self.sid, self.graph)
        self.sim = EvacuationSimulationService(self.evac)

    def close(self, *road_ids):
        from app.disaster.evacuation.schemas import EvacuationClosuresRequest
        ids = [e for e in self.graph.edges if e.split(":")[1] in road_ids]
        self.evac.update_closures(self.sid, EvacuationClosuresRequest(edge_ids=ids, action="close"), self.graph)

    def set_demand(self, demand):
        self.evac.set_demand(self.sid, EvacuationDemandRequest(zones=[DemandZoneInput(
            zone_id="z", name="z", center_lat=LAT, center_lon=73.850, **demand)]))

    def set_shelters(self, shelters):
        self.evac.set_shelters(self.sid, EvacuationSheltersRequest(shelters=[
            ShelterInput(shelter_id=f"s{i}", name=f"s{i}", lat=LAT, lon=lon, capacity_persons=cap,
                         operational_status="OPEN") for i, (lon, cap) in enumerate(shelters)]), self.graph)

    def call(self, name, *args, **kw):
        return getattr(self.sim, name)(self.sid, self.graph, *args, **kw)

    def start(self, **config):
        self.call("configure", SimulationConfig(**config))
        self.call("start")
        return self

    def run(self):
        while (state := self.call("step", SimulationStepRequest(steps=3600)))["status"] == "running":
            pass
        return state

    @property
    def engine(self):
        return self.sim._sessions[self.sid].sim


def arrivals(world):
    return [e["t_s"] for e in world.call("events", limit=2000)["events"] if e["type"] == "arrived"]


def assert_invariants(world):
    eng, a = world.engine, world.call("analytics")
    p, d = a["progress"], a["demand"]
    assert 0 <= p["arrived_vehicles"] <= p["dispatched_vehicles"] <= d["allocated_vehicles"]
    assert p["vehicles_in_transit"] == p["dispatched_vehicles"] - p["arrived_vehicles"]
    assert p["persons_evacuated"] + p["persons_remaining"] == d["total_persons"]
    assert sum(s["occupancy_persons"] for s in a["shelters"]) == p["persons_evacuated"]
    assert all(s["occupancy_persons"] + s["inbound_persons"] <= s["capacity_persons"] for s in a["shelters"])
    for key in ("zones", "cohorts"):
        assert sum(r["persons_evacuated"] for r in a[key]) == p["persons_evacuated"]
        assert sum(r["total_persons"] for r in a[key]) == d["total_persons"]
        assert sum(r["unallocated_persons"] for r in a[key]) == d["unallocated_persons"]
        assert sum(r["unallocated_vehicles"] for r in a[key]) == d["unallocated_vehicles"]
    for edge in eng.edges.values():
        assert len(edge.queue) <= edge.storage
    on_network = [i for e in eng.edges.values() for i in (*e.queue, *e.origin)]
    assert len(on_network) == len(set(on_network))
    for v in eng.vehicles:
        assert v.depart_s is None or v.depart_s >= v.release_s >= 0
        assert v.arrive_s is None or v.arrive_s >= v.depart_s


# ---- determinism, timestep, travel time, capacity ----
def test_replay_and_reset_are_identical():
    w = World(demand={"vehicle_count": 20, "persons_per_vehicle": 2.5}).start(seed=7)
    first = (w.run(), w.call("events", limit=2000), w.call("analytics"))
    w.call("reset")
    assert w.call("state")["sim_time_s"] == 0 and w.call("state")["vehicles_waiting"] == 20
    w.call("start")
    assert (w.run(), w.call("events", limit=2000), w.call("analytics")) == first


def test_splitting_steps_across_requests_changes_nothing():
    a, b = World().start(), World().start()
    a.run()
    while b.call("step", SimulationStepRequest(steps=1))["status"] == "running":
        pass
    assert list(a.engine.events) == list(b.engine.events)


def test_travel_times_do_not_depend_on_the_timestep():
    times = []
    for dt in (0.5, 1.0, 7.0):
        w = World().start(timestep_s=dt)
        w.run()
        times.append(arrivals(w))
    assert times[0] == times[1] == times[2]


def test_each_step_advances_exactly_one_timestep():
    w = World().start(timestep_s=2.5)
    for n in range(1, 4):
        assert w.call("step")["sim_time_s"] == 2.5 * n


def test_free_flow_time_and_bottleneck_headway():
    w = World().start()
    route = w.evac.get_allocation_routes(w.sid, graph=w.graph).routes[0]
    w.run()
    times = arrivals(w)
    headway = 3600 / next(iter(w.graph.edges.values())).capacity_vph
    assert times[0] == pytest.approx(route.estimated_travel_time_s, abs=0.05)
    assert [b - a for a, b in zip(times, times[1:])] == pytest.approx([headway] * 9, abs=0.01)
    a = w.call("analytics")
    assert a["travel_time_from_release"]["max_s"] == pytest.approx(times[-1], abs=0.01)
    assert a["bottlenecks"][0]["total_delay_s"] > 0 and a["bottlenecks"][0]["max_queue"] > 1


def test_more_demand_means_more_delay():
    def average(cars):
        w = World(demand={"vehicle_count": cars, "persons_per_vehicle": 1.0}).start()
        w.run()
        return w.call("analytics")["travel_time_on_road"]["average_s"]
    assert average(1) < average(10) < average(40)


def test_short_slow_road_spills_back_upstream():
    roads = [road("a", 73.850, 73.852, category="primary", lanes=2),
             road("b", 73.852, 73.8522, category="service"), road("c", 73.8522, END, category="primary")]
    w = World(roads=roads, demand={"vehicle_count": 60, "persons_per_vehicle": 1.0}).start()
    storage = {e.split(":")[1]: s.storage for e, s in w.engine.edges.items()}
    assert storage["b"] == 2  # 21 m of one lane
    full_upstream = 0
    while w.call("step", SimulationStepRequest(steps=10))["status"] == "running":
        assert_invariants(w)
        full_upstream = max(full_upstream, max(w.engine.queue_lengths().values(), default=0))
    assert full_upstream > storage["b"] and w.call("state")["vehicles_arrived"] == 60


def test_invariants_hold_at_every_step_with_partial_allocation():
    w = World(demand={"person_count": 50, "persons_per_vehicle": 2.5, "departure_window_s": 120.0,
                      "departure_profile": "STAGED_LINEAR"}, shelters=((73.852, 12), (END, 15))).start()
    while True:
        assert_invariants(w)
        if w.call("step")["status"] != "running":
            break
    a = w.call("analytics")
    assert a["demand"]["unallocated_persons"] > 0 and a["shelters"][0]["capacity_persons"] == 12
    assert a["progress"]["persons_evacuated"] == a["demand"]["allocated_persons"]
    assert a["progress"]["persons_remaining"] == a["demand"]["unallocated_persons"]
    assert w.call("state")["vehicles_total"] == a["demand"]["allocated_vehicles"]


def test_departure_window_staggers_dispatch():
    w = World(demand={"vehicle_count": 8, "departure_window_s": 400.0,
                      "departure_profile": "STAGED_LINEAR"}).start()
    w.run()
    releases = sorted(v.release_s for v in w.engine.vehicles)
    assert releases == [0, 50, 100, 150, 200, 250, 300, 350]
    assert release_times(3, ()) == [0.0, 0.0, 0.0]


def test_seed_changes_order_but_not_totals():
    def order(seed):
        w = World(demand={"vehicle_count": 12}, shelters=((73.852, 8), (END, 100))).start(seed=seed)
        w.run()
        return [v.route for v in w.engine.vehicles], w.call("state")["vehicles_arrived"]
    assert order(1) == order(1)
    assert order(1)[0] != order(2)[0] and order(1)[1] == order(2)[1]


def test_time_limit_ends_incomplete():
    w = World().start(max_duration_s=20.0)
    out = w.run()
    assert out["end_reason"] == "time_limit" and out["sim_time_s"] == 20.0
    assert w.call("analytics")["progress"]["persons_remaining"] > 0


def test_positions_stay_on_the_road():
    w = World().start()
    w.call("step", SimulationStepRequest(steps=15))
    rows = w.call("state", max_vehicles=100)["vehicles"]
    assert rows and all(73.850 <= r["coord"][0] <= END and r["coord"][1] == LAT for r in rows)


# ---- one-way and blocked roads ----
def test_routes_follow_one_way_direction_and_avoid_closures():
    loop = [road("a", 73.850, 73.851), road("short", 73.851, END),
            TrafficNetworkInputRoad(id="detour", name="detour", category="residential", oneway="yes",
                                    coordinates=[[73.851, LAT], [73.852, LAT + 0.001], [END, LAT]]),
            road("back", END, 73.850)]
    w = World(roads=loop, closures=("short",)).start()
    w.run()
    used = {e.split(":")[1] for e in w.engine.edges}
    assert "short" not in used and "back" not in used and "detour" in used


def _edge(eid, a, b, length=7.5):
    return EdgeSpec(eid, a, b, ((0, 0), (1, 0)), length, 1, 36.0, 600.0, "verified", "verified")


def _plan(rid, *edge_ids, persons=1):
    return RoutePlan(rid, "z", None, "s", tuple(Segment(e, 0.0, 1.0, 7.5, 1.0) for e in edge_ids), persons, 1)


def _inputs(routes, edges, blocked=(), cap=10):
    return SimulationInputs(tuple(routes), {e.edge_id: e for e in edges}, frozenset(blocked), {},
                            {"s": ("s", cap)}, {}, {})


@pytest.mark.parametrize("kwargs,message", [
    (dict(routes=[_plan("r", "ab")], blocked=("ab",)), "blocked"),
    (dict(routes=[_plan("r", "ab", "ab")]), "continuous"),
    (dict(routes=[_plan("r", "ab", persons=11)]), "capacity"),
])
def test_engine_refuses_unsafe_inputs(kwargs, message):
    with pytest.raises(ValueError, match=message):
        EvacuationSimulation(_inputs(edges=[_edge("ab", "A", "B")], **kwargs), SimulationConfig())


def test_gridlock_is_reported_and_nobody_teleports():
    edges = [_edge("ab", "A", "B"), _edge("ba", "B", "A")]
    sim = EvacuationSimulation(_inputs([_plan("r1", "ab", "ba"), _plan("r2", "ba", "ab")], edges),
                               SimulationConfig())
    for _ in range(100):
        sim.step()
    assert sim.end_reason == "gridlock" and sim.arrived == 0 and sim.occupancy["s"] == 0


# ---- staleness ----
CHANGES = {
    "hazard": lambda w: _attach_flood(w.flood, w.flood_id, [2.0] * 16),
    "hazard_deleted": lambda w: (w.flood.cleanup_scenario(w.flood_id), w.manager.delete_scenario(w.flood_id)),
    "shelter_removed": lambda w: w.set_shelters([(73.852, 100)]),
    "demand": lambda w: w.set_demand({"vehicle_count": 3}),
    "closure": lambda w: w.close("b"),
    "reassessment": lambda w: w.evac.assess_roads(w.sid, w.graph),
    "reallocation": lambda w: w.evac.run_allocation(w.sid, w.graph),
    "cleared": lambda w: w.evac.clear_allocation(w.sid),
    "graph": lambda w: setattr(w, "graph", build_road_graph(ROADS[:2], location_name="Pune")),
}


@pytest.mark.parametrize("change", CHANGES)
def test_any_input_change_freezes_the_simulation(change):
    w = World().start()
    w.call("step", SimulationStepRequest(steps=30))
    before = w.call("state")
    CHANGES[change](w)
    after = w.call("state")
    assert after["status"] == "stale" and after["stale_reason"]
    assert after["sim_time_s"] == before["sim_time_s"]
    for action in ("step", "start", "pause", "resume", "reset"):
        with pytest.raises(InvalidTransitionError):
            w.call(action)
    assert w.call("stop")["status"] == "stale"


def test_configure_requires_a_current_allocation_within_limits():
    w = World()
    with pytest.raises(ResourceLimitError):
        w.call("configure", SimulationConfig(max_vehicles=9))
    w.evac.clear_allocation(w.sid)
    with pytest.raises(ValueError, match="No current allocation"):
        w.call("configure")
    assert w.call("validate")["valid"] is False


# ---- lifecycle, concurrency, cleanup ----
def test_lifecycle_and_pause_freezes_state():
    w = World()
    with pytest.raises(InvalidTransitionError):
        w.call("step")  # not configured
    w.call("configure")
    for action in ("step", "pause", "resume"):
        with pytest.raises(InvalidTransitionError):
            w.call(action)
    w.call("start")
    with pytest.raises(InvalidTransitionError):
        w.call("configure")
    w.call("step", SimulationStepRequest(steps=5))
    paused = w.call("pause")
    assert w.call("state") == paused and w.call("state") == paused
    with pytest.raises(InvalidTransitionError):
        w.call("step", SimulationStepRequest(steps=2))
    assert w.call("step")["status"] == "paused"
    assert w.call("resume")["status"] == "running"
    assert w.call("stop")["status"] == "stopped"
    with pytest.raises(InvalidTransitionError):
        w.call("step")
    assert w.call("reset")["status"] == "configured"


def test_concurrent_operations_keep_state_consistent():
    w = World(demand={"vehicle_count": 40}).start()
    errors = []

    def worker(seed):
        rng = random.Random(seed)
        for _ in range(60):
            action = rng.choice(["step", "step", "pause", "resume", "start", "reset", "stop", "analytics"])
            try:
                w.call(action)
            except InvalidTransitionError:
                pass
            except Exception as exc:  # anything else is a defect
                errors.append(repr(exc))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join(timeout=60) for t in threads]
    assert not errors and not any(t.is_alive() for t in threads)
    assert_invariants(w)


def test_deleted_scenario_leaves_no_session():
    w = World().start()
    w.manager.delete_scenario(w.sid)
    w.evac.cleanup_scenario(w.sid)
    w.sim.cleanup_scenario(w.sid)
    with pytest.raises(ScenarioNotFoundError):
        w.call("configure")
    assert not w.sim._sessions


def test_normal_traffic_simulation_is_untouched():
    tm = get_traffic_manager()
    before = (tm._graph, tm.__dict__.copy())
    w = World().start()
    w.run()
    assert (tm._graph, tm.__dict__) == before


def test_event_buffer_is_bounded():
    w = World(demand={"vehicle_count": 30}).start(max_events=10)
    w.run()
    out = w.call("events")
    assert len(out["events"]) == 10 and out["dropped_events"] == out["total_events"] - 10


@pytest.mark.parametrize("model,body", [
    (SimulationConfig, {"timestep": 1.0}), (SimulationConfig, {"timestep_s": 0}),
    (SimulationConfig, {"timestep_s": "1"}), (SimulationConfig, {"seed": 1.5}),
    (SimulationConfig, {"max_duration_s": float("inf")}), (SimulationConfig, {"max_vehicles": 5001}),
    (SimulationStepRequest, {"steps": 0}), (SimulationStepRequest, {"steps": 3601}),
    (SimulationStepRequest, {"steps": True}),
])
def test_invalid_requests_are_rejected(model, body):
    with pytest.raises(ValidationError):
        model.model_validate(body)


# ---- HTTP ----
@pytest.fixture
def client(monkeypatch):
    w = World()
    app = create_app()
    for dep, value in ((api._manager, w.manager), (api._flood, w.flood), (api._fire, w.fire),
                       (api._eq, w.eq), (api._evac, w.evac)):
        app.dependency_overrides[dep] = (lambda v: lambda: v)(value)
    monkeypatch.setattr(api, "_active_road_graph", lambda: w.graph)
    return TestClient(app), f"/api/v1/disaster/scenarios/{w.sid}", w


def test_http_round_trip_and_errors(client):
    c, base, w = client
    sim = f"{base}/evacuation/simulation"
    assert c.get(f"{sim}/state").status_code == 409
    assert c.post(f"{sim}/validate").json()["valid"] is True
    assert c.post(f"{sim}/configure", json={"bogus": 1}).status_code == 422
    assert c.post(f"{sim}/configure", json={"seed": 3}).json()["status"] == "configured"
    assert c.post(f"{sim}/step").status_code == 409
    assert c.post(f"{sim}/start").json()["status"] == "running"
    assert c.post(f"{sim}/step", json={"steps": 3600}).json()["status"] == "completed"
    assert c.get(f"{sim}/analytics").json()["progress"]["persons_evacuated"] == 20
    assert c.get(f"{sim}/events?limit=3").json()["events"][0]["type"] == "started"
    assert c.get(f"{sim}/diagnostics").json()["data_provenance"]["live_traffic"] == "UNAVAILABLE"
    assert c.post(f"{sim}/reset").json()["status"] == "configured"
    assert c.get(f"{base}/state").json()["framework_only"] is True
    assert c.post("/api/v1/disaster/scenarios/nope/evacuation/simulation/configure").status_code == 404


@pytest.mark.parametrize("path,expected", [("reset", "stale"), ("stop", "stopped")])
def test_http_scenario_lifecycle_reaches_the_simulation(client, path, expected):
    c, base, w = client
    c.post(f"{base}/evacuation/simulation/configure")
    assert c.post(f"{base}/{path}").status_code == 200
    assert c.get(f"{base}/evacuation/simulation/state").json()["status"] == expected


def test_http_delete_cleans_up(client):
    c, base, w = client
    c.post(f"{base}/evacuation/simulation/configure")
    assert c.delete(base).status_code == 204
    assert c.get(f"{base}/evacuation/simulation/state").status_code == 404
    assert w.sid not in api.get_evacuation_simulation_service(w.evac)._sessions


def test_multiple_zones_cohorts_and_unavailable_demand_reconcile():
    from app.disaster.evacuation.demand import DemandCohortInput
    w = World()
    w.evac.set_demand(w.sid, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="z1", center_lat=LAT, center_lon=73.850, cohorts=[
            DemandCohortInput(cohort_id="people", person_count=33, persons_per_vehicle=2.5),
            DemandCohortInput(cohort_id="cars", vehicle_count=9, persons_per_vehicle=3.3)]),
        DemandZoneInput(zone_id="z2", name="z2", center_lat=LAT, center_lon=73.851, vehicle_count=7),
        DemandZoneInput(zone_id="z3", name="z3", center_lat=LAT, center_lon=73.851, source="UNAVAILABLE"),
    ]))
    w.set_shelters([(73.852, 17), (END, 23)])
    w.evac.run_allocation(w.sid, w.graph)
    w.start()
    w.run()
    assert_invariants(w)
    a = w.call("analytics")
    assert a["demand"]["unavailable_demand_items"] == 1 and a["demand"]["unallocated_persons"] > 0
    assert len(a["cohorts"]) == 4


def test_delete_while_stepping_neither_fails_nor_leaves_a_session():
    w = World(demand={"vehicle_count": 40}).start()
    errors = []

    def stepper():
        try:
            while w.call("step", SimulationStepRequest(steps=1))["status"] == "running":
                pass
        except (ScenarioNotFoundError, InvalidTransitionError):
            pass
        except Exception as exc:
            errors.append(repr(exc))

    thread = threading.Thread(target=stepper)
    thread.start()
    w.manager.delete_scenario(w.sid)
    w.evac.cleanup_scenario(w.sid)
    w.sim.cleanup_scenario(w.sid)
    thread.join(timeout=60)
    assert not thread.is_alive() and not errors and not w.sim._sessions
