"""Step 6.5.3.2 regression tests: Allocation Integrity Corrections.

Covers all five Step 6.5.3.1 audit defects (34 focused tests):
- A. Directed edge-snap route endpoints, partial-edge cost & geometry (10 tests)
- B. Exact rational person/vehicle capacity reconciliation (8 tests)
- C. Linked hazard deletion, update, reset & multi-hazard invalidation across all 3 GETs (6 tests)
- D. Complete deterministic graph fingerprint mutations (6 tests)
- E. Simultaneous multi-reason edge exclusions (4 tests)

All graphs, demand zones, shelters, and hazard grids are SYNTHETIC fixtures.
"""

from __future__ import annotations

import copy
from collections import OrderedDict

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.disaster.earthquake.service import EarthquakeScreeningService
from app.disaster.evacuation.allocation_routing import compute_graph_fingerprint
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
from app.traffic.road_graph import RoadGraph, build_road_graph, haversine_m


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


def _dry_other(ev: EvacuationFoundationService, sid: str, policy: RoadHazardPolicy | None = None):
    ev.configure(
        sid,
        EvacuationConfigureRequest(
            incident=IncidentConfig(
                incident_type="OTHER",
                manual_circle=ManualIncidentCircle(center_lat=18.60, center_lon=73.95, radius_m=50.0),
            ),
            policy=policy or RoadHazardPolicy(),
        ),
    )


def _attach_flood(flood: FloodScreeningService, sid: str, depths: list[float]):
    elevs = [550.0] * 16
    fs = flood._get_or_create_session(sid)  # type: ignore[attr-defined]
    fs.grid = TerrainGrid(
        rows=4, cols=4, south=18.515, west=73.848, north=18.525, east=73.862,
        cell_size_m=280.0, elevations=elevs, conditioned=list(elevs),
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


def _oneway_long_graph():
    """Single ~1.05 km one-way edge A(73.850, 18.520) -> B(73.860, 18.520)."""
    return build_road_graph([
        TrafficNetworkInputRoad(
            id="ow_long", name="OW Long", category="primary", oneway="yes", maxspeed="36",
            coordinates=[[73.850, 18.520], [73.860, 18.520]],
        )
    ], location_name="Pune")


def _oneway_loop_graph():
    """One-way edge A->B with legitimate directed return loop B->C->A."""
    return build_road_graph([
        TrafficNetworkInputRoad(id="ow_ab", name="AB", category="primary", oneway="yes", maxspeed="36", coordinates=[[73.850, 18.520], [73.860, 18.520]]),
        TrafficNetworkInputRoad(id="lp_bc", name="BC", category="primary", oneway="yes", maxspeed="36", coordinates=[[73.860, 18.520], [73.855, 18.523]]),
        TrafficNetworkInputRoad(id="lp_ca", name="CA", category="primary", oneway="yes", maxspeed="36", coordinates=[[73.855, 18.523], [73.850, 18.520]]),
    ], location_name="Pune")


# ======================== A. DIRECTED EDGE SNAPS (10 tests) ========================

def test_a1_same_oneway_edge_demand_before_shelter():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A1")
    g = _oneway_long_graph()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="O", center_lat=18.520, center_lon=73.852, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="D", lat=18.520, lon=73.858, capacity_persons=50, operational_status="OPEN", max_snap_distance_m=100.0)
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_snap_distance_m=100.0)))
    rt = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0]
    expected_m = haversine_m(73.852, 18.520, 73.858, 18.520)
    assert res.summary.allocated_persons == 10
    assert rt.origin_edge_t is not None and rt.destination_edge_t is not None
    assert 0.19 < rt.origin_edge_t < 0.21 and 0.79 < rt.destination_edge_t < 0.81
    assert abs(rt.distance_m - expected_m) < 5.0
    assert abs(rt.geometry[0][0] - 73.852) < 1e-5
    assert abs(rt.geometry[-1][0] - 73.858) < 1e-5
    assert abs(rt.estimated_travel_time_s - (expected_m / 10.0)) < 1.0  # 36 kph = 10 m/s


