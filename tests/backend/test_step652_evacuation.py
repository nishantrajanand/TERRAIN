"""Comprehensive Step 6.5.2 backend tests: Demand, Shelter Registry, Facilities & Snapping.

NOTE: All demand zones, cohorts, shelters, facilities, and road graphs in this file
are clearly labeled SYNTHETIC test fixtures.
"""

from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.disaster.earthquake.service import EarthquakeScreeningService
from app.disaster.evacuation.demand import (
    DemandCohortInput,
    DemandZoneInput,
    EvacuationDemandRequest,
    MAX_DEMAND_COHORTS,
    MAX_DEMAND_ZONES,
    compute_release_schedule,
    persons_to_vehicles_ceil,
)
from app.disaster.evacuation.road_hazard import EvacuationFoundationService
from app.disaster.evacuation.schemas import (
    EvacuationConfigureRequest,
    IncidentConfig,
    ManualIncidentCircle,
)
from app.disaster.evacuation.shelters import (
    EMPTY_FACILITIES_MESSAGE,
    EvacuationSheltersRequest,
    FacilityCandidateInput,
    ShelterInput,
    SnapRequest,
    snap_coord_to_graph,
)
from app.disaster.fire.service import FireScreeningService
from app.disaster.flood.hydrology import TerrainGrid
from app.disaster.flood.service import FloodScreeningService
from app.disaster.manager import DisasterScenarioManager
from app.main import app
from app.schemas.disaster import DisasterScenarioCreateRequest, GeoBoundingBox
from app.schemas.traffic import TrafficNetworkInputRoad
from app.traffic.road_graph import build_road_graph


def _make_stack():
    settings = Settings(ollama_enabled=False)
    mgr = DisasterScenarioManager(settings)
    flood = FloodScreeningService(settings, mgr)
    fire = FireScreeningService(settings, mgr)
    eq = EarthquakeScreeningService(settings, mgr)
    evac = EvacuationFoundationService(settings, mgr, flood, fire, eq)
    return mgr, flood, fire, eq, evac


def _create_sc(mgr: DisasterScenarioManager, stype: str, name: str, city: str = "Pune"):
    return mgr.create_scenario(
        DisasterScenarioCreateRequest(
            scenario_type=stype,  # type: ignore[arg-type]
            name=name,
            location_name=city,
            bbox=GeoBoundingBox(south=18.50, west=73.84, north=18.54, east=73.88),
        )
    )


def _synthetic_two_component_graph():
    """SYNTHETIC graph with two disconnected components (simulating a river barrier)."""
    roads = [
        # Component 0 (west bank — larger, 2 connected roads sharing vertex [73.852, 18.520])
        TrafficNetworkInputRoad(
            id="w-main", name="West Main", category="primary",
            coordinates=[[73.850, 18.520], [73.852, 18.520], [73.854, 18.520]],
        ),
        TrafficNetworkInputRoad(
            id="w-cross", name="West Cross", category="secondary",
            coordinates=[[73.852, 18.518], [73.852, 18.520], [73.852, 18.522]],
        ),
        # Component 1 (east bank — disconnected across 1 km river gap)
        TrafficNetworkInputRoad(
            id="e-island", name="East Island Rd", category="residential",
            coordinates=[[73.864, 18.520], [73.866, 18.520]],
        ),
    ]
    return build_road_graph(roads, location_name="Pune")


def test_demand_modes_zero_vs_missing_conversion_and_profiles():
    mgr, _, _, _, evac = _make_stack()
    ev1 = _create_sc(mgr, "EVACUATION", "Evac Dem 1")
    ev2 = _create_sc(mgr, "EVACUATION", "Evac Dem 2")

    # 1–4, 7–8, 11: person-based, vehicle-based, missing (UNAVAILABLE), explicit zero, profiles, provenance
    resp = evac.set_demand(
        ev1.scenario_id,
        EvacuationDemandRequest(
            zones=[
                DemandZoneInput(
                    zone_id="z-persons", name="Zone P", center_lat=18.52, center_lon=73.85,
                    person_count=101, persons_per_vehicle=2.5,
                    departure_profile="STAGED_LINEAR", departure_window_s=600.0,
                    source="ESTIMATED", source_note="SYNTHETIC fixture",
                    associated_building_ids=["b1", "b2"],
                ),
                DemandZoneInput(
                    zone_id="z-vehicles", name="Zone V", center_lat=18.521, center_lon=73.851,
                    vehicle_count=15, departure_profile="EXPONENTIAL_WAVE", departure_window_s=600.0,
                    source="SOURCED",
                ),
                DemandZoneInput(
                    zone_id="z-missing", name="Zone Missing", center_lat=18.522, center_lon=73.852,
                    source="UNAVAILABLE",
                ),
                DemandZoneInput(
                    zone_id="z-zero", name="Zone Zero", center_lat=18.523, center_lon=73.853,
                    person_count=0, source="USER_DEFINED",
                ),
            ]
        ),
    )
    by_z = {z.zone_id: z for z in resp.zones}
    assert by_z["z-persons"].converted_vehicles == persons_to_vehicles_ceil(101, 2.5) == 41
    assert by_z["z-persons"].source == "ESTIMATED"
    assert by_z["z-vehicles"].converted_vehicles == 15
    assert by_z["z-vehicles"].source == "SOURCED"
    assert by_z["z-missing"].demand_mode == "unavailable"
    assert by_z["z-missing"].person_count is None
    assert by_z["z-missing"].converted_vehicles is None
    assert by_z["z-missing"].is_explicit_zero is False
    assert by_z["z-zero"].demand_mode == "persons"
    assert by_z["z-zero"].person_count == 0
    assert by_z["z-zero"].is_explicit_zero is True
    assert resp.zones_with_unavailable_demand == 1
    assert resp.zones_with_explicit_zero == 1
    assert resp.total_persons_known == 101
    assert resp.total_vehicles_known == 56

    # Deterministic departure profiles sum to 1.0
    s_lin = compute_release_schedule("STAGED_LINEAR", 600.0, bins=4)
    s_exp = compute_release_schedule("EXPONENTIAL_WAVE", 600.0, bins=4)
    s_imm = compute_release_schedule("IMMEDIATE", 600.0, bins=4)
    assert sum(x["fraction"] for x in s_lin) == pytest.approx(1.0, abs=1e-3)
    assert sum(x["fraction"] for x in s_exp) == pytest.approx(1.0, abs=1e-3)
    assert s_exp[0]["fraction"] > s_exp[-1]["fraction"]
    assert s_imm == [{"t_start_s": 0.0, "t_end_s": 0.0, "fraction": 1.0}]

    # 12. Parent scenario isolation
    assert evac.get_demand(ev2.scenario_id).zone_count == 0


