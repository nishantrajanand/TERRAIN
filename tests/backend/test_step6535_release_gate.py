"""Step 6.5.3.5 release gate: HTTP contract, restriction reasons, provenance. SYNTHETIC fixtures."""
import json

import pytest
from fastapi.testclient import TestClient

from app.api.v1.endpoints import disaster as api
from app.disaster.evacuation.schemas import EvacuationClosuresRequest, RoadHazardPolicy
from app.main import create_app
from test_step653_allocation import (
    DemandZoneInput, EvacuationConfigureRequest, EvacuationDemandRequest, EvacuationSheltersRequest,
    IncidentConfig, ShelterInput, TrafficNetworkInputRoad, _attach_flood, _mk, _stack, build_road_graph,
)

LAT = 18.520


def _road(rid, a, b, oneway="no"):
    return TrafficNetworkInputRoad(
        id=rid, name=rid, category="primary", oneway=oneway, coordinates=[[a, LAT], [b, LAT]])


GRAPH = build_road_graph([_road("r", 73.850, 73.856)], location_name="Pune")


def _provide(value):
    return lambda: value


@pytest.fixture
def http(monkeypatch):
    m, flood, fire, eq, ev = _stack()
    app = create_app()
    for dep, value in ((api._manager, m), (api._flood, flood), (api._fire, fire), (api._eq, eq), (api._evac, ev)):
        app.dependency_overrides[dep] = _provide(value)
    monkeypatch.setattr(api, "_active_road_graph", lambda: GRAPH)
    fid = _mk(m, "FLOOD", "Flood").scenario_id
    sid = _mk(m, "EVACUATION", "Evac").scenario_id
    base = f"/api/v1/disaster/scenarios/{sid}/evacuation"
    incident = {"incident_type": "FLOOD", "linked_scenario_id": fid}
    return TestClient(app), base, incident, flood, fid


def _assess(http, depth, policy=None):
    client, base, incident, flood, fid = http
    _attach_flood(flood, fid, [depth] * 16)
    body = {"incident": incident} if policy is None else {"incident": incident, "policy": policy}
    assert client.post(f"{base}/configure", json=body).status_code == 200
    res = client.post(f"{base}/assess-roads")
    assert res.status_code == 200, res.text
    return res.json()


# ---- flood default and opt-out over HTTP ----
@pytest.mark.parametrize("depth,blocked", [(0.29, False), (0.30, True), (2.0, True)])
def test_http_default_closure(http, depth, blocked):
    out = _assess(http, depth)
    assert [r["is_blocked_by_policy"] for r in out["roads"]] == [blocked] * len(out["roads"])
    assert out["effective_policy"]["flood_enable_impassable_closure"] is True
    assert out["effective_policy"]["provenance"] == "SYSTEM_DEFAULT"
    assert out["flood_closure_source"] == out["effective_policy"]["flood_closure_source"] == "DEFAULT"
    assert {f["threshold_provenance"] for r in out["roads"] for f in r["findings"]} == {"SYSTEM_DEFAULT"}


def test_http_explicit_opt_out_keeps_caution_and_delay(http):
    out = _assess(http, 2.0, {"flood_enable_impassable_closure": False})
    for road in out["roads"]:
        assert road["overall_status"] == "EXPOSED_CAUTION" and road["is_blocked_by_policy"] is False
        assert road["delay_multiplier"] == 1.6
        assert road["findings"][0]["threshold_provenance"] == "SYSTEM_DEFAULT"  # caution depth untouched
    assert out["effective_policy"]["provenance"] == "USER_DEFINED"
    assert out["flood_closure_source"] == "USER_DEFINED"
    diag = http[0].get(f"{http[1]}/diagnostics").json()
    assert diag["policy"] == out["effective_policy"]


def test_unrelated_override_keeps_flood_source_default(http):
    out = _assess(http, 2.0, {"max_samples_per_edge": 20, "provenance": "SYSTEM_DEFAULT"})
    assert out["effective_policy"]["provenance"] == "USER_DEFINED"  # submitted label is ignored
    assert out["flood_closure_source"] == "DEFAULT"
    assert out["roads"][0]["findings"][0]["threshold_provenance"] == "SYSTEM_DEFAULT"


def test_policy_round_trip_is_accepted():
    dumped = RoadHazardPolicy().model_dump()
    assert RoadHazardPolicy.model_validate(dumped).provenance == "SYSTEM_DEFAULT"  # echoed defaults stay default