def test_a2_same_oneway_edge_demand_after_shelter_impossible():
    """Exact audit Defect 1 reproduction: NEVER invent reverse route on one-way edge."""
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A2")
    g = _oneway_long_graph()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z_east", name="EastMid", center_lat=18.5201, center_lon=73.857, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s_west", name="WestMid", lat=18.5201, lon=73.853, capacity_persons=50, operational_status="OPEN", max_snap_distance_m=100.0)
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_snap_distance_m=100.0)))
    assert res.summary.allocated_persons == 0
    assert res.summary.unallocated_persons == 10
    assert ev.get_allocation_routes(sc.scenario_id, graph=g).routes == []


def test_a3_alternative_valid_directed_loop_around_oneway_edge():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A3")
    g = _oneway_loop_graph()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="East", center_lat=18.520, center_lon=73.858, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="West", lat=18.520, lon=73.852, capacity_persons=50, operational_status="OPEN", max_snap_distance_m=100.0)
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_snap_distance_m=100.0)))
    rt = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0]
    assert res.summary.allocated_persons == 10
    assert len(rt.edge_ids) == 4  # ow_ab(exit) -> lp_bc -> lp_ca -> ow_ab(entry)
    assert rt.partial_origin_distance_m > 150.0
    assert rt.partial_destination_distance_m > 150.0
    assert abs(rt.geometry[0][0] - 73.858) < 1e-5
    assert abs(rt.geometry[-1][0] - 73.852) < 1e-5
    assert rt.distance_m > 1000.0


def test_a4_demand_edge_snap_to_shelter_node():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A4")
    g = _oneway_long_graph()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="Mid", center_lat=18.520, center_lon=73.854, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="NodeB", lat=18.520, lon=73.860, capacity_persons=50, operational_status="OPEN", max_snap_distance_m=100.0)
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_snap_distance_m=100.0)))
    rt = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0]
    expected_m = haversine_m(73.854, 18.520, 73.860, 18.520)
    assert res.summary.allocated_persons == 10
    assert rt.origin_edge_id is not None and rt.destination_edge_id is None
    assert abs(rt.distance_m - expected_m) < 5.0
    assert abs(rt.geometry[0][0] - 73.854) < 1e-5
    assert abs(rt.geometry[-1][0] - 73.860) < 1e-5


def test_a5_demand_node_to_shelter_edge_snap():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A5")
    g = _oneway_long_graph()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="NodeA", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="Mid", lat=18.520, lon=73.856, capacity_persons=50, operational_status="OPEN", max_snap_distance_m=100.0)
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_snap_distance_m=100.0)))
    rt = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0]
    expected_m = haversine_m(73.850, 18.520, 73.856, 18.520)
    assert res.summary.allocated_persons == 10
    assert rt.origin_edge_id is None and rt.destination_edge_id is not None
    assert abs(rt.distance_m - expected_m) < 5.0
    assert abs(rt.geometry[0][0] - 73.850) < 1e-5
    assert abs(rt.geometry[-1][0] - 73.856) < 1e-5


def test_a6_different_snapped_edges_stitch_geometry_and_partial_costs():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A6")
    g = build_road_graph([
        TrafficNetworkInputRoad(id="e1", name="E1", category="primary", oneway="yes", maxspeed="36", coordinates=[[73.850, 18.520], [73.856, 18.520]]),
        TrafficNetworkInputRoad(id="e2", name="E2", category="primary", oneway="yes", maxspeed="36", coordinates=[[73.856, 18.520], [73.862, 18.520]]),
    ], location_name="Pune")
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="O", center_lat=18.520, center_lon=73.852, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="D", lat=18.520, lon=73.860, capacity_persons=50, operational_status="OPEN", max_snap_distance_m=100.0)
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_snap_distance_m=100.0)))
    rt = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0]
    expected_m = haversine_m(73.852, 18.520, 73.860, 18.520)
    assert res.summary.allocated_persons == 10
    assert len(rt.edge_ids) == 2
    assert rt.partial_origin_distance_m > 300.0
    assert rt.partial_destination_distance_m > 300.0
    assert abs(rt.distance_m - expected_m) < 5.0
    assert abs(rt.geometry[0][0] - 73.852) < 1e-5
    assert abs(rt.geometry[-1][0] - 73.860) < 1e-5