def test_demand_validation_and_limits():
    # 5, 9: negative, double-count, UNAVAILABLE with counts, invalid occupancy
    with pytest.raises(ValueError):
        DemandZoneInput(zone_id="z1", name="Neg", center_lat=18.52, center_lon=73.85, person_count=-5)
    with pytest.raises(ValueError):
        DemandZoneInput(zone_id="z1", name="Both", center_lat=18.52, center_lon=73.85, person_count=10, vehicle_count=5)
    with pytest.raises(ValueError):
        DemandZoneInput(zone_id="z1", name="UnavailNum", center_lat=18.52, center_lon=73.85, person_count=10, source="UNAVAILABLE")
    with pytest.raises(ValueError):
        DemandZoneInput(zone_id="z1", name="ZeroOcc", center_lat=18.52, center_lon=73.85, person_count=10, persons_per_vehicle=0.0)
    with pytest.raises(ValueError):
        DemandZoneInput(zone_id="z1", name="NanOcc", center_lat=18.52, center_lon=73.85, person_count=10, persons_per_vehicle=math.nan)

    # 10. Zone & cohort limits enforced
    with pytest.raises(ValueError):
        EvacuationDemandRequest(
            zones=[
                DemandZoneInput(zone_id=f"z{i}", name=f"Z{i}", center_lat=18.52, center_lon=73.85)
                for i in range(MAX_DEMAND_ZONES + 1)
            ]
        )
    mgr, _, _, _, evac = _make_stack()
    ev = _create_sc(mgr, "EVACUATION", "Evac Cohort Lim")
    with pytest.raises(ValueError, match="cohort"):
        evac.set_demand(
            ev.scenario_id,
            EvacuationDemandRequest(
                zones=[
                    DemandZoneInput(
                        zone_id="za", name="ZA", center_lat=18.52, center_lon=73.85,
                        cohorts=[DemandCohortInput(cohort_id=f"ca{i}") for i in range(60)],
                    ),
                    DemandZoneInput(
                        zone_id="zb", name="ZB", center_lat=18.52, center_lon=73.85,
                        cohorts=[DemandCohortInput(cohort_id=f"cb{i}") for i in range(MAX_DEMAND_COHORTS - 59)],
                    ),
                ]
            ),
        )


