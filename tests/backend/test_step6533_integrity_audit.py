"""Step 6.5.3.3 allocation integrity audit. All fixtures are SYNTHETIC."""
import math
import random
import threading
from dataclasses import replace
from fractions import Fraction

import pytest

from app.disaster.evacuation import allocation_routing as ar
from app.disaster.evacuation.allocation_capacity import _vehicle_loads
from app.disaster.evacuation.incident import FireGridSnapshot, FloodGridSnapshot, ResolvedIncidentSnapshot
from app.disaster.evacuation.schemas import EvacuationClosuresRequest, RoadHazardPolicy
from app.traffic.road_graph import haversine_m
from app.traffic.routing import find_route
from test_step653_allocation import (
    DemandZoneInput, EvacuationConfigureRequest, EvacuationDemandRequest, EvacuationSheltersRequest,
    IncidentConfig, ShelterInput, TrafficNetworkInputRoad, _attach_fire, _attach_flood,
    _graph_grid, _graph_oneway, _mk, _stack, build_road_graph,
)

LAT = 18.520


def _graph(coords, oneway="yes"):
    return build_road_graph(
        [TrafficNetworkInputRoad(id="r", name="R", category="primary", oneway=oneway, coordinates=coords)],
        location_name="Pune")


def _line():
    return _graph([[73.850, LAT], [73.852, LAT], [73.854, LAT], [73.856, LAT]], oneway="no")


def _setup(zones, caps, graph=None, linked=False):
    m, flood, fire, _, ev = _stack()
    g = graph or _line()
    fsc = _mk(m, "FLOOD", "Flood")
    _attach_flood(flood, fsc.scenario_id, [0.0] * 16)
    sc = _mk(m, "EVACUATION", "Evac")
    ev.configure(sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fsc.scenario_id)))
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=zones))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id=f"s{i}", name=f"S{i}", lat=LAT, lon=73.852 + 0.0009 * i,
                     capacity_persons=c, operational_status="OPEN") for i, c in enumerate(caps)]), g)
    return m, flood, fire, ev, sc.scenario_id, fsc.scenario_id, g


def _zone(zid="z1", **kw):
    return DemandZoneInput(zone_id=zid, name=zid, center_lat=LAT, center_lon=73.850, **kw)


# ---- A: conservation ----
def test_vehicle_loads_conserve_and_never_empty_when_ppv_at_least_one():
    for ppv in ("1", "1.3", "2", "2.25", "2.5", "3", "7.9"):
        f = Fraction(ppv)
        for p in range(1, 400):
            v = math.ceil(p / f)
            loads = _vehicle_loads(p, v, f)
            assert sum(k * n for k, n in loads.items()) == p
            assert sum(loads.values()) == v
            assert min(loads) >= 1 and max(loads) <= math.ceil(f)


@pytest.mark.parametrize("mode", ["person_count", "vehicle_count"])
@pytest.mark.parametrize("ppv", [1.0, 2.5, 3.0, 4.0])
@pytest.mark.parametrize("caps", [[100], [5, 100], [1, 1, 50], [4, 7, 2], [1, 1, 1], [3]])
def test_conservation_and_capacity(mode, ppv, caps):
    zones = [_zone("z1", **{mode: 7}, persons_per_vehicle=ppv), _zone("z2", person_count=5, persons_per_vehicle=ppv)]
    results = []
    for zs in (zones, zones[::-1]):
        _, _, _, ev, sid, _, g = _setup(zs, caps)
        res = ev.run_allocation(sid, g)
        rts = ev.get_allocation_routes(sid, graph=g).routes
        s = res.summary
        assert s.allocated_persons + s.unallocated_persons == s.total_known_persons
        assert s.allocated_vehicles + s.unallocated_vehicles == s.total_known_vehicles
        assert sum(r.allocated_persons for r in rts) == s.allocated_persons
        assert sum(r.allocated_vehicles for r in rts) == s.allocated_vehicles
        assert all(u.allocated_persons <= u.capacity_persons for u in res.shelter_usage)
        for r in rts:
            assert r.allocated_vehicles > 0
            assert 0 <= r.allocated_persons <= r.allocated_vehicles * math.ceil(ppv)
        keys = [(r.zone_id, r.shelter_id) for r in rts]
        assert len(keys) == len(set(keys))
        results.append([(r.zone_id, r.shelter_id, r.allocated_persons, r.allocated_vehicles) for r in rts])
    assert results[0] == results[1]  # demand insertion order does not matter