def test_a7_same_projected_position_on_edge_zero_distance_unavailable_provenance():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A7")
    g = _oneway_long_graph()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="Same", center_lat=18.520, center_lon=73.855, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="Same", lat=18.520, lon=73.855, capacity_persons=50, operational_status="OPEN", max_snap_distance_m=100.0)
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_snap_distance_m=100.0)))
    rt = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0]
    assert res.summary.allocated_persons == 10
    assert rt.distance_m == 0.0
    assert rt.estimated_cost == 0.0
    assert rt.edge_ids == []
    assert rt.cost_provenance == "UNAVAILABLE"


def test_a8_same_node_zero_distance_unavailable_provenance():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A8")
    g = _oneway_long_graph()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="A", center_lat=18.520, center_lon=73.850, person_count=5)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="A", lat=18.520, lon=73.850, capacity_persons=50, operational_status="OPEN")
    ]), g)
    ev.run_allocation(sc.scenario_id, g)
    rt = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0]
    assert rt.distance_m == 0.0
    assert rt.cost_provenance == "UNAVAILABLE"


def test_a9_bidirectional_corridor_uses_valid_reverse_edge():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A9")
    g = build_road_graph([
        TrafficNetworkInputRoad(id="bi", name="BI", category="primary", maxspeed="36", coordinates=[[73.850, 18.520], [73.860, 18.520]]),
    ], location_name="Pune")
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="East", center_lat=18.520, center_lon=73.858, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="West", lat=18.520, lon=73.852, capacity_persons=50, operational_status="OPEN", max_snap_distance_m=100.0)
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_snap_distance_m=100.0)))
    rt = ev.get_allocation_routes(sc.scenario_id, graph=g).routes[0]
    assert res.summary.allocated_persons == 10
    assert len(rt.edge_ids) == 1
    assert "bidirectional_rev" in rt.edge_ids[0]
    assert rt.origin_edge_t < rt.destination_edge_t


def test_a10_blocked_snapped_edge_prevents_routing():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "A10")
    g = _oneway_long_graph()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.update_closures(sc.scenario_id, EvacuationClosuresRequest(action="close", edge_ids=list(g.edges.keys())), g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="O", center_lat=18.520, center_lon=73.852, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="D", lat=18.520, lon=73.858, capacity_persons=50, operational_status="OPEN", max_snap_distance_m=100.0)
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g, AllocationRunRequest(policy=AllocationPolicy(max_snap_distance_m=100.0)))
    assert res.summary.allocated_persons == 0
    assert res.summary.unallocated_persons == 10
    assert res.outcomes[0].unallocated_reason == "ROUTE_UNAVAILABLE_UNDER_RESTRICTIONS"


# ======================== B. CAPACITY RECONCILIATION (8 tests) ========================

def _line_graph_3():
    return build_road_graph([
        TrafficNetworkInputRoad(id="e1", name="E1", category="primary", coordinates=[[73.850, 18.520], [73.852, 18.520]]),
        TrafficNetworkInputRoad(id="e2", name="E2", category="primary", coordinates=[[73.852, 18.520], [73.854, 18.520]]),
        TrafficNetworkInputRoad(id="e3", name="E3", category="primary", coordinates=[[73.854, 18.520], [73.856, 18.520]]),
    ], location_name="Pune")


def _assert_invariants(res, routes):
    s = res.summary
    assert s.allocated_persons + s.unallocated_persons == s.total_known_persons
    assert s.allocated_vehicles + s.unallocated_vehicles == s.total_known_vehicles
    assert sum(r.allocated_persons for r in routes) == s.allocated_persons
    assert sum(r.allocated_vehicles for r in routes) == s.allocated_vehicles
    for u in res.shelter_usage:
        assert u.allocated_persons <= u.capacity_persons
        assert u.allocated_persons + u.remaining_capacity_persons == u.capacity_persons
        assert sum(r.allocated_persons for r in routes if r.shelter_id == u.shelter_id) == u.allocated_persons


