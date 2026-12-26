"""Step 6.5.3.4 allocation safety audit. All fixtures are SYNTHETIC."""
import asyncio
import threading

import pytest
from pydantic import ValidationError

from app.api.v1.endpoints.disaster import DisasterScenarioUpdateRequest, reset_scenario, update_scenario
from app.disaster.evacuation import allocation_routing as ar
from app.disaster.evacuation.allocation_schemas import AllocationPolicy, AllocationRunRequest
from app.disaster.evacuation.demand import DemandCohortInput
from app.disaster.evacuation.schemas import (
    EvacuationClosuresRequest, EvacuationConfigureRequest, IncidentConfig, RoadHazardPolicy,
)
from app.traffic.routing import find_route
from test_step653_allocation import (
    DemandZoneInput, EvacuationDemandRequest, EvacuationSheltersRequest, ShelterInput,
    _attach_flood, _graph_grid, _mk, _stack,
)
from test_step6533_integrity_audit import LAT, _access, _graph, _line, _setup, _zone


def _flood(depth, policy=None):
    m, flood, _, _, ev = _stack()
    f = _mk(m, "FLOOD", "Flood")
    _attach_flood(flood, f.scenario_id, [depth] * 16)
    sid = _mk(m, "EVACUATION", "Evac").scenario_id
    extra = {} if policy is None else {"policy": policy}
    ev.configure(sid, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=f.scenario_id), **extra))
    return ev, sid, ev.assess_roads(sid, _line())


# ---- A: flood closure policy ----
@pytest.mark.parametrize("depth,enabled,blocked", [
    (2.0, None, True), (0.30, None, True), (0.2, None, False), (2.0, True, True), (2.0, False, False)])
def test_flood_closure_policy(depth, enabled, blocked):
    policy = None if enabled is None else RoadHazardPolicy(flood_enable_impassable_closure=enabled)
    _, _, res = _flood(depth, policy)
    assert all(r.is_blocked_by_policy is blocked for r in res.roads)
    assert res.effective_policy.flood_enable_impassable_closure is (enabled is not False)
    assert res.effective_policy.flood_impassable_depth_m == 0.30
    assert res.flood_closure_source == ("DEFAULT" if enabled is None else "USER_DEFINED")


def test_effective_policy_in_allocation_outputs():
    *_, ev, sid, _, g = _setup([_zone(person_count=4)], [50])
    res = ev.run_allocation(sid, g)
    assert res.road_policy.flood_enable_impassable_closure is True
    assert ev.get_allocation_diagnostics(sid, graph=g).road_policy == res.road_policy


# ---- B: conservation and vehicle constraints ----
@pytest.mark.parametrize("ppv", [0.1, 0.99])
def test_less_than_one_person_per_vehicle_rejected(ppv):
    with pytest.raises(ValidationError):
        _zone(person_count=4, persons_per_vehicle=ppv)
    with pytest.raises(ValidationError):
        DemandCohortInput(cohort_id="c", vehicle_count=2, persons_per_vehicle=ppv)


@pytest.mark.parametrize("zone,caps", [
    ({"person_count": 9}, [0]), ({"person_count": 0}, [50]),
    ({"vehicle_count": 0}, [50]), ({"vehicle_count": 7, "persons_per_vehicle": 1.4}, [0, 3, 2])])
def test_edge_conservation(zone, caps):
    *_, ev, sid, _, g = _setup([_zone(**zone)], caps)
    s = ev.run_allocation(sid, g).summary
    assert s.allocated_persons + s.unallocated_persons == s.total_known_persons
    assert s.allocated_vehicles + s.unallocated_vehicles == s.total_known_vehicles
    routes = ev.get_allocation_routes(sid, graph=g).routes
    assert all(r.allocated_vehicles > 0 and r.allocated_persons >= r.allocated_vehicles for r in routes)
    assert s.allocated_persons <= sum(caps)


def test_no_registered_shelters_is_rejected():
    *_, ev, sid, _, g = _setup([_zone(person_count=9)], [])
    with pytest.raises(ValueError, match="No shelters registered"):
        ev.run_allocation(sid, g)