def test_shelters_capacity_candidates_hazard_screening_and_cleanup():
    mgr, flood, _, _, evac = _make_stack()
    ev = _create_sc(mgr, "EVACUATION", "Evac Shelters")
    fl = _create_sc(mgr, "FLOOD", "Flood Shelters")
    graph = _synthetic_two_component_graph()

    # 22. Empty facility dataset handled honestly
    empty_fac = evac.get_facility_candidates(ev.scenario_id)
    assert empty_fac.total_candidates == 0
    assert empty_fac.message == EMPTY_FACILITIES_MESSAGE

    # 33. No incident configured -> shelter hazard_status is UNAVAILABLE (never safe!)
    no_inc = evac.set_shelters(
        ev.scenario_id,
        EvacuationSheltersRequest(
            shelters=[
                ShelterInput(
                    shelter_id="sh-open", name="Open Hall", lat=18.520, lon=73.852,
                    approval_status="USER_DESIGNATED", capacity_persons=200, operational_status="OPEN",
                ),
                ShelterInput(
                    shelter_id="sh-nocap", name="No Cap Hall", lat=18.520, lon=73.850,
                    approval_status="USER_DESIGNATED", capacity_persons=None, operational_status="OPEN",
                ),
                ShelterInput(
                    shelter_id="sh-zero", name="Zero Cap", lat=18.520, lon=73.854,
                    approval_status="USER_DESIGNATED", capacity_persons=0, operational_status="OPEN",
                ),
                ShelterInput(
                    shelter_id="sh-closed", name="Closed Hall", lat=18.520, lon=73.852,
                    approval_status="USER_DESIGNATED", capacity_persons=500, operational_status="CLOSED",
                ),
                ShelterInput(
                    shelter_id="sh-cand", name="School Candidate", lat=18.520, lon=73.852,
                    approval_status="UNAPPROVED_CANDIDATE", capacity_persons=300, operational_status="OPEN",
                ),
            ],
            facility_candidates=[
                FacilityCandidateInput(
                    candidate_id="fac-hosp-1", name="City Hospital", category="hospital",
                    lat=18.521, lon=73.852, source="OSM/Overpass", provenance="DERIVED",
                )
            ],
        ),
        graph,
    )
    by_s = {s.shelter_id: s for s in no_inc.shelters}
    # Step 6.5.2.3: unassessed shelter (no configured incident) MUST NOT be eligible!
    assert by_s["sh-open"].hazard_status == "UNAVAILABLE"
    assert by_s["sh-open"].hazard_verification_status == "NOT_ASSESSED"
    assert by_s["sh-open"].eligible_for_capacity_assignment is False
    assert by_s["sh-nocap"].capacity_status == "UNAVAILABLE"
    assert by_s["sh-nocap"].eligible_for_capacity_assignment is False  # NEVER unlimited!
    assert by_s["sh-zero"].capacity_status == "EXPLICIT_ZERO"
    assert by_s["sh-zero"].eligible_for_capacity_assignment is False
    assert by_s["sh-closed"].eligible_for_capacity_assignment is False
    assert by_s["sh-cand"].eligible_for_capacity_assignment is False
    assert no_inc.approved_open_with_capacity_count == 0
    assert no_inc.eligible_open_capacity_persons == 0
    assert no_inc.unavailable_capacity_count == 1
    assert no_inc.explicit_zero_capacity_count == 1
    assert no_inc.total_known_capacity_persons == 1000

    # 23–25. Facility candidate stays UNAPPROVED_CANDIDATE with provenance intact
    cands = evac.get_facility_candidates(ev.scenario_id)
    assert cands.total_candidates == 1
    assert cands.candidates[0].approval_status == "UNAPPROVED_CANDIDATE"
    assert cands.candidates[0].capacity_status == "UNAVAILABLE"
    assert cands.candidates[0].source == "OSM/Overpass"
    assert cands.candidates[0].provenance == "DERIVED"

    # 19–20. Duplicate shelter ID & negative capacity rejected
    with pytest.raises(ValueError, match="Duplicate"):
        evac.set_shelters(
            ev.scenario_id,
            EvacuationSheltersRequest(
                shelters=[
                    ShelterInput(shelter_id="dup", name="A", lat=18.52, lon=73.85),
                    ShelterInput(shelter_id="dup", name="B", lat=18.52, lon=73.85),
                ]
            ),
            graph,
        )
    with pytest.raises(ValueError):
        ShelterInput(shelter_id="neg", name="Neg", lat=18.52, lon=73.85, capacity_persons=-1)

    # 34–35. Hazard screening preserves operational_status independently
    elevs: list[float | None] = [550.0] * 16
    grid = TerrainGrid(
        rows=4, cols=4, south=18.515, west=73.848, north=18.525, east=73.862,
        cell_size_m=280.0, elevations=elevs, conditioned=list(elevs),
        pits_filled=0, flow_dir=[-1] * 16, slope_deg=[0.0] * 16, flow_acc=[1] * 16,
    )
    fl_sess = flood._get_or_create_session(fl.scenario_id)  # type: ignore[attr-defined]
    fl_sess.grid = grid
    fl_sess.depths = [0.25] * 16  # >= 0.10 m caution -> HAZARD_EXPOSED
    evac.configure(ev.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl.scenario_id)
    ))
    haz_sh = evac.set_shelters(
        ev.scenario_id,
        EvacuationSheltersRequest(
            shelters=[
                ShelterInput(
                    shelter_id="sh-wet", name="Wet Hall", lat=18.520, lon=73.852,
                    approval_status="USER_DESIGNATED", capacity_persons=100, operational_status="OPEN",
                )
            ]
        ),
        graph,
    )
    assert haz_sh.shelters[0].hazard_status == "HAZARD_EXPOSED"
    assert haz_sh.shelters[0].operational_status == "OPEN"  # preserved independently!

    # 21. Cleanup removes demand & shelter state
    evac.cleanup_scenario(ev.scenario_id)
    assert evac.get_shelters(ev.scenario_id).shelter_count == 0
    assert evac.get_demand(ev.scenario_id).zone_count == 0