def test_persons_never_split_one_vehicle_across_shelters():
    _, _, _, ev, sid, _, g = _setup([_zone(person_count=8, persons_per_vehicle=4.0)], [1, 1, 50])
    res = ev.run_allocation(sid, g)
    rts = ev.get_allocation_routes(sid, graph=g).routes
    assert [(r.allocated_persons, r.allocated_vehicles) for r in rts] == [(8, 2)]
    assert res.summary.unallocated_persons == 0


# ---- B: snapping and geometry ----
def _access(g, lon, lat=LAT):
    return ar.resolve_snap_access_candidates(g, lat, lon, max_snap_distance_m=200.0)


def _route(g, a_lon, b_lon, blocked=frozenset()):
    best = None
    for o in _access(g, a_lon):
        for d in _access(g, b_lon):
            dn = d.node_id if d.kind == "node" else g.edges[d.edge_id].from_node
            tree = ar.reverse_dijkstra_from_shelter(
                g, "s", dn, cost_mode="distance", blocked_edges=set(blocked),
                delay_multipliers={}, max_expansions=10_000)
            r = ar.reconstruct_directed_access_route(
                g, o, d, tree, cost_mode="distance", blocked_edges=set(blocked),
                delay_multipliers={}, uncertain_edges=set())
            if r and (best is None or r.estimated_cost < best.estimated_cost):
                best = r
    return best


def _geom_len(pts):
    return sum(haversine_m(*a, *b) for a, b in zip(pts, pts[1:]))


@pytest.mark.parametrize("coords,a,b", [
    ([[73.850, LAT], [73.854, LAT]], 73.851, 73.853),                                  # single segment
    ([[73.850, LAT], [73.851, LAT], [73.853, LAT], [73.854, LAT]], 73.8505, 73.8535),  # multi-segment
    ([[73.850, LAT], [73.900, LAT]], 73.851, 73.899),                                  # long
    ([[73.850, LAT], [73.85005, LAT]], 73.85001, 73.85004),                            # very short
    ([[73.850, LAT], [73.852, LAT], [73.852, LAT], [73.854, LAT]], 73.851, 73.853),    # repeated vertex
    ([[73.850, LAT], [73.852, LAT], [73.854, LAT]], 73.85199, 73.853),                 # near vertex
])
def test_one_way_geometry_and_distance(coords, a, b):
    g = _graph(coords)
    r = _route(g, a, b)
    assert r is not None
    assert r.geometry[0][0] == pytest.approx(a, abs=2e-5)
    assert r.geometry[-1][0] == pytest.approx(b, abs=2e-5)
    assert r.distance_m == pytest.approx(_geom_len(r.geometry), rel=0.01, abs=1.0)
    assert r.estimated_cost == pytest.approx(r.distance_m, abs=0.05)
    assert _route(g, b, a) is None  # downstream to upstream on a one-way is illegal


@pytest.mark.parametrize("a,b", [(73.850, 73.853), (73.851, 73.854), (73.850, 73.854)])
def test_node_and_edge_access_combinations(a, b):
    r = _route(_graph_oneway(), a, b)
    assert r is not None
    assert r.distance_m == pytest.approx(_geom_len(r.geometry), rel=0.01)


def test_bidirectional_uses_opposite_edge_and_blocked_edges_apply():
    g = _graph([[73.850, LAT], [73.854, LAT]], oneway="no")
    fwd, back = _route(g, 73.851, 73.853), _route(g, 73.853, 73.851)
    assert fwd.edge_ids != back.edge_ids
    assert back.distance_m == pytest.approx(fwd.distance_m, abs=0.05)
    assert _route(g, 73.853, 73.851, blocked=set(back.edge_ids)) is None