def test_b1_audit_defect2_3veh_ppv25_3shelters_cap3():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B1")
    g = _line_graph_3()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="zv", name="ZV", center_lat=18.520, center_lon=73.850, vehicle_count=3, persons_per_vehicle=2.5)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.852, capacity_persons=3, operational_status="OPEN"),
        ShelterInput(shelter_id="s2", name="S2", lat=18.520, lon=73.854, capacity_persons=3, operational_status="OPEN"),
        ShelterInput(shelter_id="s3", name="S3", lat=18.520, lon=73.856, capacity_persons=3, operational_status="OPEN"),
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    rts = ev.get_allocation_routes(sc.scenario_id, graph=g).routes
    assert res.summary.total_known_persons == 8
    assert res.summary.allocated_persons == 8
    assert res.summary.unallocated_persons == 0
    assert res.summary.allocated_vehicles == 3
    assert res.summary.unallocated_vehicles == 0
    assert [u.allocated_persons for u in res.shelter_usage] == [3, 2, 3]
    _assert_invariants(res, rts)


def test_b2_multiple_vehicle_splits_fractional_ppv():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B2")
    g = _line_graph_3()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="zv", name="ZV", center_lat=18.520, center_lon=73.850, vehicle_count=7, persons_per_vehicle=2.3)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.852, capacity_persons=5, operational_status="OPEN"),
        ShelterInput(shelter_id="s2", name="S2", lat=18.520, lon=73.854, capacity_persons=6, operational_status="OPEN"),
        ShelterInput(shelter_id="s3", name="S3", lat=18.520, lon=73.856, capacity_persons=8, operational_status="OPEN"),
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    rts = ev.get_allocation_routes(sc.scenario_id, graph=g).routes
    _assert_invariants(res, rts)
    assert res.summary.allocated_vehicles == 7


def test_b3_multiple_cohorts_sharing_limited_capacity():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B3")
    g = _line_graph_3()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="Z1", center_lat=18.520, center_lon=73.850, cohorts=[
            DemandCohortInput(cohort_id="c1", vehicle_count=3, persons_per_vehicle=2.5),
            DemandCohortInput(cohort_id="c2", person_count=10, persons_per_vehicle=3.0),
        ])
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.852, capacity_persons=6, operational_status="OPEN"),
        ShelterInput(shelter_id="s2", name="S2", lat=18.520, lon=73.854, capacity_persons=9, operational_status="OPEN"),
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    rts = ev.get_allocation_routes(sc.scenario_id, graph=g).routes
    _assert_invariants(res, rts)
    assert res.summary.unallocated_persons == 3


def test_b4_fractional_ppv_decimal_exactness_no_float_drift():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B4")
    g = _line_graph_3()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="Z1", center_lat=18.520, center_lon=73.850, vehicle_count=10, persons_per_vehicle=1.3)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.852, capacity_persons=6, operational_status="OPEN"),
        ShelterInput(shelter_id="s2", name="S2", lat=18.520, lon=73.854, capacity_persons=10, operational_status="OPEN"),
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    rts = ev.get_allocation_routes(sc.scenario_id, graph=g).routes
    assert res.summary.total_known_persons == 13
    _assert_invariants(res, rts)


def test_b5_person_only_demand_split_conserves_vehicles():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B5")
    g = _line_graph_3()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="zp", name="ZP", center_lat=18.520, center_lon=73.850, person_count=7, persons_per_vehicle=2.5)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.852, capacity_persons=3, operational_status="OPEN"),
        ShelterInput(shelter_id="s2", name="S2", lat=18.520, lon=73.854, capacity_persons=2, operational_status="OPEN"),
        ShelterInput(shelter_id="s3", name="S3", lat=18.520, lon=73.856, capacity_persons=5, operational_status="OPEN"),
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    rts = ev.get_allocation_routes(sc.scenario_id, graph=g).routes
    assert res.summary.total_known_vehicles == 3
    assert res.summary.allocated_persons == 7
    assert res.summary.allocated_vehicles == 3
    _assert_invariants(res, rts)