def test_coordinate_snapping_components_limits_and_ties():
    graph = _synthetic_two_component_graph()

    # 26. Exact node snap
    s_exact = snap_coord_to_graph(graph, 18.520, 73.850, max_snap_distance_m=50.0)
    assert s_exact.status == "SNAPPED"
    assert s_exact.snapped_node_distance_m == pytest.approx(0.0, abs=0.5)
    assert s_exact.in_largest_component is True

    # 27. Nearest edge snap (midway along w-main segment)
    s_edge = snap_coord_to_graph(graph, 18.5201, 73.851, max_snap_distance_m=50.0)
    assert s_edge.status == "SNAPPED"
    assert s_edge.snapped_edge_id is not None and "w-main" in s_edge.snapped_edge_id
    assert s_edge.snapped_edge_distance_m is not None and s_edge.snapped_edge_distance_m < 20.0

    # 28–29. Distant point returns UNROUTABLE (never forced across river/distance!)
    s_far = snap_coord_to_graph(graph, 18.520, 73.859, max_snap_distance_m=150.0)
    assert s_far.status == "UNROUTABLE"
    assert s_far.snapped_node_id is None and s_far.snapped_edge_id is None

    # 30. Determinism check
    s_tie1 = snap_coord_to_graph(graph, 18.520, 73.852, max_snap_distance_m=200.0)
    s_tie2 = snap_coord_to_graph(graph, 18.520, 73.852, max_snap_distance_m=200.0)
    assert s_tie1 == s_tie2

    # 31. Disconnected component reported explicitly
    s_isl = snap_coord_to_graph(graph, 18.520, 73.865, max_snap_distance_m=200.0)
    assert s_isl.status == "SNAPPED"
    assert s_isl.connected_components == 2
    assert s_isl.in_largest_component is False

    # 32. Invalid coordinates rejected
    with pytest.raises(ValueError):
        SnapRequest(lat=99.0, lon=73.85)
    with pytest.raises(ValueError):
        SnapRequest(lat=18.52, lon=73.85, max_snap_distance_m=-10.0)


def test_step652_api_endpoints_and_framework_only():
    client = TestClient(app)
    sid = client.post(
        "/api/v1/disaster/scenarios",
        json={
            "scenario_type": "EVACUATION",
            "name": "API Evac 652",
            "location_name": "Pune",
            "bbox": {"south": 18.50, "west": 73.84, "north": 18.54, "east": 73.88},
        },
    ).json()["scenario_id"]
    try:
        assert client.get(f"/api/v1/disaster/scenarios/{sid}/state").json()["framework_only"] is True
        # Empty GETs return cleanly
        assert client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/demand").status_code == 200
        assert client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/shelters").status_code == 200
        c_empty = client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/facilities/candidates").json()
        assert c_empty["message"] == EMPTY_FACILITIES_MESSAGE

        # Configure manual OTHER incident + set demand + set shelters + snap
        assert client.post(
            f"/api/v1/disaster/scenarios/{sid}/evacuation/configure",
            json={"incident": {"incident_type": "OTHER", "manual_circle": {"center_lat": 18.52, "center_lon": 73.85, "radius_m": 150}}},
        ).status_code == 200
        assert client.post(
            f"/api/v1/disaster/scenarios/{sid}/evacuation/demand",
            json={"zones": [{"zone_id": "z1", "name": "Z1", "center_lat": 18.52, "center_lon": 73.85, "person_count": 50}]},
        ).status_code == 200
        assert client.post(
            f"/api/v1/disaster/scenarios/{sid}/evacuation/demand",
            json={"zones": [{"zone_id": "z1", "name": "Bad", "center_lat": 18.52, "center_lon": 73.85, "person_count": -1}]},
        ).status_code == 422
        assert client.post(
            f"/api/v1/disaster/scenarios/{sid}/evacuation/shelters",
            json={"shelters": [{"shelter_id": "s1", "name": "Hall", "lat": 18.52, "lon": 73.85, "capacity_persons": 100, "operational_status": "OPEN"}]},
        ).status_code == 200
        assert client.post(
            f"/api/v1/disaster/scenarios/{sid}/evacuation/snap",
            json={"lat": 18.52, "lon": 73.85, "max_snap_distance_m": 200},
        ).status_code == 200
    finally:
        assert client.delete(f"/api/v1/disaster/scenarios/{sid}").status_code == 204
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/demand").status_code == 404