def test_degenerate_geometry_does_not_crash():
    assert ar.slice_polyline_between([[73.85, LAT], [73.85, LAT]], 0.0, 1.0)
    assert ar.project_point_onto_polyline(LAT, 73.85, [[73.85, LAT], [73.85, LAT]], 0.0)[2] == 0.0


def test_node_costs_match_forward_astar():
    g = _graph_grid(7)
    rng = random.Random(7)
    nodes = sorted(g.nodes)
    for _ in range(60):
        a, b = rng.sample(nodes, 2)
        tree = ar.reverse_dijkstra_from_shelter(
            g, "s", b, cost_mode="distance", blocked_edges=set(), delay_multipliers={}, max_expansions=10_000)
        ref = find_route(g, a, b, mode="shortest_path")
        assert ref.reachable == (a in tree.costs)
        assert tree.costs[a] == pytest.approx(ref.total_length_m, abs=0.5)


# ---- C: fingerprint and invalidation ----
_COMMON = dict(scenario_id="h", rows=1, cols=1, south=0.0, west=0.0, north=1.0, east=1.0,
               cell_height_m=5.0, cell_width_m=5.0, model_version="v1", sim_time_s=0.0, updated_at="t")
_CHANGES = [("rows", 2), ("cols", 2), ("south", -1.0), ("west", -1.0), ("north", 2.0), ("east", 2.0),
            ("cell_height_m", 9.0), ("cell_width_m", 9.0), ("model_version", "v2"), ("complete", False)]


def _fp(kind, snap):
    return ar_fp([ResolvedIncidentSnapshot(incident_type=kind, linked_ref=None, **{kind.lower(): snap})])


from app.disaster.evacuation.allocation import compute_hazard_revision_fingerprint as ar_fp


@pytest.mark.parametrize("field,value", _CHANGES + [("elevations", (None,)), ("elevations", (2.0,)), ("depths", (1.0,))])
def test_flood_fingerprint_fields(field, value):
    base = FloodGridSnapshot(elevations=(1.0,), depths=(0.0,), **_COMMON)
    assert _fp("FLOOD", base) != _fp("FLOOD", replace(base, **{field: value}))


@pytest.mark.parametrize("field,value", _CHANGES + [("states", (2,)), ("heat_indices", (0.9,))])
def test_fire_fingerprint_fields(field, value):
    base = FireGridSnapshot(states=(0,), heat_indices=(0.0,), **_COMMON)
    assert _fp("FIRE", base) != _fp("FIRE", replace(base, **{field: value}))


@pytest.mark.parametrize("action", ["delete", "reset", "update"])
def test_hazard_change_invalidates_stored_allocation(action):
    m, flood, _, ev, sid, fid, g = _setup([_zone(person_count=8)], [50])
    if action == "reset":
        _attach_flood(flood, fid, [0.01] * 16)  # shallow water that reset removes
        ev.assess_roads(sid, g)
    ev.run_allocation(sid, g)
    assert ev.get_allocation_routes(sid, graph=g).total_routes > 0
    if action == "delete":
        m.delete_scenario(fid)
    elif action == "reset":
        flood.reset_flood(fid)
    else:
        _attach_flood(flood, fid, [2.0] * 16)
    assert ev.get_allocation_routes(sid, graph=g).status == "EMPTY"
    assert ev.get_allocation_diagnostics(sid, graph=g).stale_or_invalidated


# ---- D: concurrency ----
def _during_allocation(monkeypatch, ev, action):
    original = ev.get_shelters

    def hooked(*a, **k):
        out = original(*a, **k)
        t = threading.Thread(target=action)
        t.start()
        t.join(timeout=5)
        assert not t.is_alive(), "deadlock"
        return out

    monkeypatch.setattr(ev, "get_shelters", hooked)


@pytest.mark.parametrize("action", ["update", "delete"])
def test_hazard_change_mid_allocation_is_rejected(monkeypatch, action):
    m, flood, _, ev, sid, fid, g = _setup([_zone(person_count=8)], [50])
    _during_allocation(monkeypatch, ev, (lambda: _attach_flood(flood, fid, [2.0] * 16))
                       if action == "update" else (lambda: m.delete_scenario(fid)))
    with pytest.raises(ValueError):
        ev.run_allocation(sid, g)
    monkeypatch.undo()
    assert ev.get_allocation_routes(sid, graph=g).status == "EMPTY"