def test_multiple_cohorts_and_shelter_order():
    zone = _zone(cohorts=[DemandCohortInput(cohort_id="a", vehicle_count=3, persons_per_vehicle=1.5),
                          DemandCohortInput(cohort_id="b", person_count=11, persons_per_vehicle=4.0)])
    seen = []
    for reverse in (False, True):
        *_, ev, sid, _, g = _setup([zone], [6, 7])
        req = ev._sessions[sid].raw_shelter_request
        if reverse:
            ev.set_shelters(sid, EvacuationSheltersRequest(shelters=req.shelters[::-1]), g)
        s = ev.run_allocation(sid, g).summary
        assert s.allocated_persons <= 13 and s.allocated_persons + s.unallocated_persons == s.total_known_persons
        seen.append([(r.cohort_id, r.shelter_id, r.allocated_persons, r.allocated_vehicles)
                     for r in ev.get_allocation_routes(sid, graph=g).routes])
    assert seen[0] == seen[1]


# ---- C: travel-time and distance vs forward A* ----
@pytest.mark.parametrize("coords,oneway,a,b", [
    ([[73.850, LAT], [73.854, LAT]], "yes", 73.851, 73.853),
    ([[73.850, LAT], [73.852, LAT], [73.852, LAT], [73.900, LAT]], "yes", 73.8501, 73.899),
    ([[73.850, LAT], [73.854, LAT]], "no", 73.853, 73.851),
    ([[73.850, LAT], [73.85005, LAT]], "yes", 73.85001, 73.85004),
])
def test_same_edge_partial_cost(coords, oneway, a, b):
    g = _graph(coords, oneway)
    costs = []
    for o in _access(g, a):
        for d in _access(g, b):
            if o.edge_id != d.edge_id:
                continue
            r = ar.reconstruct_directed_access_route(
                g, o, d, None, cost_mode="travel_time", blocked_edges=set(),
                delay_multipliers={}, uncertain_edges=set())
            if r:
                e = g.edges[o.edge_id]
                assert r.distance_m == pytest.approx(d.dist_from_start_m - o.dist_from_start_m, abs=0.01)
                assert r.estimated_travel_time_s == pytest.approx(r.distance_m / (e.speed_limit_kph / 3.6), abs=0.02)
                costs.append(r.estimated_cost)
    assert len(costs) == 1  # exactly one legal direction


@pytest.mark.parametrize("mode,ref_mode", [("travel_time", "travel_time"), ("distance", "shortest_path")])
def test_edge_and_node_access_costs_match_astar(mode, ref_mode):
    g = _graph_grid(5)
    attr = "estimated_travel_time_s" if mode == "travel_time" else "total_length_m"
    ids = sorted(g.edges)
    nid = sorted(g.nodes)[-1]
    node = ar.SnapAccess(kind="node", lat=g.nodes[nid].lat, lon=g.nodes[nid].lon, node_id=nid)
    for i, j in zip(ids[::7], ids[3::7]):
        a, b = g.edges[i], g.edges[j]
        o = ar.SnapAccess(kind="edge", lat=0, lon=0, edge_id=i, edge_t=0.25,
                          dist_from_start_m=a.length_m * 0.25, dist_to_end_m=a.length_m * 0.75)
        d = ar.SnapAccess(kind="edge", lat=0, lon=0, edge_id=j, edge_t=0.5,
                          dist_from_start_m=b.length_m * 0.5, dist_to_end_m=b.length_m * 0.5)
        for dest, dest_node in ((d, b.from_node), (node, nid)):
            tree = ar.reverse_dijkstra_from_shelter(g, "s", dest_node, cost_mode=mode, blocked_edges=set(),
                                                    delay_multipliers={}, max_expansions=10_000)
            got = ar.evaluate_directed_access_cost(g, o, dest, tree, cost_mode=mode,
                                                   blocked_edges=set(), delay_multipliers={})
            unit = (lambda e, m: m / (e.speed_limit_kph / 3.6)) if mode == "travel_time" else (lambda e, m: m)
            expected = unit(a, o.dist_to_end_m) + getattr(find_route(g, a.to_node, dest_node, mode=ref_mode), attr)
            if dest is d:
                expected += unit(b, d.dist_from_start_m)
            assert got == pytest.approx(expected, abs=0.5)
            assert ar.evaluate_directed_access_cost(g, o, dest, tree, cost_mode=mode,
                                                    blocked_edges={i}, delay_multipliers={}) is None


