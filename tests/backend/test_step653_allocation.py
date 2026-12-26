"""Comprehensive Step 6.5.3 backend tests: Multi-Destination Evacuation Route Allocation.

NOTE: All road graphs, demand zones, cohorts, shelters, and hazard grids in this file
are clearly labeled SYNTHETIC test fixtures. Includes >= 42 focused test cases.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import time

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.disaster.earthquake.schemas import EarthquakeScenarioConfig
from app.disaster.earthquake.service import EarthquakeScreeningService
from app.disaster.evacuation.allocation_routing import (
    compute_graph_fingerprint,
    reverse_dijkstra_from_shelter,
)
from app.disaster.evacuation.allocation_schemas import AllocationPolicy, AllocationRunRequest
from app.disaster.evacuation.demand import DemandCohortInput, DemandZoneInput, EvacuationDemandRequest
from app.disaster.evacuation.road_hazard import EvacuationFoundationService
from app.disaster.evacuation.schemas import (
    EvacuationClosuresRequest,
    EvacuationConfigureRequest,
    IncidentConfig,
    ManualIncidentCircle,
    RoadHazardPolicy,
)
from app.disaster.evacuation.shelters import EvacuationSheltersRequest, ShelterInput
from app.disaster.fire.fuel import FireGrid, STATE_BURNING, STATE_UNBURNED
from app.disaster.fire.service import FireScreeningService
from app.disaster.flood.hydrology import TerrainGrid
from app.disaster.flood.service import FloodScreeningService
from app.disaster.manager import DisasterScenarioManager
from app.main import app
from app.schemas.disaster import DisasterScenarioCreateRequest, GeoBoundingBox
from app.schemas.traffic import TrafficNetworkInputRoad
from app.traffic.road_graph import build_road_graph
from app.traffic.routing import find_route


def _stack():
    s = Settings(ollama_enabled=False)
    m = DisasterScenarioManager(s)
    fl = FloodScreeningService(s, m)
    fi = FireScreeningService(s, m)
    eq = EarthquakeScreeningService(s, m)
    ev = EvacuationFoundationService(s, m, fl, fi, eq)
    return m, fl, fi, eq, ev


def _mk(m: DisasterScenarioManager, stype: str, name: str, city: str = "Pune"):
    return m.create_scenario(
        DisasterScenarioCreateRequest(
            scenario_type=stype,  # type: ignore[arg-type]
            name=name,
            location_name=city,
            bbox=GeoBoundingBox(south=18.50, west=73.84, north=18.54, east=73.88),
        )
    )


def _setup_dry_other(evac: EvacuationFoundationService, sid: str, policy: RoadHazardPolicy | None = None):
    """Configure a non-overlapping manual circle so all roads/shelters inside test area are NOT_EXPOSED_SCREENED."""
    evac.configure(
        sid,
        EvacuationConfigureRequest(
            incident=IncidentConfig(
                incident_type="OTHER",
                manual_circle=ManualIncidentCircle(center_lat=18.59, center_lon=73.95, radius_m=50.0),
            ),
            policy=policy or RoadHazardPolicy(),
        ),
    )


def _attach_flood(flood: FloodScreeningService, sid: str, depths: list[float], elevs: list[float | None] | None = None):
    el = elevs if elevs is not None else [550.0] * 16
    fs = flood._get_or_create_session(sid)  # type: ignore[attr-defined]
    fs.grid = TerrainGrid(
        rows=4, cols=4, south=18.515, west=73.848, north=18.525, east=73.862,
        cell_size_m=280.0, elevations=el, conditioned=list(el),
        pits_filled=0, flow_dir=[-1] * 16, slope_deg=[0.0] * 16, flow_acc=[1] * 16,
    )
    fs.depths = list(depths)


def _attach_fire(fire: FireScreeningService, sid: str, states: list[int], heats: list[float]):
    fs = fire._get_or_create_session(sid)  # type: ignore[attr-defined]
    fs.grid = FireGrid(
        rows=4, cols=4, south=18.515, west=73.848, north=18.525, east=73.862,
        cell_height_m=278.0, cell_width_m=369.0, cell_area_m2=102582.0,
        fuel_class=["urban_building"] * 16, fuel_load=[0.5] * 16,
        fuel_provenance=["ESTIMATED"] * 16, eligible=[True] * 16,
    )
    fs.states = list(states)
    fs.heat_indices = list(heats)


def _graph_diamond():
    """SYNTHETIC diamond graph: origin W -> N/S -> east shelter E."""
    return build_road_graph([
        TrafficNetworkInputRoad(id="wn", name="WN", category="primary", coordinates=[[73.850, 18.520], [73.854, 18.522]]),
        TrafficNetworkInputRoad(id="ne", name="NE", category="primary", coordinates=[[73.854, 18.522], [73.858, 18.520]]),
        TrafficNetworkInputRoad(id="ws", name="WS", category="primary", coordinates=[[73.850, 18.520], [73.854, 18.518]]),
        TrafficNetworkInputRoad(id="se", name="SE", category="primary", coordinates=[[73.854, 18.518], [73.858, 18.520]]),
    ], location_name="Pune")


def _graph_oneway():
    return build_road_graph([
        TrafficNetworkInputRoad(id="ow", name="OW", category="primary", oneway="yes", coordinates=[[73.850, 18.520], [73.854, 18.520]]),
    ], location_name="Pune")


def _graph_disconnected():
    return build_road_graph([
        TrafficNetworkInputRoad(id="c0", name="West", category="primary", coordinates=[[73.850, 18.520], [73.852, 18.520]]),
        TrafficNetworkInputRoad(id="c1", name="East", category="primary", coordinates=[[73.860, 18.520], [73.862, 18.520]]),
    ], location_name="Pune")


def _graph_grid(side: int = 10):
    roads = []
    for r in range(side):
        for c in range(side - 1):
            roads.append(TrafficNetworkInputRoad(
                id=f"h_{r}_{c}", name="H", category="residential",
                coordinates=[[73.850 + c * 0.0005, 18.516 + r * 0.0005], [73.850 + (c + 1) * 0.0005, 18.516 + r * 0.0005]],
            ))
    for r in range(side - 1):
        for c in range(side):
            roads.append(TrafficNetworkInputRoad(
                id=f"v_{r}_{c}", name="V", category="residential",
                coordinates=[[73.850 + c * 0.0005, 18.516 + r * 0.0005], [73.850 + c * 0.0005, 18.516 + (r + 1) * 0.0005]],
            ))
    return build_road_graph(roads, location_name="Pune")


# ======================== A. DIRECTED ROUTING (7 tests) ========================

def test_a1_oneway_forward_route_succeeds():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A1")
    g = _graph_oneway()
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="Start", center_lat=18.520, center_lon=73.850, person_count=20)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="End", lat=18.520, lon=73.854, capacity_persons=50, operational_status="OPEN")
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    assert res.status == "COMPLETED"
    assert res.summary.allocated_persons == 20
    assert res.summary.unallocated_persons == 0


def test_a2_oneway_reverse_direction_impossible():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A2")
    g = _graph_oneway()
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="End", center_lat=18.520, center_lon=73.854, person_count=20)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="Start", lat=18.520, lon=73.850, capacity_persons=50, operational_status="OPEN")
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    assert res.summary.allocated_persons == 0
    assert res.summary.unallocated_persons == 20
    assert res.outcomes[0].unallocated_reason in ("NO_DIRECTED_ROUTE", "HAZARD_RESTRICTION")


def test_a3_multiple_shelters_picks_closest():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A3")
    g = build_road_graph([
        TrafficNetworkInputRoad(id="a", name="A", category="primary", coordinates=[[73.850, 18.520], [73.852, 18.520]]),
        TrafficNetworkInputRoad(id="b", name="B", category="primary", coordinates=[[73.852, 18.520], [73.858, 18.520]]),
    ], location_name="Pune")
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="O", center_lat=18.520, center_lon=73.850, person_count=25)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="sh-far", name="Far", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN"),
        ShelterInput(shelter_id="sh-near", name="Near", lat=18.520, lon=73.852, capacity_persons=100, operational_status="OPEN"),
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    rts = ev.get_allocation_routes(sc.scenario_id, graph=g)
    assert rts.routes[0].shelter_id == "sh-near"
    assert res.summary.used_shelters == 1


def test_a4_disconnected_components_unroutable():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A4")
    g = _graph_disconnected()
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="W", center_lat=18.520, center_lon=73.850, person_count=15)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="E", lat=18.520, lon=73.862, capacity_persons=100, operational_status="OPEN")
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    assert res.summary.allocated_persons == 0
    assert res.summary.unallocated_persons == 15


def test_a5_missing_graph_fails_validation():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A5")
    v = ev.validate_allocation(sc.scenario_id, None)
    assert v.valid is False
    assert any(i.code == "ROAD_GRAPH_MISSING" for i in v.issues)


def test_a6_empty_graph_fails_run():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A6")
    with pytest.raises(ValueError, match="validation failed"):
        ev.run_allocation(sc.scenario_id, build_road_graph([], location_name="Pune"))


def test_a7_deterministic_equal_cost_diamond_paths():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A7")
    g = _graph_diamond()
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="W", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="E", lat=18.520, lon=73.858, capacity_persons=50, operational_status="OPEN")
    ]), g)
    ev.run_allocation(sc.scenario_id, g)
    r1 = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0].edge_ids
    ev.run_allocation(sc.scenario_id, g)
    r2 = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0].edge_ids
    assert r1 == r2 and len(r1) == 2


# ======================== B. ROAD RESTRICTIONS (8 tests) ========================

def test_b1_manual_closure_forces_detour():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B1")
    g = _graph_diamond()
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    wn_eids = [eid for eid in g.edges if "wn" in eid]
    ev.update_closures(sc.scenario_id, EvacuationClosuresRequest(action="close", edge_ids=wn_eids), g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="W", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="E", lat=18.520, lon=73.858, capacity_persons=50, operational_status="OPEN")
    ]), g)
    ev.run_allocation(sc.scenario_id, g)
    r = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0]
    assert all("wn" not in eid for eid in r.edge_ids)
    assert any("ws" in eid for eid in r.edge_ids)


def test_b2_flood_policy_closure_blocks_only_when_enabled():
    m, fl, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B2")
    fsc = _mk(m, "FLOOD", "FL")
    depths = [0.0] * 16
    depths[2 * 4 + 1] = 0.45  # hits mid-west cell only
    _attach_flood(fl, fsc.scenario_id, depths)
    g = _graph_oneway()
    ev.configure(sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fsc.scenario_id),
        policy=RoadHazardPolicy(flood_enable_impassable_closure=True),
    ))
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="O", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="D", lat=18.520, lon=73.854, capacity_persons=50, operational_status="OPEN")
    ]), g)
    diag = ev.get_allocation_diagnostics(sc.scenario_id, graph=g)
    assert diag.status == "EMPTY"


def test_b3_fire_policy_closure_blocks_active_cell():
    m, _, fi, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B3")
    fisc = _mk(m, "FIRE", "FI")
    st = [STATE_UNBURNED] * 16
    st[2 * 4 + 1] = STATE_BURNING
    _attach_fire(fi, fisc.scenario_id, st, [80.0 if x == STATE_BURNING else 5.0 for x in st])
    g = _graph_oneway()
    ev.configure(sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FIRE", linked_scenario_id=fisc.scenario_id),
        policy=RoadHazardPolicy(fire_close_on_active_cell=True),
    ))
    ra = ev.assess_roads(sc.scenario_id, g)
    assert ra.roads[0].is_blocked_by_policy is True
    assert ra.roads[0].overall_status == "HAZARD_IMPACTED"


def test_b4_earthquake_caution_does_not_auto_close_road():
    m, _, _, eq, ev = _stack()
    sc = _mk(m, "EVACUATION", "B4")
    esc = _mk(m, "EARTHQUAKE", "EQ")
    eq.configure(esc.scenario_id, EarthquakeScenarioConfig(magnitude_mw=7.2, focal_depth_km=5.0, analysis_radius_km=6.0))
    asyncio.run(eq.prepare(esc.scenario_id))
    g = _graph_oneway()
    ev.configure(sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="EARTHQUAKE", linked_scenario_id=esc.scenario_id),
    ))
    ra = ev.assess_roads(sc.scenario_id, g)
    assert ra.roads[0].is_blocked_by_policy is False
    assert ra.roads[0].manual_closure is False


def test_b5_missing_hazard_excluded_by_default():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B5")
    g = _graph_oneway()
    _setup_dry_other(ev, sc.scenario_id)
    # Intentionally DO NOT run assess_roads -> unassessed edges!
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="O", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="D", lat=18.520, lon=73.854, capacity_persons=50, operational_status="OPEN")
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(missing_hazard_policy="EXCLUDE_AFFECTED")))
    assert res.excluded_edges_count == len(g.edges)
    assert res.summary.allocated_persons == 0


def test_b6_allow_with_uncertainty_marks_route_uncertain():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B6")
    g = _graph_oneway()
    _setup_dry_other(ev, sc.scenario_id)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="O", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="D", lat=18.520, lon=73.854, capacity_persons=50, operational_status="OPEN")
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(missing_hazard_policy="ALLOW_WITH_UNCERTAINTY")))
    assert res.summary.allocated_persons == 10
    rt = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0]
    assert rt.uncertainty_status == "UNCERTAIN_COVERAGE"
    assert rt.uncertain_edge_count >= 1


def test_b7_reopened_road_restores_shortest_route():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B7")
    g = _graph_diamond()
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    wn_eids = [eid for eid in g.edges if "wn" in eid]
    ev.update_closures(sc.scenario_id, EvacuationClosuresRequest(action="close", edge_ids=wn_eids), g)
    ev.update_closures(sc.scenario_id, EvacuationClosuresRequest(action="reopen", edge_ids=wn_eids), g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="W", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="E", lat=18.520, lon=73.858, capacity_persons=50, operational_status="OPEN")
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    assert res.summary.allocated_persons == 10
    assert res.excluded_edges_count == 0


def test_b8_multi_hazard_findings_preserved_in_allocation_exclusion():
    m, fl, fi, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B8")
    fls = _mk(m, "FLOOD", "FL8")
    fis = _mk(m, "FIRE", "FI8")
    _attach_flood(fl, fls.scenario_id, [0.15] * 16)
    _attach_fire(fi, fis.scenario_id, [STATE_BURNING] * 16, [85.0] * 16)
    ev.configure(sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fls.scenario_id),
        additional_incidents=[IncidentConfig(incident_type="FIRE", linked_scenario_id=fis.scenario_id)],
    ))
    ra = ev.assess_roads(sc.scenario_id, _graph_oneway())
    assert {f.hazard_type for f in ra.roads[0].findings} == {"FLOOD", "FIRE"}


# ======================== C. CAPACITY (9 tests) ========================

def _run_cap_case(persons_list, shelters_spec, graph=None):
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "Cap")
    g = graph or _graph_diamond()
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id=f"z{i}", name=f"Z{i}", center_lat=18.520, center_lon=73.850, person_count=p)
        for i, p in enumerate(persons_list)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=shelters_spec), g)
    res = ev.run_allocation(sc.scenario_id, g)
    return ev, res, g


def test_c1_single_zone_single_shelter():
    _, r, _ = _run_cap_case([40], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")])
    assert r.summary.allocated_persons == 40 and r.summary.remaining_capacity_persons == 60


def test_c2_multi_zone_multi_shelter():
    _, r, _ = _run_cap_case([60, 60], [
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=70, operational_status="OPEN"),
        ShelterInput(shelter_id="s2", name="S2", lat=18.522, lon=73.854, capacity_persons=70, operational_status="OPEN"),
    ])
    assert r.summary.allocated_persons == 120 and r.summary.unallocated_persons == 0 and r.summary.used_shelters == 2


def test_c3_capacity_exactly_sufficient():
    _, r, _ = _run_cap_case([100], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")])
    assert r.summary.allocated_persons == 100 and r.summary.remaining_capacity_persons == 0 and r.summary.unallocated_persons == 0


def test_c4_capacity_exceeded_preserves_unallocated():
    _, r, _ = _run_cap_case([150], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")])
    assert r.summary.allocated_persons == 100 and r.summary.unallocated_persons == 50
    assert r.outcomes[0].status == "PARTIALLY_SERVED"
    assert r.outcomes[0].unallocated_reason == "SHELTER_CAPACITY_EXHAUSTED"


def test_c5_cohort_split_across_two_shelters():
    ev, r, g = _run_cap_case([100], [
        ShelterInput(shelter_id="s1", name="Near", lat=18.522, lon=73.854, capacity_persons=40, operational_status="OPEN"),
        ShelterInput(shelter_id="s2", name="Far", lat=18.520, lon=73.858, capacity_persons=80, operational_status="OPEN"),
    ])
    rts = ev.get_allocation_routes(sc_id := r.scenario_id, graph=g).routes
    assert len(rts) == 2
    assert sum(rt.allocated_persons for rt in rts) == 100
    assert r.summary.remaining_capacity_persons == 20


def test_c6_zero_capacity_ineligible():
    _, r, _ = _run_cap_case([50], [ShelterInput(shelter_id="s0", name="Zero", lat=18.520, lon=73.858, capacity_persons=0, operational_status="OPEN")])
    assert r.summary.eligible_shelters == 0 and r.summary.allocated_persons == 0 and r.summary.unallocated_persons == 50


def test_c7_unknown_capacity_never_unlimited():
    _, r, _ = _run_cap_case([50], [ShelterInput(shelter_id="sn", name="None", lat=18.520, lon=73.858, capacity_persons=None, operational_status="OPEN")])
    assert r.summary.eligible_shelters == 0 and r.summary.allocated_persons == 0


def test_c8_unapproved_candidate_never_allocated():
    _, r, _ = _run_cap_case([50], [ShelterInput(shelter_id="sc", name="Cand", lat=18.520, lon=73.858, approval_status="UNAPPROVED_CANDIDATE", capacity_persons=500, operational_status="OPEN")])
    assert r.summary.eligible_shelters == 0 and r.summary.allocated_persons == 0


def test_c9_all_shelters_full_unserved_second_zone():
    _, r, _ = _run_cap_case([50, 50], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=50, operational_status="OPEN")])
    assert r.summary.served_items == 1 and r.summary.unserved_items == 1
    assert r.summary.allocated_persons == 50 and r.summary.unallocated_persons == 50


# ======================== D. DEMAND ACCOUNTING (7 tests) ========================

def test_d1_person_demand_reconciles():
    _, r, _ = _run_cap_case([101], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=80, operational_status="OPEN")])
    assert r.summary.allocated_persons + r.summary.unallocated_persons == r.summary.total_known_persons == 101


def test_d2_vehicle_demand_reconciles():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "D2")
    g = _graph_diamond()
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="zv", name="ZV", center_lat=18.520, center_lon=73.850, vehicle_count=10, persons_per_vehicle=2.5)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")
    ]), g)
    r = ev.run_allocation(sc.scenario_id, g)
    assert r.summary.allocated_vehicles + r.summary.unallocated_vehicles == r.summary.total_known_vehicles == 10


def test_d3_mixed_cohorts_and_unavailable():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "D3")
    g = _graph_diamond()
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="zm", name="Mix", center_lat=18.520, center_lon=73.850, cohorts=[
            DemandCohortInput(cohort_id="c1", person_count=30),
            DemandCohortInput(cohort_id="c2", source="UNAVAILABLE"),
        ])
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")
    ]), g)
    r = ev.run_allocation(sc.scenario_id, g)
    assert r.summary.allocated_persons == 30
    assert r.summary.unavailable_demand_items == 1
    assert r.summary.partially_known_zones == 1


def test_d4_explicit_zero_demand():
    _, r, _ = _run_cap_case([0], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")])
    assert r.summary.explicit_zero_items == 1 and r.summary.total_known_persons == 0 and r.summary.allocated_persons == 0


def test_d5_unavailable_demand_not_zero():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "D5")
    g = _graph_diamond()
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="zu", name="Unavail", center_lat=18.520, center_lon=73.850, source="UNAVAILABLE")
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")
    ]), g)
    r = ev.run_allocation(sc.scenario_id, g)
    assert r.summary.unavailable_demand_items == 1 and r.summary.explicit_zero_items == 0


def test_d6_no_discarded_demand_on_failure():
    _, r, _ = _run_cap_case([200, 300], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=120, operational_status="OPEN")])
    assert r.summary.allocated_persons == 120
    assert r.summary.unallocated_persons == 380
    assert r.summary.allocated_persons + r.summary.unallocated_persons == 500


def test_d7_city_mismatch_rejected():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "D7", city="Mumbai")
    g = _graph_diamond()  # location_name="Pune"
    v = ev.validate_allocation(sc.scenario_id, g)
    assert any(i.code == "CITY_MISMATCH" for i in v.issues)
    assert v.can_run is False


# ======================== E. ISOLATION & DETERMINISM (8 tests) ========================

def test_e1_multiple_scenarios_isolated():
    m, _, _, _, ev = _stack()
    s1, s2 = _mk(m, "EVACUATION", "E1A"), _mk(m, "EVACUATION", "E1B")
    g = _graph_diamond()
    _setup_dry_other(ev, s1.scenario_id)
    ev.assess_roads(s1.scenario_id, g)
    ev.set_demand(s1.scenario_id, EvacuationDemandRequest(zones=[DemandZoneInput(zone_id="z", name="Z", center_lat=18.520, center_lon=73.850, person_count=10)]))
    ev.set_shelters(s1.scenario_id, EvacuationSheltersRequest(shelters=[ShelterInput(shelter_id="sh", name="S", lat=18.520, lon=73.858, capacity_persons=50, operational_status="OPEN")]), g)
    ev.run_allocation(s1.scenario_id, g)
    assert ev.get_allocation(s2.scenario_id, graph=g).status == "EMPTY"


def test_e2_repeated_runs_identical():
    ev, r1, g = _run_cap_case([60, 40], [
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=50, operational_status="OPEN"),
        ShelterInput(shelter_id="s2", name="S2", lat=18.522, lon=73.854, capacity_persons=60, operational_status="OPEN"),
    ])
    r2 = ev.run_allocation(r1.scenario_id, g)
    assert r1.summary == r2.summary
    assert [(o.zone_id, o.allocated_persons, o.status) for o in r1.outcomes] == [(o.zone_id, o.allocated_persons, o.status) for o in r2.outcomes]


def test_e3_demand_change_invalidates_allocation():
    ev, r, g = _run_cap_case([30], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")])
    ev.set_demand(r.scenario_id, EvacuationDemandRequest(zones=[DemandZoneInput(zone_id="z0", name="Z0", center_lat=18.520, center_lon=73.850, person_count=40)]))
    assert ev.get_allocation(r.scenario_id, graph=g).status == "EMPTY"
    assert ev.get_allocation_diagnostics(r.scenario_id, graph=g).stale_or_invalidated is True


def test_e4_shelter_change_invalidates_allocation():
    ev, r, g = _run_cap_case([30], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")])
    ev.set_shelters(r.scenario_id, EvacuationSheltersRequest(shelters=[ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=20, operational_status="OPEN")]), g)
    assert ev.get_allocation(r.scenario_id, graph=g).status == "EMPTY"


def test_e5_graph_change_invalidates_allocation():
    ev, r, g1 = _run_cap_case([30], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")])
    g2 = _graph_oneway()
    assert compute_graph_fingerprint(g1) != compute_graph_fingerprint(g2)
    assert ev.get_allocation(r.scenario_id, graph=g2).status == "EMPTY"


def test_e6_closure_change_invalidates_allocation():
    ev, r, g = _run_cap_case([30], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")])
    eid = next(iter(g.edges.keys()))
    ev.update_closures(r.scenario_id, EvacuationClosuresRequest(action="close", edge_ids=[eid]), g)
    assert ev.get_allocation(r.scenario_id, graph=g).status == "EMPTY"


def test_e7_parent_deletion_cleans_allocation():
    ev, r, g = _run_cap_case([30], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")])
    ev.cleanup_scenario(r.scenario_id)
    assert ev.get_allocation(r.scenario_id, graph=g).status == "EMPTY"


def test_e8_concurrent_allocation_and_reads_safe():
    ev, r, g = _run_cap_case([50], [ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.858, capacity_persons=100, operational_status="OPEN")])
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(ev.get_allocation, r.scenario_id, graph=g) for _ in range(8)]
        futs.append(ex.submit(ev.run_allocation, r.scenario_id, g))
        out = [f.result(timeout=5.0) for f in futs]
    assert all(x.scenario_id == r.scenario_id for x in out)


# ======================== F. RESOURCE LIMITS, API & BENCHMARK (5 tests) ========================

def test_f1_graph_expansion_limit_marks_partial():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "F1")
    g = _graph_grid(8)  # 64 nodes
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="SW", center_lat=18.516, center_lon=73.850, person_count=20)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="NE", lat=18.5195, lon=73.8535, capacity_persons=100, operational_status="OPEN")
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_graph_expansions=10)))
    assert res.status == "PARTIAL"
    assert res.complete is False
    assert res.limit_reached is True


def test_f2_route_limit_marks_partial():
    ev, r, g = _run_cap_case([50], [
        ShelterInput(shelter_id="s1", name="S1", lat=18.522, lon=73.854, capacity_persons=20, operational_status="OPEN"),
        ShelterInput(shelter_id="s2", name="S2", lat=18.520, lon=73.858, capacity_persons=50, operational_status="OPEN"),
    ])
    res = ev.run_allocation(r.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_routes=1)))
    assert res.status == "PARTIAL"
    assert res.limit_reached is True
    assert res.summary.total_routes_created == 1


def test_f3_api_endpoints_and_framework_only():
    client = TestClient(app)
    sid = client.post(
        "/api/v1/disaster/scenarios",
        json={"scenario_type": "EVACUATION", "name": "API 653", "location_name": "Pune", "bbox": {"south": 18.50, "west": 73.84, "north": 18.54, "east": 73.88}},
    ).json()["scenario_id"]
    try:
        assert client.get(f"/api/v1/disaster/scenarios/{sid}/state").json()["framework_only"] is True
        assert client.post(f"/api/v1/disaster/scenarios/{sid}/evacuation/allocation/validate").status_code == 200
        assert client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/allocation").status_code == 200
        assert client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/allocation/routes").status_code == 200
        assert client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/allocation/diagnostics").status_code == 200
        assert client.delete(f"/api/v1/disaster/scenarios/{sid}/evacuation/allocation").status_code == 204
    finally:
        client.delete(f"/api/v1/disaster/scenarios/{sid}")
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/allocation").status_code == 404


def test_f4_existing_traffic_routing_unchanged():
    g = _graph_diamond()
    nodes = sorted(g.nodes.keys())
    rt = find_route(g, nodes[0], nodes[-1], mode="travel_time")
    assert rt.reachable is True and len(rt.edge_ids) == 2


def test_f5_cpu_benchmark_10x10_grid_10_shelters():
    g = _graph_grid(10)  # 100 nodes, 360 directed edges
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "Bench")
    _setup_dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id=f"z{i}", name=f"Z{i}", center_lat=18.516 + (i % 5) * 0.0005, center_lon=73.850 + (i // 5) * 0.0005, person_count=25)
        for i in range(15)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id=f"s{i}", name=f"S{i}", lat=18.519 + (i % 2) * 0.0005, lon=73.852 + (i // 2) * 0.0005, capacity_persons=50, operational_status="OPEN")
        for i in range(10)
    ]), g)
    t0 = time.perf_counter()
    res = ev.run_allocation(sc.scenario_id, g)
    ms = (time.perf_counter() - t0) * 1000.0
    assert res.status == "COMPLETED"
    assert res.summary.allocated_persons + res.summary.unallocated_persons == 375
    assert ms < 2000.0