def test_hazard_update_during_assessment_is_caught_at_allocation(monkeypatch):
    _, flood, _, ev, sid, fid, g = _setup([_zone(person_count=8)], [50])
    original = ev._resolve_all_snapshots_safe

    def hooked(*a, **k):
        out = original(*a, **k)
        _attach_flood(flood, fid, [2.0] * 16)  # changes right after the snapshot is taken
        return out

    monkeypatch.setattr(ev, "_resolve_all_snapshots_safe", hooked)
    ev.assess_roads(sid, g)
    monkeypatch.undo()
    with pytest.raises(ValueError, match="out of date"):
        ev.run_allocation(sid, g)


def test_two_simultaneous_allocations_and_cleanup_during_reads():
    m, _, _, ev, sid, _, g = _setup([_zone(person_count=8)], [50])
    out, barrier = [], threading.Barrier(2)

    def run():
        barrier.wait()
        out.append(ev.run_allocation(sid, g).summary.allocated_persons)

    ts = [threading.Thread(target=run) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(timeout=10) for t in ts]
    assert out == [8, 8]
    m.delete_scenario(sid)
    ev.cleanup_scenario(sid)
    with pytest.raises(Exception):
        ev.get_allocation(sid, graph=g)
    assert sid not in ev._sessions


# ---- E: graph fingerprint and multiple reasons ----
@pytest.mark.parametrize("target,field,value", [
    ("nodes", "lat", 1.0), ("nodes", "lon", 1.0), ("edges", "from_node", "x"), ("edges", "to_node", "x"),
    ("edges", "geometry", [[0.0, 0.0], [1.0, 1.0]]), ("edges", "direction", "x"), ("edges", "is_oneway", True),
    ("edges", "lanes", 9), ("edges", "lanes_status", "x"), ("edges", "speed_limit_kph", 9.0),
    ("edges", "speed_limit_status", "x"), ("edges", "road_class", "x"), ("edges", "length_m", 9.0),
    ("edges", "capacity_vph", 9.0)])
def test_graph_fingerprint_detects_change(target, field, value):
    g = _line()
    before = ar.compute_graph_fingerprint(g)
    items = getattr(g, target)
    key = sorted(items)[0]
    items[key] = items[key].model_copy(update={field: value})
    assert ar.compute_graph_fingerprint(g) != before


@pytest.mark.parametrize("flood_on,fire_on,manual", [(1, 1, 0), (1, 0, 1), (0, 1, 1), (1, 1, 1)])
def test_all_exclusion_reasons_preserved(flood_on, fire_on, manual):
    m, flood, fire, _, ev = _stack()
    g = _line()
    links = []
    if flood_on:
        f = _mk(m, "FLOOD", "Flood")
        _attach_flood(flood, f.scenario_id, [2.0] * 16)
        links.append(IncidentConfig(incident_type="FLOOD", linked_scenario_id=f.scenario_id))
    if fire_on:
        h = _mk(m, "FIRE", "Fire")
        _attach_fire(fire, h.scenario_id, [2] * 16, [1.0] * 16)
        links.append(IncidentConfig(incident_type="FIRE", linked_scenario_id=h.scenario_id))
    sid = _mk(m, "EVACUATION", "Evac").scenario_id
    ev.configure(sid, EvacuationConfigureRequest(
        incident=links[0], additional_incidents=links[1:],
        policy=RoadHazardPolicy(flood_enable_impassable_closure=True)))
    ev.assess_roads(sid, g)
    if manual:
        ev.update_closures(sid, EvacuationClosuresRequest(edge_ids=sorted(g.edges)), g)
    roads = {r.edge_id: r for r in ev._sessions[sid].assessments}
    from app.disaster.evacuation.allocation_schemas import AllocationPolicy
    excluded = ar.build_edge_restriction_table(g, roads, AllocationPolicy())[3]
    want = ({"flood_policy_closure"} if flood_on else set()) | ({"fire_policy_closure"} if fire_on else set()) \
        | ({"manual_closure"} if manual else set())
    assert excluded and all(want <= set(e.reasons) for e in excluded)