# ---- D: invalidation and concurrency ----
def _allocated():
    m, flood, _, ev, sid, fid, g = _setup([_zone(person_count=8)], [50])
    ev.run_allocation(sid, g)
    return m, flood, ev, sid, fid, g


@pytest.mark.parametrize("change", ["hazard_config", "lifecycle", "policy", "shelters", "closure", "graph"])
def test_invalidation(change):
    m, _, ev, sid, fid, g = _allocated()
    graph = g
    if change == "hazard_config":
        rec = m._scenarios[fid].record
        rec.config = rec.config.model_copy(update={"random_seed": rec.config.random_seed + 1})
    elif change == "lifecycle":
        m._scenarios[fid].record.status = "stopped"
    elif change == "policy":
        ev.configure(sid, EvacuationConfigureRequest(
            incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fid),
            policy=RoadHazardPolicy(flood_impassable_depth_m=0.5)))
    elif change == "shelters":
        ev.set_shelters(sid, ev._sessions[sid].raw_shelter_request, g)
    elif change == "closure":
        ev.update_closures(sid, EvacuationClosuresRequest(edge_ids=sorted(g.edges)[:1]), g)
    else:
        graph = _graph([[73.850, LAT], [73.857, LAT]], "no")
    assert ev.get_allocation(sid, graph=graph).status == "EMPTY"


def test_evacuation_reset_invalidates():
    m, _, ev, sid, _, g = _allocated()
    asyncio.run(reset_scenario(scenario_id=sid, manager=m, evac=ev))
    assert ev.get_allocation(sid, graph=g).status == "EMPTY"


def test_stale_road_assessment_is_visible():
    _, flood, ev, sid, fid, g = _allocated()
    assert ev.get_roads(sid, graph=g).stale is False
    _attach_flood(flood, fid, [2.0] * 16)
    assert ev.get_roads(sid, graph=g).stale is True
    assert ev.get_diagnostics(sid, graph=g).road_assessments_stale is True


def _overlap(monkeypatch, ev, method, operation, intruder):
    """Pause `operation` inside `method`, start `intruder`, then release."""
    inside, release, out = threading.Event(), threading.Event(), {}
    original = getattr(ev, method)

    def hooked(*a, **k):
        result = original(*a, **k)
        if threading.current_thread().name == "op" and not inside.is_set():
            inside.set()
            assert release.wait(5)
        return result

    monkeypatch.setattr(ev, method, hooked)

    def run(name, fn):
        try:
            out[name] = fn()
        except Exception as exc:  # noqa: BLE001
            out[name] = exc

    a = threading.Thread(target=run, args=("op", operation), name="op")
    b = threading.Thread(target=run, args=("in", intruder))
    a.start()
    assert inside.wait(5)
    b.start()
    b.join(0.3)
    release.set()
    a.join(5)
    b.join(5)
    assert not a.is_alive() and not b.is_alive(), "deadlock"
    monkeypatch.undo()
    return out


def _delete(m, ev, target):
    def fn():
        m.delete_scenario(target)
        ev.cleanup_scenario(target)
    return fn


@pytest.mark.parametrize("op", ["get", "allocate", "assess"])
def test_evacuation_deletion_overlapping(monkeypatch, op):
    m, _, ev, sid, _, g = _allocated()
    fn = {"get": lambda: ev.get_allocation(sid, graph=g), "allocate": lambda: ev.run_allocation(sid, g),
          "assess": lambda: ev.assess_roads(sid, g)}[op]
    _overlap(monkeypatch, ev, "_resolve_all_snapshots_safe", fn, _delete(m, ev, sid))
    assert sid not in ev._sessions
    with pytest.raises(Exception):
        ev.get_allocation(sid, graph=g)
    assert sid not in ev._sessions