def test_b6_vehicle_only_partial_service_exact_residual():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B6")
    g = _line_graph_3()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="zv", name="ZV", center_lat=18.520, center_lon=73.850, vehicle_count=5, persons_per_vehicle=2.5)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.852, capacity_persons=5, operational_status="OPEN"),
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    rts = ev.get_allocation_routes(sc.scenario_id, graph=g).routes
    assert res.summary.total_known_persons == 13
    assert res.summary.allocated_vehicles == 2
    assert res.summary.unallocated_vehicles == 3
    assert res.summary.allocated_persons == 5
    assert res.summary.unallocated_persons == 8
    _assert_invariants(res, rts)


def test_b7_shelter_too_small_for_first_vehicle_leaves_all_unallocated():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B7")
    g = _line_graph_3()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="zv", name="ZV", center_lat=18.520, center_lon=73.850, vehicle_count=2, persons_per_vehicle=2.5)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="Tiny", lat=18.520, lon=73.852, capacity_persons=1, operational_status="OPEN"),
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    rts = ev.get_allocation_routes(sc.scenario_id, graph=g).routes
    assert res.summary.allocated_vehicles == 0
    assert res.summary.unallocated_vehicles == 2
    assert res.summary.unallocated_persons == 5
    assert res.outcomes[0].status == "UNSERVED"
    _assert_invariants(res, rts)


def test_b8_mixed_zones_outcomes_and_route_sums_reconcile():
    m, _, _, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "B8")
    g = _line_graph_3()
    _dry_other(ev, sc.scenario_id)
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="Z1", center_lat=18.520, center_lon=73.850, vehicle_count=4, persons_per_vehicle=2.25),
        DemandZoneInput(zone_id="z2", name="Z2", center_lat=18.520, center_lon=73.850, person_count=11, persons_per_vehicle=3.0),
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="S1", lat=18.520, lon=73.852, capacity_persons=8, operational_status="OPEN"),
        ShelterInput(shelter_id="s2", name="S2", lat=18.520, lon=73.854, capacity_persons=9, operational_status="OPEN"),
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    rts = ev.get_allocation_routes(sc.scenario_id, graph=g).routes
    _assert_invariants(res, rts)


# ======================== C. HAZARD FRESHNESS & INVALIDATION (6 tests) ========================

def _setup_flood_alloc():
    m, fl, fi, eq, ev = _stack()
    sc = _mk(m, "EVACUATION", "EvacFresh")
    fls = _mk(m, "FLOOD", "FL")
    _attach_flood(fl, fls.scenario_id, [0.0] * 16)
    g = _line_graph_3()
    ev.configure(sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fls.scenario_id)
    ))
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="Z", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="S", lat=18.520, lon=73.852, capacity_persons=50, operational_status="OPEN")
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    assert res.status == "COMPLETED"
    return m, fl, fi, eq, ev, sc, fls, g


def test_c1_delete_linked_flood_invalidates_all_three_gets():
    m, fl, _, _, ev, sc, fls, g = _setup_flood_alloc()
    fl.cleanup_scenario(fls.scenario_id)
    m.delete_scenario(fls.scenario_id)
    a = ev.get_allocation(sc.scenario_id, graph=g)
    r = ev.get_allocation_routes(sc.scenario_id, graph=g)
    d = ev.get_allocation_diagnostics(sc.scenario_id, graph=g)
    assert a.status == "EMPTY" and fls.scenario_id in a.warnings[0]
    assert r.status == "EMPTY" and r.routes == [] and r.total_routes == 0
    assert d.status == "EMPTY" and d.stale_or_invalidated is True and fls.scenario_id in (d.invalidation_reason or "")


def test_c2_delete_linked_fire_invalidates_all_three_gets():
    m, _, fi, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "EvacFireFresh")
    fis = _mk(m, "FIRE", "FI")
    _attach_fire(fi, fis.scenario_id, [STATE_UNBURNED] * 16, [0.0] * 16)
    g = _line_graph_3()
    ev.configure(sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FIRE", linked_scenario_id=fis.scenario_id)
    ))
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="Z", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="S", lat=18.520, lon=73.852, capacity_persons=50, operational_status="OPEN")
    ]), g)
    assert ev.run_allocation(sc.scenario_id, g).status == "COMPLETED"
    fi.cleanup_scenario(fis.scenario_id)
    m.delete_scenario(fis.scenario_id)
    assert ev.get_allocation(sc.scenario_id, graph=g).status == "EMPTY"
    assert ev.get_allocation_routes(sc.scenario_id, graph=g).status == "EMPTY"
    assert ev.get_allocation_diagnostics(sc.scenario_id, graph=g).stale_or_invalidated is True


