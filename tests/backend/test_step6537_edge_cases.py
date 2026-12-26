"""Step 6.5.3.7: vehicle ordering and policy resubmission. SYNTHETIC fixtures."""
import math
import random
from fractions import Fraction

import pytest

from app.disaster.evacuation.allocation_capacity import _take_vehicles
from app.disaster.evacuation.demand import DemandCohortInput
from app.disaster.evacuation.schemas import RoadHazardPolicy
from test_step6535_release_gate import (
    LAT, SPLIT, DemandZoneInput, EvacuationConfigureRequest, EvacuationDemandRequest,
    EvacuationSheltersRequest, IncidentConfig, ShelterInput, _assess, _attach_flood, _mk, _road,
    _stack, build_road_graph, http,  # noqa: F401  (pytest fixture)
)

# Roads west of 73.852 are reachable from the origin; 73.857 and beyond are cut off.
NEAR, MID, FAR_AWAY, CUT = 73.8503, 73.8506, 73.851, 73.858


def _run(shelters, zones, roads=SPLIT):
    """shelters: [(id, lon, capacity)]; zones: [(zone_id, [(cohort_id, demand kwargs)])]."""
    m, flood, _, _, ev = _stack()
    g = build_road_graph(roads, location_name="Pune")
    fid = _mk(m, "FLOOD", "Flood").scenario_id
    _attach_flood(flood, fid, [0.0] * 16)
    sid = _mk(m, "EVACUATION", "Evac").scenario_id
    ev.configure(sid, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fid)))
    ev.assess_roads(sid, g)
    ev.set_demand(sid, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id=z, name=z, center_lat=LAT, center_lon=73.850,
                        cohorts=[DemandCohortInput(cohort_id=c, label=c, **kw) for c, kw in cohorts])
        for z, cohorts in zones]))
    ev.set_shelters(sid, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id=i, name=i, lat=LAT, lon=lon, capacity_persons=cap,
                     operational_status="OPEN") for i, lon, cap in shelters]), g)
    res = ev.run_allocation(sid, g)
    return res, ev.get_allocation_routes(sid, graph=g).routes


def _cars(count, ppv=2.5):
    return [("z", [("c", {"vehicle_count": count, "persons_per_vehicle": ppv})])]


def _placed(routes):
    return sorted((r.zone_id, r.cohort_id, r.shelter_id, r.allocated_persons, r.allocated_vehicles)
                  for r in routes)


def _check(res, routes):
    s = res.summary
    assert s.allocated_persons + s.unallocated_persons == s.total_known_persons
    assert s.allocated_vehicles + s.unallocated_vehicles == s.total_known_vehicles
    assert sum(r.allocated_persons for r in routes) == s.allocated_persons
    assert sum(r.allocated_vehicles for r in routes) == s.allocated_vehicles
    assert all(u.allocated_persons <= u.capacity_persons for u in res.shelter_usage)
    keys = [(r.zone_id, r.cohort_id, r.shelter_id) for r in routes]
    assert len(set(keys)) == len(keys)


def test_large_car_does_not_block_a_smaller_one():
    res, routes = _run([("s0", NEAR, 2)], _cars(2))  # cars carry 3 then 2
    _check(res, routes)
    assert _placed(routes) == [("z", "c", "s0", 2, 1)]
    assert res.outcomes[0].status == "PARTIALLY_SERVED"
    assert res.outcomes[0].unallocated_reason == "SHELTER_CAPACITY_EXHAUSTED"


