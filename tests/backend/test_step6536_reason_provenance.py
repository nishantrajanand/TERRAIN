"""Step 6.5.3.6: unallocated reasons and per-setting provenance. SYNTHETIC fixtures."""
import math
import random

import pytest
from pydantic import ValidationError

from app.disaster.evacuation.schemas import RoadHazardPolicy
from test_step6533_integrity_audit import _setup, _zone
from test_step6535_release_gate import (
    LAT, SPLIT, DemandZoneInput, EvacuationConfigureRequest, EvacuationDemandRequest,
    EvacuationSheltersRequest, IncidentConfig, ShelterInput, _assess, _attach_flood, _mk, _stack,
    build_road_graph, http,  # noqa: F401  (pytest fixture)
)


def _split(shelters, **demand):
    """Origin at 73.850. Shelters west of 73.852 are reachable; east of 73.857 are cut off."""
    m, flood, _, _, ev = _stack()
    g = build_road_graph(SPLIT, location_name="Pune")
    fid = _mk(m, "FLOOD", "Flood").scenario_id
    _attach_flood(flood, fid, [0.0] * 16)
    sid = _mk(m, "EVACUATION", "Evac").scenario_id
    ev.configure(sid, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fid)))
    ev.assess_roads(sid, g)
    ev.set_demand(sid, EvacuationDemandRequest(zones=[DemandZoneInput(
        zone_id="z", name="z", center_lat=LAT, center_lon=73.850, **demand)]))
    ev.set_shelters(sid, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id=f"s{i}", name=f"s{i}", lat=LAT, lon=lon, capacity_persons=cap,
                     operational_status="OPEN") for i, (lon, cap) in enumerate(shelters)]), g)
    res = ev.run_allocation(sid, g)
    return res, ev.get_allocation_routes(sid, graph=g).routes


@pytest.mark.parametrize("shelters,allocated,reason", [
    ([(73.851, 50)], 10, None),                                                   # fully reachable
    ([(73.851, 5), (73.858, 50)], 5, "AVAILABLE_CAPACITY_UNREACHABLE"),           # partially reachable
    ([(73.858, 50)], 0, "NO_DIRECTED_ROUTE"),                                     # fully disconnected
    ([(73.851, 5)], 5, "SHELTER_CAPACITY_EXHAUSTED"),                             # truly full
    ([(73.851, 5), (73.858, 1)], 5, "VEHICLE_LOAD_EXCEEDS_REMAINING_CAPACITY"),   # spare too small
])
def test_reason_matches_evidence(shelters, allocated, reason):
    res, _ = _split(shelters, person_count=10)
    assert (res.summary.allocated_persons, res.summary.unallocated_persons) == (allocated, 10 - allocated)
    assert res.outcomes[0].unallocated_reason == reason


def test_later_smaller_vehicle_uses_passed_over_shelter():
    res, routes = _split([(73.8505, 2), (73.851, 3)], vehicle_count=2, persons_per_vehicle=2.5)
    assert res.summary.unallocated_vehicles == 0 and res.outcomes[0].unallocated_reason is None
    assert sorted((r.shelter_id, r.allocated_persons, r.allocated_vehicles) for r in routes) == [
        ("s0", 2, 1), ("s1", 3, 1)]


@pytest.mark.parametrize("seed", range(150))
def test_randomized_conservation_and_exhaustion(seed):
    rng = random.Random(seed)
    mode = rng.choice(["person_count", "vehicle_count"])
    count, ppv = rng.randint(1, 30), rng.choice([1.0, 1.5, 2.5, 3.0, 4.2])
    shelters = [(rng.choice([73.8505, 73.851, 73.858]), rng.randint(1, 20)) for _ in range(rng.randint(1, 4))]
    res, routes = _split(shelters, persons_per_vehicle=ppv, **{mode: count})
    s = res.summary
    assert s.allocated_persons + s.unallocated_persons == s.total_known_persons
    assert s.allocated_vehicles + s.unallocated_vehicles == s.total_known_vehicles
    assert sum(r.allocated_persons for r in routes) == s.allocated_persons
    assert sum(r.allocated_vehicles for r in routes) == s.allocated_vehicles
    assert len({r.shelter_id for r in routes}) == len(routes)  # one route per shelter
    assert all(0 < r.allocated_vehicles <= r.allocated_persons <= r.allocated_vehicles * math.ceil(ppv)
               for r in routes)
    assert all(u.allocated_persons <= u.capacity_persons for u in res.shelter_usage)
    left = {u.shelter_id: u.remaining_capacity_persons for u in res.shelter_usage}
    if res.outcomes[0].unallocated_reason == "SHELTER_CAPACITY_EXHAUSTED":
        assert all(v == 0 for v in left.values())
    if res.outcomes[0].unallocated_reason == "AVAILABLE_CAPACITY_UNREACHABLE":
        assert any(left.get(f"s{i}", 0) > 0 for i, (lon, _) in enumerate(shelters) if lon == 73.858)


def _user_set(policy):
    return {k for k, v in policy["setting_sources"].items() if v == "USER_DEFINED"}


def test_partial_full_reconfigure_and_reset_provenance(http):
    partial = _assess(http, 2.0, {"flood_caution_depth_m": 0.2})
    assert _user_set(partial["effective_policy"]) == {"flood_caution_depth_m"}
    finding = partial["roads"][0]["findings"][0]  # blocked: threshold is the untouched impassable depth
    assert (finding["threshold_setting"], finding["threshold_provenance"]) == (
        "flood_impassable_depth_m", "SYSTEM_DEFAULT")

    shallow = _assess(http, 0.25, {"flood_caution_depth_m": 0.2})["roads"][0]["findings"][0]
    assert (shallow["threshold_setting"], shallow["threshold_provenance"]) == (
        "flood_caution_depth_m", "USER_DEFINED")

    values = RoadHazardPolicy().model_dump(exclude={"provenance", "flood_closure_source", "setting_sources"})
    full = _assess(http, 2.0, {**values, "setting_sources": dict.fromkeys(values, "USER_DEFINED")})["effective_policy"]
    assert _user_set(full) == set(values)

    reset = _assess(http, 2.0)["effective_policy"]  # reconfigure without a policy
    assert _user_set(reset) == set() and reset["provenance"] == "SYSTEM_DEFAULT"


def test_read_edit_write_marks_only_the_edited_setting(http):
    policy = _assess(http, 2.0)["effective_policy"]
    policy["flood_impassable_depth_m"] = 0.5
    out = _assess(http, 2.0, policy)["effective_policy"]
    assert _user_set(out) == {"flood_impassable_depth_m"}


def test_unknown_setting_source_key_rejected():
    with pytest.raises(ValidationError, match="Unknown setting_sources"):
        RoadHazardPolicy(setting_sources={"flood_depth": "DEFAULT"})