def test_step6522_defect1_and_defect2_eligibility_and_live_refresh():
    """Verify Defect 1 (hazard-exposed shelter ineligible) & Defect 2 (no stale state after delete/regraph)."""
    from app.disaster.evacuation.shelters import build_shelter_records

    mgr, flood, fire, eq, evac = _make_stack()
    ev = _create_sc(mgr, "EVACUATION", "Evac 6522 D12")
    fl = _create_sc(mgr, "FLOOD", "Flood 6522 D12")
    g1 = _synthetic_two_component_graph()

    elevs: list[float | None] = [550.0] * 16
    fl_sess = flood._get_or_create_session(fl.scenario_id)  # type: ignore[attr-defined]
    fl_sess.grid = TerrainGrid(
        rows=4, cols=4, south=18.515, west=73.848, north=18.525, east=73.862,
        cell_size_m=280.0, elevations=elevs, conditioned=list(elevs),
        pits_filled=0, flow_dir=[-1] * 16, slope_deg=[0.0] * 16, flow_acc=[1] * 16,
    )
    fl_sess.depths = [0.25] * 16  # >= 0.10 m caution -> HAZARD_EXPOSED

    evac.configure(ev.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl.scenario_id)
    ))
    sh_resp = evac.set_shelters(
        ev.scenario_id,
        EvacuationSheltersRequest(
            shelters=[
                ShelterInput(
                    shelter_id="sh-1", name="Hall", lat=18.520, lon=73.852,
                    approval_status="USER_DESIGNATED", capacity_persons=200, operational_status="OPEN",
                )
            ]
        ),
        g1,
    )
    rec = sh_resp.shelters[0]
    assert rec.hazard_status == "HAZARD_EXPOSED"
    assert rec.hazard_verification_status == "EXPOSED"
    assert rec.operational_status == "OPEN"  # user field preserved!
    assert rec.eligible_for_capacity_assignment is False  # Defect 1 fixed!
    assert sh_resp.eligible_open_capacity_persons == 0

    # Flood recedes -> GET /shelters refreshes to eligible SCREENED_NOT_EXPOSED!
    fl_sess.depths = [0.0] * 16
    refreshed_dry = evac.get_shelters(ev.scenario_id, graph=g1)
    assert refreshed_dry.derived_state_refreshed is True
    assert refreshed_dry.shelters[0].hazard_status == "NOT_EXPOSED_SCREENED"
    assert refreshed_dry.shelters[0].hazard_verification_status == "SCREENED_NOT_EXPOSED"
    assert refreshed_dry.shelters[0].eligible_for_capacity_assignment is True

    # Delete linked flood scenario -> GET /shelters refreshes to UNAVAILABLE (not stale!)
    flood.cleanup_scenario(fl.scenario_id)
    mgr.delete_scenario(fl.scenario_id)
    refreshed_del = evac.get_shelters(ev.scenario_id, graph=g1)
    assert refreshed_del.shelters[0].hazard_status == "UNAVAILABLE"
    assert refreshed_del.shelters[0].hazard_verification_status == "UNKNOWN_OR_UNAVAILABLE"

    # Road graph replaced with empty graph -> snap becomes UNROUTABLE, eligibility False
    empty_g = build_road_graph([], location_name="Pune")
    refreshed_nog = evac.get_shelters(ev.scenario_id, graph=empty_g)
    assert refreshed_nog.shelters[0].snap_status == "UNROUTABLE"
    assert refreshed_nog.shelters[0].eligible_for_capacity_assignment is False


def test_step6522_defect3_4_5_snap_limit_directed_and_antimeridian():
    """Verify Defect 3 (search limit), Defect 4 (one-way destination), Defect 5 (antimeridian)."""
    from app.disaster.evacuation.shelters import _point_to_polyline_dist_m

    # Defect 3: search limit hit -> NEVER report SNAPPED
    g_ow = build_road_graph([
        TrafficNetworkInputRoad(
            id="ow1", name="OneWay", category="primary", oneway="yes",
            coordinates=[[73.850, 18.520], [73.854, 18.520]],
        ),
    ], location_name="Pune")
    s_lim = snap_coord_to_graph(g_ow, 18.520, 73.850, max_snap_distance_m=50.0, max_expansions=1)
    assert s_lim.status == "UNROUTABLE"
    assert s_lim.search_complete is False
    assert s_lim.search_limit_reached is True
    assert s_lim.snapped_node_id is None and s_lim.snapped_edge_id is None

    # Defect 4: One-way A -> B: B is valid destination even with out_degree=0!
    s_a = snap_coord_to_graph(g_ow, 18.520, 73.850, max_snap_distance_m=50.0)
    s_b = snap_coord_to_graph(g_ow, 18.520, 73.854, max_snap_distance_m=50.0)
    assert s_a.routable_as_origin is True and s_a.routable_as_destination is False
    assert s_b.routable_as_origin is False and s_b.routable_as_destination is True
    assert s_b.in_largest_weak_component is True

    # Defect 4: One-way chain & one-way cycle
    g_chain = build_road_graph([
        TrafficNetworkInputRoad(id="c1", name="C1", category="primary", oneway="yes", coordinates=[[73.850, 18.520], [73.852, 18.520]]),
        TrafficNetworkInputRoad(id="c2", name="C2", category="primary", oneway="yes", coordinates=[[73.852, 18.520], [73.854, 18.520]]),
    ], location_name="Pune")
    s_mid = snap_coord_to_graph(g_chain, 18.520, 73.852, max_snap_distance_m=50.0)
    assert s_mid.in_degree == 1 and s_mid.out_degree == 1
    assert s_mid.routable_as_origin is True and s_mid.routable_as_destination is True

    # Defect 5: Antimeridian crossing segment 179.9 -> -179.9 at equator (midpoint = 180.0 / -180.0)
    dl_geom = [[179.9, 0.0], [-179.9, 0.0]]
    assert _point_to_polyline_dist_m(0.0, 180.0, dl_geom) < 1.0
    assert _point_to_polyline_dist_m(0.0, -180.0, dl_geom) < 1.0
    assert _point_to_polyline_dist_m(0.0, 179.95, dl_geom) < 1.0
    assert _point_to_polyline_dist_m(0.0, -179.95, dl_geom) < 1.0
    # Ordinary segment regression
    assert _point_to_polyline_dist_m(18.520, 73.852, [[73.850, 18.520], [73.854, 18.520]]) < 1.0