def test_c3_update_linked_flood_output_invalidates_allocation():
    _, fl, _, _, ev, sc, fls, g = _setup_flood_alloc()
    fl._get_or_create_session(fls.scenario_id).depths[0] = 0.75  # type: ignore[attr-defined]
    assert ev.get_allocation(sc.scenario_id, graph=g).status == "EMPTY"
    assert ev.get_allocation_diagnostics(sc.scenario_id, graph=g).stale_or_invalidated is True


def test_c4_reset_linked_flood_invalidates_allocation():
    _, fl, _, _, ev, sc, fls, g = _setup_flood_alloc()
    fs = fl._get_or_create_session(fls.scenario_id)  # type: ignore[attr-defined]
    fs.depths = []
    fs.sim_time_s = 0.0
    assert ev.get_allocation(sc.scenario_id, graph=g).status == "EMPTY"
    assert ev.get_allocation_routes(sc.scenario_id, graph=g).status == "EMPTY"
    assert ev.get_allocation_diagnostics(sc.scenario_id, graph=g).stale_or_invalidated is True


def test_c5_multi_hazard_delete_one_preserves_other():
    m, fl, fi, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "MultiFresh")
    fls = _mk(m, "FLOOD", "FL")
    fis = _mk(m, "FIRE", "FI")
    _attach_flood(fl, fls.scenario_id, [0.0] * 16)
    _attach_fire(fi, fis.scenario_id, [STATE_UNBURNED] * 16, [0.0] * 16)
    g = _line_graph_3()
    ev.configure(sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fls.scenario_id),
        additional_incidents=[IncidentConfig(incident_type="FIRE", linked_scenario_id=fis.scenario_id)],
    ))
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="Z", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="S", lat=18.520, lon=73.852, capacity_persons=50, operational_status="OPEN")
    ]), g)
    assert ev.run_allocation(sc.scenario_id, g).status == "COMPLETED"
    fl.cleanup_scenario(fls.scenario_id)
    m.delete_scenario(fls.scenario_id)
    assert ev.get_allocation(sc.scenario_id, graph=g).status == "EMPTY"
    diag = ev.get_diagnostics(sc.scenario_id, graph=g)
    # Surviving FIRE scenario remains intact and untouched!
    assert any(inc.linked_scenario_id == fis.scenario_id for inc in diag.additional_incidents)
    assert m.get_scenario(fis.scenario_id).scenario_type == "FIRE"