@pytest.mark.parametrize("shelters,placed,reason", [
    ([("s0", NEAR, 2), ("s1", MID, 3)], [("s0", 2, 1), ("s1", 3, 1)], None),
    ([("s0", NEAR, 4)], [("s0", 3, 1)], "VEHICLE_LOAD_EXCEEDS_REMAINING_CAPACITY"),
    ([("s0", NEAR, 2), ("s1", CUT, 50)], [("s0", 2, 1)], "AVAILABLE_CAPACITY_UNREACHABLE"),
    ([("s0", CUT, 50)], [], "NO_DIRECTED_ROUTE"),
])
def test_multiple_shelters_partial_and_unreachable(shelters, placed, reason):
    res, routes = _run(shelters, _cars(2))
    _check(res, routes)
    assert [p[2:] for p in _placed(routes)] == placed
    assert res.outcomes[0].unallocated_reason == reason


def test_multiple_vehicle_sizes_across_cohorts_are_insertion_order_independent():
    zones = [
        ("z1", [("big", {"vehicle_count": 2, "persons_per_vehicle": 7.0}),
                ("small", {"vehicle_count": 5, "persons_per_vehicle": 1.5})]),
        ("z2", [("mid", {"vehicle_count": 4, "persons_per_vehicle": 3.3}),
                ("people", {"person_count": 11, "persons_per_vehicle": 4.0})]),
    ]
    shelters = [("s0", NEAR, 5), ("s1", MID, 8), ("s2", FAR_AWAY, 6), ("s3", CUT, 9)]
    res, routes = _run(shelters, zones)
    _check(res, routes)
    expected = (_placed(routes), [o.model_dump() for o in res.outcomes])
    rng = random.Random(7)
    for _ in range(10):
        z = [(zid, rng.sample(c, len(c))) for zid, c in rng.sample(zones, len(zones))]
        other, other_routes = _run(rng.sample(shelters, len(shelters)), z, rng.sample(SPLIT, len(SPLIT)))
        assert (_placed(other_routes), [o.model_dump() for o in other.outcomes]) == expected


def test_unbounded_vehicle_demand_stays_cheap():
    res, routes = _run([("s0", NEAR, 7), ("s1", MID, 2)], _cars(10**12))
    _check(res, routes)
    assert [p[2:] for p in _placed(routes)] == [("s0", 7, 3), ("s1", 2, 1)]


@pytest.mark.parametrize("seed", range(100))
def test_no_waiting_car_fits_any_reachable_shelter(seed):
    rng = random.Random(seed)
    count, ppv = rng.randint(1, 30), rng.choice([1.0, 1.5, 2.5, 3.3, 4.2])
    shelters = [(f"s{i}", rng.choice([NEAR, MID, CUT]), rng.randint(1, 20))
                for i in range(rng.randint(1, 4))]
    res, routes = _run(shelters, _cars(count, ppv))
    _check(res, routes)
    if res.summary.unallocated_vehicles:
        smallest = math.floor(Fraction(str(ppv)))
        left = {u.shelter_id: u.remaining_capacity_persons for u in res.shelter_usage}
        reachable = [left[i] for i, lon, _ in shelters if lon != CUT]
        # Any leftover room in a reachable shelter is too small for every remaining car.
        big_enough = [x for x in reachable if x >= smallest]
        if ppv == int(ppv):
            assert not big_enough
        else:
            assert all(x == smallest for x in big_enough)


def _by_list(total, ppv, capacities):
    waiting = [math.ceil(k * ppv) - math.ceil((k - 1) * ppv) for k in range(1, total + 1)]
    out = []
    for free in capacities:
        keep, persons, cars = [], 0, 0
        for load in waiting:
            if load <= free:
                free, persons, cars = free - load, persons + load, cars + 1
            else:
                keep.append(load)
        waiting = keep
        out.append((persons, cars))
    return out


def test_vehicle_selection_matches_a_plain_list_walk():
    rng = random.Random(1)
    for _ in range(20000):
        total = rng.randint(1, 40)
        ppv = Fraction(rng.choice(["1", "1.5", "2.5", "2.9", "3.3", "4.2", "7.01", "1.001"]))
        capacities = [rng.randint(0, 30) for _ in range(rng.randint(1, 8))]
        cursor, ahead, got = 0, set(), []
        for free in capacities:
            persons, cars, cursor = _take_vehicles(cursor, ahead, total, free, ppv)
            got.append((persons, cars))
        assert got == _by_list(total, ppv, capacities), (total, ppv, capacities)