def test_step6522_defect6_7_8_mixed_demand_polygons_and_dup_candidates():
    """Verify Defect 6 (mixed cohorts), Defect 7 (degenerate polygons), Defect 8 (duplicate candidate IDs)."""
    mgr, _, _, _, evac = _make_stack()
    ev = _create_sc(mgr, "EVACUATION", "Evac 6522 D678")

    # Defect 6: mixed cohort zone marks partial unavailable explicitly!
    dm = evac.set_demand(ev.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(
            zone_id="z-mix", name="Mixed", center_lat=18.52, center_lon=73.85,
            cohorts=[
                DemandCohortInput(cohort_id="c1", person_count=100, source="USER_DEFINED"),
                DemandCohortInput(cohort_id="c2", source="UNAVAILABLE"),
            ],
        )
    ]))
    assert dm.total_persons_known == 100
    assert dm.unavailable_cohort_count == 1
    assert dm.partially_known_zone_count == 1
    assert dm.fully_unavailable_zone_count == 0
    assert dm.zones_with_unavailable_demand == 1
    assert dm.zones[0].has_unavailable_cohorts is True
    assert "not complete zone demand" in dm.zones[0].source_note.lower()

    # Defect 7: degenerate polygons rejected; valid open & closed rings accepted
    for bad_poly in [
        [[73.85, 18.52], [73.85, 18.52], [73.85, 18.52]],
        [[73.85, 18.52], [73.86, 18.52], [73.87, 18.52]],
    ]:
        with pytest.raises(ValueError):
            DemandZoneInput(zone_id="z-bad", name="Bad", center_lat=18.52, center_lon=73.85, polygon=bad_poly)
    assert DemandZoneInput(
        zone_id="z-open", name="Open", center_lat=18.52, center_lon=73.85,
        polygon=[[73.85, 18.52], [73.86, 18.52], [73.86, 18.53], [73.85, 18.53]],
    ).polygon is not None
    assert DemandZoneInput(
        zone_id="z-closed", name="Closed", center_lat=18.52, center_lon=73.85,
        polygon=[[73.85, 18.52], [73.86, 18.52], [73.86, 18.53], [73.85, 18.52]],
    ).polygon is not None

    # Defect 8: duplicate candidate_id rejected explicitly (never silently skipped!)
    g = _synthetic_two_component_graph()
    with pytest.raises(ValueError, match="Duplicate facility candidate_id"):
        evac.set_shelters(
            ev.scenario_id,
            EvacuationSheltersRequest(
                facility_candidates=[
                    FacilityCandidateInput(candidate_id="fc-dup", name="A", category="hospital", lat=18.52, lon=73.85),
                    FacilityCandidateInput(candidate_id="fc-dup", name="B", category="school" if False else "education", lat=18.521, lon=73.851),
                ]
            ),
            g,
        )