@pytest.mark.parametrize("action", ["update", "delete"])
def test_hazard_change_overlapping_allocation(monkeypatch, action):
    m, flood, ev, sid, fid, g = _allocated()
    change = (lambda: _attach_flood(flood, fid, [2.0] * 16)) if action == "update" else (lambda: m.delete_scenario(fid))
    out = _overlap(monkeypatch, ev, "get_shelters", lambda: ev.run_allocation(sid, g), change)
    assert isinstance(out["op"], ValueError)
    assert ev.get_allocation(sid, graph=g).status == "EMPTY"


def test_reconfigure_waits_for_assessment(monkeypatch):
    _, _, ev, sid, fid, g = _allocated()
    req = EvacuationConfigureRequest(incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fid))
    _overlap(monkeypatch, ev, "_resolve_all_snapshots_safe",
             lambda: ev.assess_roads(sid, g), lambda: ev.configure(sid, req))
    assert ev._sessions[sid].assessments == []


# ---- E: strict validation and honest limit reasons ----
@pytest.mark.parametrize("model,payload", [
    (EvacuationConfigureRequest, {"incident": {"incident_type": "FLOOD", "linked_scenario_id": "x"}, "road_policy": {}}),
    (RoadHazardPolicy, {"flood_enable_closure": False}),
    (AllocationRunRequest, {"polcy": {}}), (AllocationPolicy, {"max_route": 1}),
    (DemandZoneInput, {"zone_id": "z", "name": "z", "center_lat": 1, "center_lon": 1, "persons": 3}),
    (ShelterInput, {"shelter_id": "s", "name": "s", "lat": 1, "lon": 1, "capacity": 3}),
    (EvacuationClosuresRequest, {"edges": []}), (EvacuationDemandRequest, {"zone": []}),
])
def test_misspelled_fields_rejected(model, payload):
    with pytest.raises(ValidationError, match="Extra inputs"):
        model.model_validate(payload)


def test_route_limit_is_not_reported_as_capacity():
    *_, ev, sid, _, g = _setup([_zone("a", person_count=4), _zone("b", person_count=4)], [50])
    res = ev.run_allocation(sid, g, AllocationRunRequest(policy=AllocationPolicy(max_routes=1)))
    skipped = res.outcomes[1]
    assert (skipped.status, skipped.unallocated_reason) == ("NOT_EVALUATED", "COMPUTATION_LIMIT")
    assert res.summary.not_evaluated_items == 1 and res.summary.unallocated_persons == 4


def test_expansion_limit_is_not_reported_as_unroutable():
    g = _graph_grid(8)
    m, flood, _, _, ev = _stack()
    f = _mk(m, "FLOOD", "Flood")
    _attach_flood(flood, f.scenario_id, [0.0] * 16)
    sid = _mk(m, "EVACUATION", "Evac").scenario_id
    ev.configure(sid, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=f.scenario_id)))
    ev.assess_roads(sid, g)
    ev.set_demand(sid, EvacuationDemandRequest(zones=[DemandZoneInput(
        zone_id="z", name="z", center_lat=18.516, center_lon=73.850, person_count=4)]))
    ev.set_shelters(sid, EvacuationSheltersRequest(shelters=[ShelterInput(
        shelter_id="s", name="s", lat=18.5195, lon=73.8535, capacity_persons=50, operational_status="OPEN")]), g)
    res = ev.run_allocation(sid, g, AllocationRunRequest(policy=AllocationPolicy(max_graph_expansions=10)))
    assert res.outcomes[0].unallocated_reason == "COMPUTATION_LIMIT"
    assert res.outcomes[0].status == "NOT_EVALUATED" and res.status == "PARTIAL"


def test_evacuation_reconfigure_invalidates():
    m, _, ev, sid, _, g = _allocated()
    asyncio.run(update_scenario(
        scenario_id=sid, payload=DisasterScenarioUpdateRequest(name="Renamed"), manager=m, evac=ev))
    assert ev.get_allocation(sid, graph=g).status == "EMPTY"