def test_c6_http_all_three_get_endpoints_invalidate_after_hazard_delete():
    from app.core.config import get_settings
    from app.disaster.flood.service import get_flood_service
    from app.disaster.manager import get_disaster_manager
    from app.traffic.manager import get_traffic_manager

    client = TestClient(app)
    settings = get_settings()
    mgr = get_disaster_manager(settings)
    fl = get_flood_service(settings, mgr)
    tm = get_traffic_manager()
    with tm._lock:  # type: ignore[attr-defined]
        prev_graph = tm._graph  # type: ignore[attr-defined]
        tm._graph = _line_graph_3()  # type: ignore[attr-defined]
    fl_id = None
    ev_id = None
    try:
        fl_id = client.post("/api/v1/disaster/scenarios", json={
            "scenario_type": "FLOOD", "name": "HTTP FL", "location_name": "Pune",
            "bbox": {"south": 18.50, "west": 73.84, "north": 18.54, "east": 73.88},
        }).json()["scenario_id"]
        _attach_flood(fl, fl_id, [0.0] * 16)
        ev_id = client.post("/api/v1/disaster/scenarios", json={
            "scenario_type": "EVACUATION", "name": "HTTP EV", "location_name": "Pune",
            "bbox": {"south": 18.50, "west": 73.84, "north": 18.54, "east": 73.88},
        }).json()["scenario_id"]
        assert client.post(f"/api/v1/disaster/scenarios/{ev_id}/evacuation/configure", json={
            "incident": {"incident_type": "FLOOD", "linked_scenario_id": fl_id}
        }).status_code == 200
        assert client.post(f"/api/v1/disaster/scenarios/{ev_id}/evacuation/assess-roads", json={}).status_code == 200
        assert client.post(f"/api/v1/disaster/scenarios/{ev_id}/evacuation/demand", json={
            "zones": [{"zone_id": "z", "name": "Z", "center_lat": 18.520, "center_lon": 73.850, "person_count": 10}]
        }).status_code == 200
        assert client.post(f"/api/v1/disaster/scenarios/{ev_id}/evacuation/shelters", json={
            "shelters": [{"shelter_id": "s", "name": "S", "lat": 18.520, "lon": 73.852, "capacity_persons": 50, "operational_status": "OPEN"}]
        }).status_code == 200
        assert client.post(f"/api/v1/disaster/scenarios/{ev_id}/evacuation/allocation/run", json={}).json()["status"] == "COMPLETED"

        # Delete linked flood scenario
        assert client.delete(f"/api/v1/disaster/scenarios/{fl_id}").status_code in (200, 204)
        fl_id = None

        r_alloc = client.get(f"/api/v1/disaster/scenarios/{ev_id}/evacuation/allocation").json()
        r_routes = client.get(f"/api/v1/disaster/scenarios/{ev_id}/evacuation/allocation/routes").json()
        r_diag = client.get(f"/api/v1/disaster/scenarios/{ev_id}/evacuation/allocation/diagnostics").json()
        assert r_alloc["status"] == "EMPTY"
        assert r_routes["status"] == "EMPTY" and r_routes["routes"] == []
        assert r_diag["status"] == "EMPTY" and r_diag["stale_or_invalidated"] is True
    finally:
        with tm._lock:  # type: ignore[attr-defined]
            tm._graph = prev_graph  # type: ignore[attr-defined]
        if fl_id:
            client.delete(f"/api/v1/disaster/scenarios/{fl_id}")
        if ev_id:
            client.delete(f"/api/v1/disaster/scenarios/{ev_id}")


# ======================== D. FINGERPRINT MUTATIONS (6 tests) ========================

def _base_fp_graph() -> RoadGraph:
    return build_road_graph([
        TrafficNetworkInputRoad(id="a", name="A", category="primary", oneway="yes", lanes=2, maxspeed="40", coordinates=[[73.850, 18.520], [73.855, 18.520]]),
        TrafficNetworkInputRoad(id="b", name="B", category="residential", coordinates=[[73.855, 18.520], [73.858, 18.522]]),
    ], location_name="Pune")


def test_d1_fingerprint_changes_on_node_coord():
    g1, g2 = _base_fp_graph(), _base_fp_graph()
    nid = next(iter(g2.nodes.keys()))
    g2.nodes[nid].lat += 0.005
    assert compute_graph_fingerprint(g1) != compute_graph_fingerprint(g2)


def test_d2_fingerprint_changes_on_edge_geometry():
    g1, g2 = _base_fp_graph(), _base_fp_graph()
    eid = next(iter(g2.edges.keys()))
    g2.edges[eid].geometry.insert(1, [73.8525, 18.5208])
    assert compute_graph_fingerprint(g1) != compute_graph_fingerprint(g2)


def test_d3_fingerprint_changes_on_oneway_flag():
    g1, g2 = _base_fp_graph(), _base_fp_graph()
    eid = next(iter(g2.edges.keys()))
    g2.edges[eid].is_oneway = not g2.edges[eid].is_oneway
    assert compute_graph_fingerprint(g1) != compute_graph_fingerprint(g2)


def test_d4_fingerprint_changes_on_lanes():
    g1, g2 = _base_fp_graph(), _base_fp_graph()
    eid = next(iter(g2.edges.keys()))
    g2.edges[eid].lanes += 1
    assert compute_graph_fingerprint(g1) != compute_graph_fingerprint(g2)