def test_step6522_multi_hazard_roads_and_shelters():
    """Verify additive multi-hazard linking (Flood + Fire + Manual) preserves independent findings."""
    from app.disaster.fire.fuel import FireGrid, STATE_BURNING

    mgr, flood, fire, eq, evac = _make_stack()
    ev = _create_sc(mgr, "EVACUATION", "Evac Multi")
    fl = _create_sc(mgr, "FLOOD", "Flood Multi")
    fi = _create_sc(mgr, "FIRE", "Fire Multi")

    elevs: list[float | None] = [550.0] * 16
    fl_s = flood._get_or_create_session(fl.scenario_id)  # type: ignore[attr-defined]
    fl_s.grid = TerrainGrid(
        rows=4, cols=4, south=18.515, west=73.848, north=18.525, east=73.862,
        cell_size_m=280.0, elevations=elevs, conditioned=list(elevs),
        pits_filled=0, flow_dir=[-1] * 16, slope_deg=[0.0] * 16, flow_acc=[1] * 16,
    )
    fl_s.depths = [0.22] * 16  # EXPOSED_CAUTION (0.10..0.30)

    fi_s = fire._get_or_create_session(fi.scenario_id)  # type: ignore[attr-defined]
    fi_s.grid = FireGrid(
        rows=4, cols=4, south=18.515, west=73.848, north=18.525, east=73.862,
        cell_height_m=278.0, cell_width_m=369.0, cell_area_m2=102582.0,
        fuel_class=["urban_building"] * 16, fuel_load=[0.5] * 16,
        fuel_provenance=["ESTIMATED"] * 16, eligible=[True] * 16,
    )
    fi_s.states = [STATE_BURNING] * 16
    fi_s.heat_indices = [80.0] * 16

    evac.configure(ev.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl.scenario_id),
        additional_incidents=[
            IncidentConfig(incident_type="FIRE", linked_scenario_id=fi.scenario_id),
            IncidentConfig(
                incident_type="OTHER",
                manual_circle=ManualIncidentCircle(center_lat=18.520, center_lon=73.852, radius_m=50.0),
            ),
        ],
    ))

    g = _synthetic_two_component_graph()
    # Road assessment retains ALL 3 independent findings!
    ra = evac.assess_roads(ev.scenario_id, g)
    w_main = next(r for r in ra.roads if "w-main" in r.edge_id)
    e_isl = next(r for r in ra.roads if "e-island" in r.edge_id)
    assert {f.hazard_type for f in w_main.findings} == {"FLOOD", "FIRE", "OTHER"}
    assert w_main.overall_status == "HAZARD_IMPACTED"
    assert e_isl.overall_status == "HAZARD_DATA_UNAVAILABLE"  # outside synthetic grid!

    # Shelter retains ALL 3 independent findings and is ineligible because exposed!
    sh = evac.set_shelters(
        ev.scenario_id,
        EvacuationSheltersRequest(
            shelters=[
                ShelterInput(
                    shelter_id="sh-multi", name="Multi Hall", lat=18.520, lon=73.852,
                    approval_status="USER_DESIGNATED", capacity_persons=150, operational_status="OPEN",
                )
            ]
        ),
        g,
    )
    s0 = sh.shelters[0]
    assert {f.hazard_type for f in s0.hazard_findings} == {"FLOOD", "FIRE", "OTHER"}
    assert s0.eligible_for_capacity_assignment is False

    # Delete ONLY Fire scenario: Flood & Manual remain intact; Fire becomes UNAVAILABLE!
    fire.cleanup_scenario(fi.scenario_id)
    mgr.delete_scenario(fi.scenario_id)
    sh2 = evac.get_shelters(ev.scenario_id, graph=g).shelters[0]
    by_t = {f.hazard_type: f.hazard_status for f in sh2.hazard_findings}
    assert by_t["FIRE"] == "UNAVAILABLE"
    assert by_t["FLOOD"] == "HAZARD_EXPOSED"
    assert by_t["OTHER"] == "HAZARD_EXPOSED"