# ---- policy resubmission over HTTP ----

DERIVED = {"provenance", "flood_closure_source", "setting_sources"}


def _read(http, policy=None, depth=2.0):
    return _assess(http, depth, policy)["effective_policy"]


def _strip(policy):
    return {k: v for k, v in policy.items() if k != "setting_sources"}


def _user(policy):
    return {k for k, v in policy["setting_sources"].items() if v == "USER_DEFINED"}


def _post(http, policy):
    client, base, incident, *_ = http
    return client.post(f"{base}/configure", json={"incident": incident, "policy": policy})


@pytest.mark.parametrize("edits", [
    {},
    {"flood_impassable_depth_m": 0.5},
    {"flood_impassable_depth_m": 0.5, "fire_heat_severe_index": 80.0, "max_sample_spacing_m": 20.0},
])
def test_read_edit_resubmit_without_sources(http, edits):
    first = _read(http, {"flood_caution_depth_m": 0.2})
    out = _read(http, {**_strip(first), **edits})
    assert _user(out) == {"flood_caution_depth_m", *edits}


def test_resubmit_without_any_derived_field_and_without_null_field(http):
    first = _read(http)
    bare = {k: v for k, v in first.items() if k not in DERIVED and v is not None}
    out = _read(http, bare)
    assert _user(out) == set() and out["provenance"] == "SYSTEM_DEFAULT"
    assert out["flood_closure_source"] == "DEFAULT"


@pytest.mark.parametrize("sources", [None, {}])
def test_returning_to_a_default_needs_metadata(http, sources):
    first = _read(http, {"flood_impassable_depth_m": 0.5})
    body = {**_strip(first), "flood_impassable_depth_m": 0.3}
    if sources is not None:
        body["setting_sources"] = sources
    res = _post(http, body)
    assert res.status_code == 400 and "flood_impassable_depth_m" in res.text
    # The rejected request changed nothing.
    client, base, *_ = http
    kept = client.post(f"{base}/assess-roads").json()["effective_policy"]
    assert kept == first
    body["setting_sources"] = {"flood_impassable_depth_m": "DEFAULT"}
    assert _user(_read(http, body)) == set()


def test_stale_echo_never_relabels_a_default(http):
    stale = _strip(_read(http))
    _read(http, {"flood_caution_depth_m": 0.2})  # someone else reconfigures
    assert _post(http, stale).status_code == 400


def test_full_echo_on_an_unconfigured_scenario_is_rejected(http):
    values = RoadHazardPolicy().model_dump(exclude={"setting_sources"})
    assert _post(http, values).status_code == 400


def test_explicit_override_of_a_default(http):
    first = _read(http)
    via_metadata = {**first, "setting_sources": {**first["setting_sources"],
                                                  "flood_impassable_depth_m": "USER_DEFINED"}}
    assert _user(_read(http, via_metadata)) == {"flood_impassable_depth_m"}
    assert _user(_read(http, {"flood_caution_depth_m": 0.1})) == {"flood_caution_depth_m"}


@pytest.mark.parametrize("reset", [None, {}])
def test_reset_to_defaults(http, reset):
    _read(http, {"flood_impassable_depth_m": 0.5})
    out = _read(http, reset)
    assert _user(out) == set() and out["flood_impassable_depth_m"] == 0.3


@pytest.mark.parametrize("sources", [
    None, "DEFAULT", [], {"flood_caution_depth_m": "SYSTEM"}, {"flood_depth": "DEFAULT"},
    {"flood_caution_depth_m": None},
])
def test_malformed_metadata_is_rejected(http, sources):
    first = _read(http)
    assert _post(http, {**first, "setting_sources": sources}).status_code == 422