# ---- strict validation over HTTP ----
ZONE = {"zone_id": "z", "name": "z", "center_lat": LAT, "center_lon": 73.85, "person_count": 4}
SHELTER = {"shelter_id": "s", "name": "s", "lat": LAT, "lon": 73.854, "capacity_persons": 9}
CIRCLE = {"center_lat": LAT, "center_lon": 73.85, "radius_m": 50}
BAD = [
    ("configure", {"incident": "@", "road_policy": {}}),
    ("configure", {"incident": "@", "policy": {"flood_enable_closure": False}}),
    ("configure", {"incident": "@", "policy": {"flood_impassable_depth_m": -1}}),
    ("configure", {"incident": "@", "policy": {"flood_impassable_depth_m": "deep"}}),
    ("configure", {"incident": "@", "policy": {"flood_enable_impassable_closure": "false"}}),
    ("configure", {"incident": "@", "policy": None}),
    ("configure", {}),
    ("configure", {"incident": "flood"}),
    ("configure", {"incident": {"incident_type": "FLOOD"}}),
    ("configure", {"incident": {"incident_type": "OTHER", "manual_circle": {**CIRCLE, "radius_km": 1}}}),
    ("configure", {"incident": {"incident_type": "OTHER", "manual_polygon": {
        "coordinates": [[73.85, 18.5], [73.86, 18.5], [73.86, 18.6]], "crs": "x"}}}),
    ("demand", {"zones": [{**ZONE, "persons_per_vehicle": 0.5}]}),
    ("demand", {"zones": [{**ZONE, "people_per_vehicle": 0.5}]}),
    ("demand", {"zones": [{**ZONE, "person_count": -1}]}),
    ("demand", {"zones": [{**ZONE, "cohorts": [{"cohort_id": "c", "person_count": 1, "typo": 1}]}]}),
    ("demand", {"zones": "all"}),
    ("shelters", {"shelters": [{**SHELTER, "capacity": 5}]}),
    ("shelters", {"shelters": [{"shelter_id": "s"}]}),
    ("closures", {"action": "shut", "edge_ids": []}),
    ("closures", {"edges": []}),
    ("assess-roads", {"edge_id": []}),
    ("snap", {"lat": 120, "lon": 0}),
    ("allocation/validate", {"polcy": {}}),
    ("allocation/run", {"policy": {"max_route": 1}}),
    ("allocation/run", {"policy": {"max_routes": 0}}),
    ("allocation/run", []),
]


@pytest.mark.parametrize("path,body", BAD)
def test_http_rejects_invalid_requests(http, path, body):
    client, base, incident, _, _ = http
    if isinstance(body, dict) and body.get("incident") == "@":
        body = {**body, "incident": incident}
    res = client.post(f"{base}/{path}", json=body)
    assert res.status_code == 422, res.text
    assert res.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize("raw", [
    '{"zones":[', '{"zones":[{"zone_id":"z","name":"z","center_lat":NaN,"center_lon":1,"person_count":1}]}',
    json.dumps({"zones": [ZONE]}).replace("4}", "Infinity}")])
def test_http_rejects_malformed_json_and_non_finite(http, raw):
    res = http[0].post(f"{http[1]}/demand", content=raw, headers={"content-type": "application/json"})
    assert res.status_code == 422


# ---- restriction reasons ----
def _allocate(roads, close=(), depth=0.0, shelter_lon=73.858, origin_lon=73.850):
    m, flood, _, _, ev = _stack()
    g = build_road_graph(roads, location_name="Pune")
    fid = _mk(m, "FLOOD", "Flood").scenario_id
    # 4 columns over 73.848..73.862; `depth` floods column 1 only (73.8515..73.855).
    _attach_flood(flood, fid, [0.0, depth, 0.0, 0.0] * 4)
    sid = _mk(m, "EVACUATION", "Evac").scenario_id
    ev.configure(sid, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fid)))
    ev.assess_roads(sid, g)
    if close:
        ids = [e for e in g.edges if any(f":{rid}:" in e for rid in close)]
        assert ids
        ev.update_closures(sid, EvacuationClosuresRequest(edge_ids=ids), g)
    ev.set_demand(sid, EvacuationDemandRequest(zones=[DemandZoneInput(
        zone_id="z", name="z", center_lat=LAT, center_lon=origin_lon, person_count=4)]))
    ev.set_shelters(sid, EvacuationSheltersRequest(shelters=[ShelterInput(
        shelter_id="s", name="s", lat=LAT, lon=shelter_lon, capacity_persons=9, operational_status="OPEN")]), g)
    return ev.run_allocation(sid, g).outcomes[0]


CHAIN = [_road("w", 73.850, 73.8516), _road("mid", 73.8516, 73.8548), _road("e", 73.8548, 73.858)]
SPLIT = [_road("w", 73.850, 73.851), _road("e", 73.857, 73.858)]
FAR = [_road("x", 73.859, 73.860), _road("y", 73.860, 73.861)]


def test_hazard_closure_is_named_only_when_it_is_the_cause():
    assert _allocate(CHAIN, depth=2.0).unallocated_reason == "HAZARD_RESTRICTION"


@pytest.mark.parametrize("close,depth", [(("mid",), 0.0), (("w", "e"), 2.0), (("mid",), 2.0)])
def test_manual_or_mixed_closures_are_not_blamed_on_hazard(close, depth):
    assert _allocate(CHAIN, close=close, depth=depth).unallocated_reason == "ROUTE_UNAVAILABLE_UNDER_RESTRICTIONS"


def test_disconnected_components_with_unrelated_closures():
    assert _allocate(SPLIT + FAR, close=("x",)).unallocated_reason == "NO_DIRECTED_ROUTE"


def test_disconnected_and_flooded_elsewhere():
    roads = SPLIT + [_road("wet", 73.8525, 73.854)]
    assert _allocate(roads, depth=2.0).unallocated_reason == "NO_DIRECTED_ROUTE"


def test_one_way_against_travel_direction():
    roads = [_road("ow", 73.858, 73.850, oneway="yes")] + FAR
    assert _allocate(roads, close=("x",)).unallocated_reason == "NO_DIRECTED_ROUTE"