def test_step6523_strict_eligibility_all_statuses_and_live_refresh_cycle():
    """Step 6.5.2.3: verify ONLY all-verified NOT_EXPOSED_SCREENED shelters are eligible for allocation."""
    from app.disaster.fire.fuel import FireGrid, STATE_NODATA, STATE_UNBURNED
    from app.disaster.earthquake.schemas import EarthquakeScenarioConfig

    mgr, flood, fire, eq, evac = _make_stack()
    ev = _create_sc(mgr, "EVACUATION", "Evac 6523")
    fl = _create_sc(mgr, "FLOOD", "Flood 6523")
    fi1 = _create_sc(mgr, "FIRE", "Fire 6523 A")
    fi2 = _create_sc(mgr, "FIRE", "Fire 6523 B")
    eq_sc = _create_sc(mgr, "EARTHQUAKE", "EQ 6523")
    g = _synthetic_two_component_graph()

    elevs: list[float | None] = [550.0] * 16
    fl_s = flood._get_or_create_session(fl.scenario_id)  # type: ignore[attr-defined]
    fl_s.grid = TerrainGrid(
        rows=4, cols=4, south=18.515, west=73.848, north=18.525, east=73.862,
        cell_size_m=280.0, elevations=elevs, conditioned=list(elevs),
        pits_filled=0, flow_dir=[-1] * 16, slope_deg=[0.0] * 16, flow_acc=[1] * 16,
    )
    fl_s.depths = [0.0] * 16  # dry -> NOT_EXPOSED_SCREENED

    def _make_dry_fire(sid: str, nodata: bool = False):
        fs = fire._get_or_create_session(sid)  # type: ignore[attr-defined]
        fs.grid = FireGrid(
            rows=4, cols=4, south=18.515, west=73.848, north=18.525, east=73.862,
            cell_height_m=278.0, cell_width_m=369.0, cell_area_m2=102582.0,
            fuel_class=["urban_building"] * 16, fuel_load=[0.5] * 16,
            fuel_provenance=["ESTIMATED"] * 16, eligible=[True] * 16,
        )
        fs.states = [STATE_NODATA if nodata else STATE_UNBURNED] * 16
        fs.heat_indices = [5.0] * 16

    _make_dry_fire(fi1.scenario_id, nodata=False)
    _make_dry_fire(fi2.scenario_id, nodata=False)

    sh_req = EvacuationSheltersRequest(
        shelters=[
            ShelterInput(
                shelter_id="sh-v", name="Verified Candidate", lat=18.520, lon=73.852,
                approval_status="USER_DESIGNATED", capacity_persons=250, operational_status="OPEN",
            )
        ]
    )

    # 1. No incidents configured -> NOT_ASSESSED -> ineligible
    evac.set_shelters(ev.scenario_id, sh_req, g)
    s0 = evac.get_shelters(ev.scenario_id, graph=g).shelters[0]
    assert s0.hazard_verification_status == "NOT_ASSESSED"
    assert s0.eligible_for_capacity_assignment is False

    # 2. Flood (NOT_EXPOSED_SCREENED) + Fire (NOT_EXPOSED_SCREENED) -> ELIGIBLE!
    evac.configure(ev.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl.scenario_id),
        additional_incidents=[IncidentConfig(incident_type="FIRE", linked_scenario_id=fi1.scenario_id)],
    ))
    s1 = evac.get_shelters(ev.scenario_id, graph=g).shelters[0]
    assert {f.hazard_status for f in s1.hazard_findings} == {"NOT_EXPOSED_SCREENED"}
    assert s1.hazard_verification_status == "SCREENED_NOT_EXPOSED"
    assert s1.eligible_for_capacity_assignment is True

    # 3. Delete Fire -> Fire becomes UNAVAILABLE, Flood stays NOT_EXPOSED_SCREENED -> INELIGIBLE!
    fire.cleanup_scenario(fi1.scenario_id)
    mgr.delete_scenario(fi1.scenario_id)
    s2 = evac.get_shelters(ev.scenario_id, graph=g).shelters[0]
    by_t = {f.hazard_type: f.hazard_status for f in s2.hazard_findings}
    assert by_t["FIRE"] == "UNAVAILABLE"
    assert by_t["FLOOD"] == "NOT_EXPOSED_SCREENED"
    assert s2.hazard_verification_status == "UNKNOWN_OR_UNAVAILABLE"
    assert s2.eligible_for_capacity_assignment is False

    # 4. Restore valid Fire incident -> both NOT_EXPOSED_SCREENED -> ELIGIBLE again!
    evac.configure(ev.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl.scenario_id),
        additional_incidents=[IncidentConfig(incident_type="FIRE", linked_scenario_id=fi2.scenario_id)],
    ))
    s3 = evac.get_shelters(ev.scenario_id, graph=g).shelters[0]
    assert s3.eligible_for_capacity_assignment is True

    # 5. Fire NoData -> UNAVAILABLE -> INELIGIBLE!
    _make_dry_fire(fi2.scenario_id, nodata=True)
    s4 = evac.get_shelters(ev.scenario_id, graph=g).shelters[0]
    assert s4.hazard_verification_status == "UNKNOWN_OR_UNAVAILABLE"
    assert s4.eligible_for_capacity_assignment is False

    # 6. Partial/NoData Flood cell -> UNAVAILABLE -> INELIGIBLE!
    _make_dry_fire(fi2.scenario_id, nodata=False)
    elevs_nodata: list[float | None] = [None] * 16
    fl_s.grid = TerrainGrid(
        rows=4, cols=4, south=18.515, west=73.848, north=18.525, east=73.862,
        cell_size_m=280.0, elevations=elevs_nodata, conditioned=list(elevs_nodata),
        pits_filled=0, flow_dir=[-1] * 16, slope_deg=[0.0] * 16, flow_acc=[1] * 16,
    )
    s5 = evac.get_shelters(ev.scenario_id, graph=g).shelters[0]
    assert s5.eligible_for_capacity_assignment is False

    # 7. Earthquake with low shaking -> UNKNOWN (distinct from exposure!) -> INELIGIBLE!
    import asyncio
    eq.configure(eq_sc.scenario_id, EarthquakeScenarioConfig(magnitude_mw=4.0, focal_depth_km=20.0, analysis_radius_km=5.0))
    asyncio.run(eq.prepare(eq_sc.scenario_id))
    evac.configure(ev.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="EARTHQUAKE", linked_scenario_id=eq_sc.scenario_id),
    ))
    s6 = evac.get_shelters(ev.scenario_id, graph=g).shelters[0]
    assert s6.hazard_status in ("UNKNOWN", "UNAVAILABLE")
    assert s6.hazard_status != "HAZARD_EXPOSED"
    assert s6.eligible_for_capacity_assignment is False

    # 8. Road graph removed -> UNROUTABLE -> INELIGIBLE!
    evac.configure(ev.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="OTHER", manual_circle=ManualIncidentCircle(center_lat=18.55, center_lon=73.90, radius_m=50.0)),
    ))
    assert evac.get_shelters(ev.scenario_id, graph=g).shelters[0].eligible_for_capacity_assignment is True
    assert evac.get_shelters(ev.scenario_id, graph=build_road_graph([], location_name="Pune")).shelters[0].eligible_for_capacity_assignment is False

    # 9. Manual exclusion covering shelter -> EXPOSED -> INELIGIBLE!
    evac.configure(ev.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="OTHER", manual_circle=ManualIncidentCircle(center_lat=18.520, center_lon=73.852, radius_m=50.0)),
    ))
    s8 = evac.get_shelters(ev.scenario_id, graph=g).shelters[0]
    assert s8.hazard_verification_status == "EXPOSED"
    assert s8.eligible_for_capacity_assignment is False

    # 10. Parent scenario deletion removes shelter record completely
    evac.cleanup_scenario(ev.scenario_id)
    assert evac.get_shelters(ev.scenario_id, graph=g).shelter_count == 0