def test_d5_fingerprint_changes_on_speed_provenance():
    g1, g2 = _base_fp_graph(), _base_fp_graph()
    eid = next(iter(g2.edges.keys()))
    g2.edges[eid].speed_limit_status = "estimated" if g1.edges[eid].speed_limit_status == "verified" else "verified"
    assert compute_graph_fingerprint(g1) != compute_graph_fingerprint(g2)


def test_d6_fingerprint_invariant_under_dict_order_reversal():
    g1 = _base_fp_graph()
    g2 = copy.deepcopy(g1)
    g2.nodes = OrderedDict(reversed(list(g1.nodes.items())))
    g2.edges = OrderedDict(reversed(list(g1.edges.items())))
    assert compute_graph_fingerprint(g1) == compute_graph_fingerprint(g2)


# ======================== E. MULTIPLE EXCLUSION REASONS (4 tests) ========================

def _run_multi_excl(flood_on: bool, fire_on: bool, manual_on: bool):
    m, fl, fi, _, ev = _stack()
    sc = _mk(m, "EVACUATION", "MultiExcl")
    g = _oneway_long_graph()
    primary = None
    extra: list[IncidentConfig] = []
    if flood_on:
        fls = _mk(m, "FLOOD", "FL")
        _attach_flood(fl, fls.scenario_id, [0.55] * 16)
        primary = IncidentConfig(incident_type="FLOOD", linked_scenario_id=fls.scenario_id)
    if fire_on:
        fis = _mk(m, "FIRE", "FI")
        _attach_fire(fi, fis.scenario_id, [STATE_BURNING] * 16, [85.0] * 16)
        inc_fi = IncidentConfig(incident_type="FIRE", linked_scenario_id=fis.scenario_id)
        if primary is None:
            primary = inc_fi
        else:
            extra.append(inc_fi)
    assert primary is not None
    ev.configure(sc.scenario_id, EvacuationConfigureRequest(
        incident=primary,
        additional_incidents=extra,
        policy=RoadHazardPolicy(flood_enable_impassable_closure=True, fire_close_on_active_cell=True),
    ))
    ev.assess_roads(sc.scenario_id, g)
    if manual_on:
        ev.update_closures(sc.scenario_id, EvacuationClosuresRequest(action="close", edge_ids=list(g.edges.keys())), g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z", name="Z", center_lat=18.520, center_lon=73.850, person_count=10)
    ]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s", name="S", lat=18.520, lon=73.860, capacity_persons=50, operational_status="OPEN")
    ]), g)
    res = ev.run_allocation(sc.scenario_id, g)
    diag = ev.get_allocation_diagnostics(sc.scenario_id, graph=g)
    return res, diag


def test_e1_flood_and_fire_both_reasons_preserved():
    res, diag = _run_multi_excl(flood_on=True, fire_on=True, manual_on=False)
    rs = set(res.excluded_edges_sample[0].reasons)
    assert {"flood_policy_closure", "fire_policy_closure"} <= rs
    assert diag.excluded_edges_by_reason["flood_policy_closure"] == 1
    assert diag.excluded_edges_by_reason["fire_policy_closure"] == 1


def test_e2_manual_and_flood_both_reasons_preserved():
    res, _ = _run_multi_excl(flood_on=True, fire_on=False, manual_on=True)
    rs = set(res.excluded_edges_sample[0].reasons)
    assert {"manual_closure", "flood_policy_closure"} <= rs


def test_e3_manual_and_fire_both_reasons_preserved():
    res, _ = _run_multi_excl(flood_on=False, fire_on=True, manual_on=True)
    rs = set(res.excluded_edges_sample[0].reasons)
    assert {"manual_closure", "fire_policy_closure"} <= rs


def test_e4_manual_flood_fire_all_three_reasons_preserved():
    res, diag = _run_multi_excl(flood_on=True, fire_on=True, manual_on=True)
    rs = set(res.excluded_edges_sample[0].reasons)
    assert {"manual_closure", "flood_policy_closure", "fire_policy_closure"} <= rs
    assert diag.excluded_edges_by_reason["manual_closure"] == 1
    assert diag.excluded_edges_by_reason["flood_policy_closure"] == 1
    assert diag.excluded_edges_by_reason["fire_policy_closure"] == 1
