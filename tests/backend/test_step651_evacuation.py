"""Comprehensive Step 6.5.1 backend tests: Evacuation Contracts, Incident Linking & Road Hazard Screening.

NOTE: All road graphs, grids, polygons, and coordinates in this file are clearly
labeled SYNTHETIC test fixtures used solely to verify deterministic contracts,
validation, read-only isolation, and hazard screening behavior.
"""

from __future__ import annotations

import asyncio
import math

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.disaster.earthquake.schemas import EarthquakeScenarioConfig
from app.disaster.earthquake.service import EarthquakeScreeningService
from app.disaster.evacuation.incident import (
    EarthquakeGridSnapshot,
    FireGridSnapshot,
    FloodGridSnapshot,
    ResolvedIncidentSnapshot,
)
from app.disaster.evacuation.road_hazard import (
    EvacuationFoundationService,
    evaluate_edge_against_snapshot,
)
from app.disaster.evacuation.schemas import (
    EvacuationAssessRoadsRequest,
    EvacuationClosuresRequest,
    EvacuationConfigureRequest,
    IncidentConfig,
    ManualIncidentCircle,
    ManualIncidentPolygon,
    RoadHazardPolicy,
)
from app.disaster.fire.fuel import STATE_BURNING, STATE_NODATA, STATE_UNBURNED
from app.disaster.fire.service import FireScreeningService
from app.disaster.flood.hydrology import TerrainGrid
from app.disaster.flood.service import FloodScreeningService
from app.disaster.manager import DisasterScenarioManager, ScenarioNotFoundError
from app.main import app
from app.schemas.disaster import DisasterScenarioCreateRequest, GeoBoundingBox
from app.schemas.traffic import TrafficNetworkInputRoad
from app.traffic.road_graph import build_road_graph
from app.traffic.routing import find_route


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


def _synthetic_graph():
    """SYNTHETIC two-path road graph for testing closures, detours, and sampling."""
    roads = [
        TrafficNetworkInputRoad(
            id="rd-main",
            name="Main Ave",
            category="primary",
            coordinates=[[73.850, 18.520], [73.860, 18.520]],  # ~1.05 km east-west
        ),
        TrafficNetworkInputRoad(
            id="rd-north-1",
            name="North Detour W",
            category="secondary",
            coordinates=[[73.850, 18.520], [73.855, 18.525]],
        ),
        TrafficNetworkInputRoad(
            id="rd-north-2",
            name="North Detour E",
            category="secondary",
            coordinates=[[73.855, 18.525], [73.860, 18.520]],
        ),
    ]
    return build_road_graph(roads, location_name="Pune")


def _inject_synthetic_flood(flood: FloodScreeningService, sid: str, depth_matrix: list[float]):
    """Attach a SYNTHETIC 4x4 Flood grid directly into session for deterministic testing."""
    rows = cols = 4
    elevs: list[float | None] = [550.0] * (rows * cols)
    grid = TerrainGrid(
        rows=rows, cols=cols,
        south=18.515, west=73.848, north=18.525, east=73.862,
        cell_size_m=280.0,
        elevations=elevs, conditioned=list(elevs),
        pits_filled=0, flow_dir=[-1] * 16, slope_deg=[0.0] * 16, flow_acc=[1] * 16,
    )
    sess = flood._get_or_create_session(sid)  # type: ignore[attr-defined]
    sess.grid = grid
    sess.depths = list(depth_matrix)


def test_incident_validation_and_geometry_errors():
    # 1. Valid manual OTHER circle & polygon
    c = IncidentConfig(
        incident_type="OTHER",
        manual_circle=ManualIncidentCircle(center_lat=18.52, center_lon=73.85, radius_m=250.0),
    )
    assert c.provenance == "USER_DEFINED"
    p = IncidentConfig(
        incident_type="OTHER",
        manual_polygon=ManualIncidentPolygon(
            coordinates=[[73.85, 18.52], [73.86, 18.52], [73.86, 18.53], [73.85, 18.53]]
        ),
    )
    assert p.manual_polygon is not None

    # 2. Invalid geometries & non-finite / negative values
    with pytest.raises(ValueError):
        IncidentConfig(incident_type="OTHER")  # missing geometry
    with pytest.raises(ValueError):
        IncidentConfig(
            incident_type="OTHER",
            linked_scenario_id="dis-flood-1234",
            manual_circle=ManualIncidentCircle(center_lat=18.52, center_lon=73.85, radius_m=100.0),
        )
    with pytest.raises(ValueError):
        ManualIncidentCircle(center_lat=18.52, center_lon=73.85, radius_m=-10.0)
    with pytest.raises(ValueError):
        ManualIncidentCircle(center_lat=math.nan, center_lon=73.85, radius_m=100.0)
    with pytest.raises(ValueError):
        ManualIncidentPolygon(coordinates=[[73.85, 18.52], [73.85, 18.52], [73.85, 18.52]])  # degenerate
    with pytest.raises(ValueError):
        ManualIncidentPolygon(coordinates=[[73.85, 18.52], [73.86, 18.52], [73.87, 18.52]])  # collinear
    with pytest.raises(ValueError):
        RoadHazardPolicy(flood_caution_depth_m=0.5, flood_impassable_depth_m=0.2)
    with pytest.raises(ValueError):
        RoadHazardPolicy(fire_heat_caution_index=80.0, fire_heat_severe_index=40.0)
    with pytest.raises(ValueError):
        RoadHazardPolicy(flood_caution_depth_m=-0.1)


def test_incident_linking_errors_and_readonly_isolation():
    mgr, flood, fire, eq, evac = _make_stack()
    ev_sc = _create_sc(mgr, "EVACUATION", "Evac Pune", "Pune")
    fl_pune = _create_sc(mgr, "FLOOD", "Flood Pune", "Pune")
    fi_pune = _create_sc(mgr, "FIRE", "Fire Pune", "Pune")
    fl_mumbai = _create_sc(mgr, "FLOOD", "Flood Mumbai", "Mumbai")

    # 3. Missing linked scenario ID -> ScenarioNotFoundError
    with pytest.raises(ScenarioNotFoundError):
        evac.configure(ev_sc.scenario_id, EvacuationConfigureRequest(
            incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id="dis-flood-missing")
        ))

    # 4. Mismatched incident type vs scenario type
    with pytest.raises(ValueError, match="does not match"):
        evac.configure(ev_sc.scenario_id, EvacuationConfigureRequest(
            incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fi_pune.scenario_id)
        ))

    # 5. Cross-city rejection
    with pytest.raises(ValueError, match="Cross-city"):
        evac.configure(ev_sc.scenario_id, EvacuationConfigureRequest(
            incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl_mumbai.scenario_id)
        ))

    # 6. Linked scenario with no usable output -> explicitly unavailable
    diag = evac.configure(ev_sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl_pune.scenario_id)
    ))
    assert diag.linked_hazard is not None and diag.linked_hazard.usable is False
    assert diag.linked_hazard.unavailable_reason is not None

    # 7. Read-only behavior: assessing linked EQ scenario must NOT advance or mutate it
    eq_pune = _create_sc(mgr, "EARTHQUAKE", "EQ Pune", "Pune")
    eq.configure(eq_pune.scenario_id, EarthquakeScenarioConfig(magnitude_mw=6.4, focal_depth_km=6.0, analysis_radius_km=5.0))
    asyncio.run(eq.prepare(eq_pune.scenario_id))
    before = eq.get_state(eq_pune.scenario_id)
    graph = _synthetic_graph()
    evac.configure(ev_sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="EARTHQUAKE", linked_scenario_id=eq_pune.scenario_id)
    ))
    evac.assess_roads(ev_sc.scenario_id, graph)
    after = eq.get_state(eq_pune.scenario_id)
    assert before.sim_time_s == after.sim_time_s
    assert before.step_count == after.step_count
    assert before.model_status == after.model_status


def test_polyline_sampling_away_from_midpoint_and_partial_coverage():
    policy = RoadHazardPolicy(max_sample_spacing_m=50.0, flood_enable_impassable_closure=True)
    # SYNTHETIC 4x4 flood grid covering lat [18.515, 18.525], lon [73.848, 73.862]
    # Put 0.45 m deep water ONLY in cell (row=2, col=0) near WEST endpoint, NOT midpoint!
    depths = [0.0] * 16
    depths[2 * 4 + 0] = 0.45
    elevs: list[float | None] = [550.0] * 16
    fl_snap = FloodGridSnapshot(
        scenario_id="dis-flood-synth",
        rows=4, cols=4,
        south=18.515, west=73.848, north=18.525, east=73.862,
        cell_height_m=278.0, cell_width_m=369.0,
        elevations=tuple(elevs), depths=tuple(depths),
        model_version="flood-d8-screening-0.2.0", sim_time_s=0.0, updated_at="2026-12-23T00:00:00Z",
    )
    res = evaluate_edge_against_snapshot(
        "e-main", "Main Ave", "primary", 1050.0,
        [[73.850, 18.519], [73.860, 18.519]],  # midpoint is dry col 2!
        ResolvedIncidentSnapshot("FLOOD", None, flood=fl_snap),
        policy, interval_m=50.0,
    )
    assert res.overall_status == "HAZARD_IMPACTED"
    assert res.sampled_point_count >= 20
    assert res.findings[0].metric_value == pytest.approx(0.45, abs=1e-3)

    # Partial coverage with dry valid cells & NoData cells -> NEVER PASSABLE_SCREENED!
    elevs_partial: list[float | None] = [550.0] * 16
    elevs_partial[2 * 4 + 3] = None  # NoData at east endpoint
    fl_part = FloodGridSnapshot(
        scenario_id="dis-flood-part",
        rows=4, cols=4,
        south=18.515, west=73.848, north=18.525, east=73.862,
        cell_height_m=278.0, cell_width_m=369.0,
        elevations=tuple(elevs_partial), depths=tuple([0.0] * 16),
        model_version="flood-d8-screening-0.2.0", sim_time_s=0.0, updated_at="2026-12-23T00:00:00Z",
    )
    rp = evaluate_edge_against_snapshot(
        "e-part", "Partial Rd", "primary", 1050.0,
        [[73.850, 18.519], [73.860, 18.519]],
        ResolvedIncidentSnapshot("FLOOD", None, flood=fl_part),
        policy, interval_m=50.0,
    )
    assert rp.coverage_state == "PARTIAL"
    assert rp.overall_status == "HAZARD_DATA_UNAVAILABLE"


def test_fire_earthquake_manual_and_building_non_closure_invariant():
    policy = RoadHazardPolicy(max_sample_spacing_m=50.0)

    # Fire: burning cell -> HAZARD_IMPACTED; NoData -> UNAVAILABLE
    states = [STATE_UNBURNED] * 16
    states[2 * 4 + 1] = STATE_BURNING
    states[0] = STATE_NODATA
    heats = [10.0] * 16
    heats[2 * 4 + 1] = 85.0
    fi_snap = FireGridSnapshot(
        scenario_id="dis-fire-synth", rows=4, cols=4,
        south=18.515, west=73.848, north=18.525, east=73.862,
        cell_height_m=278.0, cell_width_m=369.0,
        states=tuple(states), heat_indices=tuple(heats),
        model_version="fire-heat-screening-0.3.0", sim_time_s=0.0, updated_at="2026-12-23T00:00:00Z",
    )
    rf = evaluate_edge_against_snapshot(
        "e-fire", "Fire Rd", "primary", 500.0,
        [[73.850, 18.519], [73.855, 18.519]],
        ResolvedIncidentSnapshot("FIRE", None, fire=fi_snap),
        policy, interval_m=50.0,
    )
    assert rf.overall_status == "HAZARD_IMPACTED"
    assert rf.findings[0].metric_unit == "0-100_relative_index"
    assert rf.findings[0].provenance == "SIMULATED"

    # Earthquake: high shaking (85/100) -> EXPOSED_CAUTION ONLY (never HAZARD_IMPACTED / closure!)
    eq_snap = EarthquakeGridSnapshot(
        scenario_id="dis-eq-synth", rows=4, cols=4,
        south=18.515, west=73.848, north=18.525, east=73.862,
        cell_height_m=278.0, cell_width_m=369.0,
        cell_index={(r, c): 85.0 for r in range(4) for c in range(4)},
        model_version="eq-shaking-screening-0.4.0", sim_time_s=0.0, updated_at="2026-12-23T00:00:00Z",
    )
    re = evaluate_edge_against_snapshot(
        "e-eq", "Quake Bridge", "primary", 500.0,
        [[73.850, 18.519], [73.855, 18.519]],
        ResolvedIncidentSnapshot("EARTHQUAKE", None, earthquake=eq_snap),
        policy, interval_m=50.0,
    )
    assert re.overall_status == "EXPOSED_CAUTION"
    assert re.manual_closure is False
    assert re.delay_multiplier == pytest.approx(policy.earthquake_caution_delay_multiplier)

    # Nearby exposed buildings NEVER automatically close roads
    mgr, flood, fire, eq, evac = _make_stack()
    ev_sc = _create_sc(mgr, "EVACUATION", "Evac Bldg Inv", "Pune")
    fl_sc = _create_sc(mgr, "FLOOD", "Flood Dry", "Pune")
    _inject_synthetic_flood(flood, fl_sc.scenario_id, [0.0] * 16)
    evac.configure(ev_sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl_sc.scenario_id)
    ))
    graph = _synthetic_graph()
    resp = evac.assess_roads(
        ev_sc.scenario_id, graph,
        EvacuationAssessRoadsRequest(nearby_exposed_building_ids=["b1", "b2", "b3"]),
    )
    assert all(r.overall_status == "PASSABLE_SCREENED" for r in resp.roads)
    assert any("never automatically close" in w.lower() for w in resp.warnings)


def test_manual_closures_reopen_preserves_findings_and_routing_compat():
    mgr, flood, fire, eq, evac = _make_stack()
    ev_sc = _create_sc(mgr, "EVACUATION", "Evac Closures", "Pune")
    fl_sc = _create_sc(mgr, "FLOOD", "Flood Wet", "Pune")
    _inject_synthetic_flood(flood, fl_sc.scenario_id, [0.20] * 16)  # EXPOSED_CAUTION (0.10 <= 0.20 < 0.30)
    evac.configure(ev_sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl_sc.scenario_id)
    ))
    graph = _synthetic_graph()
    main_eid = [eid for eid in graph.edges if "rd-main" in eid and "fwd" in eid][0]

    # Unknown edge rejected
    with pytest.raises(ValueError, match="Unknown road edge"):
        evac.update_closures(ev_sc.scenario_id, EvacuationClosuresRequest(action="close", edge_ids=["does-not-exist"]), graph)

    # Close overrides EXPOSED_CAUTION while keeping flood finding intact!
    closed_resp = evac.update_closures(
        ev_sc.scenario_id,
        EvacuationClosuresRequest(action="close", edge_ids=[main_eid], reason="Debris check"),
        graph,
    )
    main_item = [r for r in closed_resp.roads if r.edge_id == main_eid][0]
    assert main_item.overall_status == "MANUALLY_CLOSED"
    assert main_item.manual_closure is True
    assert main_item.delay_multiplier is None
    assert main_item.findings[0].status == "EXPOSED_CAUTION"

    # Routing compatibility check (traffic/routing.py unchanged!)
    u = graph.edges[main_eid].from_node
    v = graph.edges[main_eid].to_node
    base_route = find_route(graph, u, v, mode="travel_time")
    assert base_route.reachable is True and main_eid in base_route.edge_ids

    closed_set = {r.edge_id for r in closed_resp.roads if r.overall_status == "MANUALLY_CLOSED"}
    detour = find_route(graph, u, v, mode="travel_time", restricted_edges=closed_set)
    assert detour.reachable is True and main_eid not in detour.edge_ids

    # Delay multiplier cannot make a route cheaper than free-flow
    delayed = find_route(graph, u, v, mode="travel_time", edge_delay_multiplier=lambda eid: 0.2 if eid == main_eid else 1.0)
    assert delayed.estimated_travel_time_s >= base_route.estimated_travel_time_s

    # Reopen removes ONLY manual closure; flood finding remains EXPOSED_CAUTION
    reopen_resp = evac.update_closures(
        ev_sc.scenario_id, EvacuationClosuresRequest(action="reopen", edge_ids=[main_eid]), graph
    )
    reopened_item = [r for r in reopen_resp.roads if r.edge_id == main_eid][0]
    assert reopened_item.manual_closure is False
    assert reopened_item.overall_status == "EXPOSED_CAUTION"
    assert reopened_item.findings[0].status == "EXPOSED_CAUTION"

    # Determinism: identical assessment yields identical results
    a1 = evac.assess_roads(ev_sc.scenario_id, graph)
    a2 = evac.assess_roads(ev_sc.scenario_id, graph)
    assert [(r.edge_id, r.overall_status, r.sampled_point_count) for r in a1.roads] == [
        (r.edge_id, r.overall_status, r.sampled_point_count) for r in a2.roads
    ]

    # Cleanup removes session without leaking
    evac.cleanup_scenario(ev_sc.scenario_id)
    assert ev_sc.scenario_id not in evac._sessions  # type: ignore[attr-defined]


def test_api_endpoints_422_framework_only_and_cleanup():
    client = TestClient(app)
    sc = client.post(
        "/api/v1/disaster/scenarios",
        json={
            "scenario_type": "EVACUATION",
            "name": "API Evac 651",
            "location_name": "Pune",
            "bbox": {"south": 18.50, "west": 73.84, "north": 18.54, "east": 73.88},
        },
    )
    assert sc.status_code == 201
    sid = sc.json()["scenario_id"]
    try:
        # EVACUATION remains framework-only in Step 6.5.1!
        st = client.get(f"/api/v1/disaster/scenarios/{sid}/state").json()
        assert st["framework_only"] is True

        # Invalid threshold -> HTTP 422
        r_422 = client.post(
            f"/api/v1/disaster/scenarios/{sid}/evacuation/configure",
            json={
                "incident": {"incident_type": "OTHER", "manual_circle": {"center_lat": 18.52, "center_lon": 73.85, "radius_m": 200}},
                "policy": {"flood_caution_depth_m": 0.5, "flood_impassable_depth_m": 0.1},
            },
        )
        assert r_422.status_code == 422

        # Valid manual OTHER incident configure
        r_cfg = client.post(
            f"/api/v1/disaster/scenarios/{sid}/evacuation/configure",
            json={
                "incident": {"incident_type": "OTHER", "manual_circle": {"center_lat": 18.52, "center_lon": 73.85, "radius_m": 200}},
            },
        )
        assert r_cfg.status_code == 200
        assert r_cfg.json()["framework_only"] is True

        # Diagnostics & roads endpoints return cleanly
        assert client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/diagnostics").status_code == 200
        assert client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/roads").status_code == 200

        # Non-EVACUATION scenario rejected
        fl_id = client.post(
            "/api/v1/disaster/scenarios",
            json={"scenario_type": "FLOOD", "name": "NotEvac", "location_name": "Pune", "bbox": {"south": 18.51, "west": 73.84, "north": 18.52, "east": 73.85}},
        ).json()["scenario_id"]
        try:
            assert client.get(f"/api/v1/disaster/scenarios/{fl_id}/evacuation/diagnostics").status_code == 400
        finally:
            client.delete(f"/api/v1/disaster/scenarios/{fl_id}")
    finally:
        assert client.delete(f"/api/v1/disaster/scenarios/{sid}").status_code == 204
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/evacuation/diagnostics").status_code == 404


def test_step6511_sampling_cap_vertex_preservation_and_degenerates():
    """Verify Step 6.5.1.1: original vertices preserved, sample_cap_hit downgrades coverage, degenerates safe."""
    from app.disaster.evacuation.road_hazard import sample_polyline_points

    # 1. Original vertices ALWAYS preserved even when len(geometry) > max_samples
    geom = [[73.850 + i * 0.001, 18.520] for i in range(6)]
    pts, cap_hit, omitted = sample_polyline_points(geom, interval_m=20.0, max_samples=4)
    assert cap_hit is True
    assert len(pts) >= len(geom)
    assert (geom[0][1], geom[0][0]) == pts[0]
    assert (geom[-1][1], geom[-1][0]) == pts[-1]
    for lon, lat in geom:
        assert (lat, lon) in pts

    # 2. sample_cap_hit=True prevents PASSABLE_SCREENED even when all sampled points are dry
    fl_dry = FloodGridSnapshot(
        scenario_id="dis-flood-cap", rows=4, cols=4,
        south=18.515, west=73.848, north=18.525, east=73.862,
        cell_height_m=278.0, cell_width_m=369.0,
        elevations=tuple([550.0] * 16), depths=tuple([0.0] * 16),
        model_version="flood-d8-screening-0.2.0", sim_time_s=0.0, updated_at="2026-12-23T00:00:00Z",
    )
    cap_policy = RoadHazardPolicy(max_sample_spacing_m=20.0, max_samples_per_edge=4)
    res_cap = evaluate_edge_against_snapshot(
        "e-long", "Long Dry Rd", "primary", 1050.0,
        [[73.850, 18.520], [73.860, 18.520]],
        ResolvedIncidentSnapshot("FLOOD", None, flood=fl_dry),
        cap_policy, interval_m=20.0,
    )
    assert res_cap.sample_cap_hit is True
    assert res_cap.omitted_interpolated_segments >= 1
    assert res_cap.coverage_state == "PARTIAL"
    assert res_cap.overall_status == "HAZARD_DATA_UNAVAILABLE"

    # 3. Degenerate geometries (empty, single-point, repeated vertices, zero-length)
    assert sample_polyline_points([], 25.0, 10) == ([], False, 0)
    assert sample_polyline_points([[73.85, 18.52]], 25.0, 10) == ([(18.52, 73.85)], False, 0)
    pts_zero, hit_zero, _ = sample_polyline_points([[73.85, 18.52], [73.85, 18.52]], 25.0, 10)
    assert len(pts_zero) == 2 and hit_zero is False


def test_step6511_exact_manual_zone_intersections():
    """Verify narrow polygon, boundary contact, circle crossing between samples, and tangency."""
    from app.disaster.evacuation.incident import ManualZoneSnapshot

    # Narrow 5 m wide N-S polygon strip crossed by a 1 km E-W road (easily missed by point sampling!)
    narrow_poly = ManualZoneSnapshot(
        circle=None,
        polygon_ring=(
            (73.85500, 18.51900),
            (73.85504, 18.51900),
            (73.85504, 18.52100),
            (73.85500, 18.52100),
        ),
    )
    policy = RoadHazardPolicy(max_sample_spacing_m=250.0, manual_zone_status="HAZARD_IMPACTED")
    res_poly = evaluate_edge_against_snapshot(
        "e-cross", "Crossing Rd", "primary", 1050.0,
        [[73.850, 18.520], [73.860, 18.520]],
        ResolvedIncidentSnapshot("OTHER", None, manual=narrow_poly),
        policy, interval_m=250.0,
    )
    assert res_poly.overall_status == "HAZARD_IMPACTED"
    assert res_poly.is_blocked_by_policy is False  # NOT auto-closed!
    assert res_poly.findings[0].metric_value == 1.0

    # Polygon boundary contact (road touches south edge exactly)
    assert narrow_poly.intersects_segment(18.51900, 73.850, 18.51900, 73.860) is True
    # Completely outside
    assert narrow_poly.intersects_segment(18.52500, 73.850, 18.52500, 73.860) is False

    # Small 10 m circle sitting between two widely spaced endpoints (missed by coarse point sampling!)
    tiny_circle = ManualZoneSnapshot(
        circle=ManualIncidentCircle(center_lat=18.520, center_lon=73.8552, radius_m=10.0),
        polygon_ring=None,
    )
    res_circ = evaluate_edge_against_snapshot(
        "e-circ", "Circle Cross Rd", "primary", 1050.0,
        [[73.850, 18.520], [73.860, 18.520]],
        ResolvedIncidentSnapshot("OTHER", None, manual=tiny_circle),
        policy, interval_m=500.0,
    )
    assert res_circ.overall_status == "HAZARD_IMPACTED"
    assert res_circ.findings[0].provenance == "USER_DEFINED"

    # Tangent circle (~20 m north of road, radius=20 m)
    tang_circle = ManualZoneSnapshot(
        circle=ManualIncidentCircle(center_lat=18.520 + (20.0 / 111320.0), center_lon=73.855, radius_m=20.0),
        polygon_ring=None,
    )
    assert tang_circle.intersects_segment(18.520, 73.850, 18.520, 73.860) is True

    # Completely missed circle (200 m away, radius 10 m)
    far_circle = ManualZoneSnapshot(
        circle=ManualIncidentCircle(center_lat=18.522, center_lon=73.855, radius_m=10.0),
        polygon_ring=None,
    )
    assert far_circle.intersects_segment(18.520, 73.850, 18.520, 73.860) is False


def test_step6511_closure_limits_duplicates_replace_and_impassability():
    """Verify exact limit (500 accepted, 501 rejected), custom limits, duplicates, empty replace, reopen."""
    mgr, flood, fire, eq, evac = _make_stack()
    ev_sc = _create_sc(mgr, "EVACUATION", "Evac Lim 6511", "Pune")
    fl_sc = _create_sc(mgr, "FLOOD", "Flood Lim 6511", "Pune")
    _inject_synthetic_flood(flood, fl_sc.scenario_id, [0.45] * 16)  # >= 0.30 m

    # Build SYNTHETIC graph with 502 distinct edges
    roads = [
        TrafficNetworkInputRoad(
            id=f"r{i}", name=f"R{i}", category="residential",
            coordinates=[[73.850 + (i % 25) * 0.0004, 18.516 + (i // 25) * 0.0004],
                         [73.8502 + (i % 25) * 0.0004, 18.516 + (i // 25) * 0.0004]],
        )
        for i in range(251)  # bidirectional -> 502 directed edges
    ]
    big_graph = build_road_graph(roads, location_name="Pune")
    all_eids = sorted(big_graph.edges.keys())
    assert len(all_eids) == 502

    # Explicit opt-out: flood_enable_impassable_closure=False -> EXPOSED_CAUTION, NOT blocked by policy!
    evac.configure(ev_sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl_sc.scenario_id),
        policy=RoadHazardPolicy(flood_enable_impassable_closure=False),
    ))
    a_default = evac.assess_roads(ev_sc.scenario_id, big_graph)
    assert a_default.roads[0].overall_status == "EXPOSED_CAUTION"
    assert a_default.roads[0].is_blocked_by_policy is False

    # Exactly 500 accepted (including duplicate edge IDs deduplicated deterministically)
    evac.update_closures(
        ev_sc.scenario_id,
        EvacuationClosuresRequest(action="replace", edge_ids=all_eids[:500] + [all_eids[0], all_eids[1]]),
        big_graph,
    )
    assert len(evac.get_roads(ev_sc.scenario_id).manual_closures) == 500

    # 501st rejected under default 500 limit
    with pytest.raises(ValueError, match="exceed limit"):
        evac.update_closures(
            ev_sc.scenario_id,
            EvacuationClosuresRequest(action="close", edge_ids=[all_eids[500]]),
            big_graph,
        )

    # Reopen nonexistent closure succeeds idempotently & preserves flood findings
    re_none = evac.update_closures(
        ev_sc.scenario_id,
        EvacuationClosuresRequest(action="reopen", edge_ids=[all_eids[501]]),
        big_graph,
    )
    assert re_none.coverage.manually_closed_edges == 500

    # Empty replacement clears manual closures without erasing flood findings
    r_empty = evac.update_closures(
        ev_sc.scenario_id,
        EvacuationClosuresRequest(action="replace", edge_ids=[]),
        big_graph,
    )
    assert r_empty.coverage.manually_closed_edges == 0
    assert r_empty.roads[0].findings[0].status == "EXPOSED_CAUTION"

    # Custom closure limit (2) enforced
    evac.configure(ev_sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl_sc.scenario_id),
        policy=RoadHazardPolicy(max_manual_closures=2, flood_enable_impassable_closure=True),
    ))
    with pytest.raises(ValueError, match="exceed limit"):
        evac.update_closures(
            ev_sc.scenario_id,
            EvacuationClosuresRequest(action="replace", edge_ids=all_eids[:3]),
            big_graph,
        )
    # With flood_enable_impassable_closure=True, depth 0.45 m >= 0.30 m -> HAZARD_IMPACTED + is_blocked_by_policy=True
    a_imp = evac.assess_roads(ev_sc.scenario_id, big_graph)
    assert a_imp.roads[0].overall_status == "HAZARD_IMPACTED"
    assert a_imp.roads[0].is_blocked_by_policy is True


def test_step6511_concurrent_snapshot_and_deletion_safety():
    """Stress-test concurrent evacuation assessments alongside source scenario cleanup/deletion."""
    import concurrent.futures

    mgr, flood, fire, eq, evac = _make_stack()
    ev_sc = _create_sc(mgr, "EVACUATION", "Evac Race", "Pune")
    fl_sc = _create_sc(mgr, "FLOOD", "Flood Race", "Pune")
    _inject_synthetic_flood(flood, fl_sc.scenario_id, [0.15] * 16)
    evac.configure(ev_sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fl_sc.scenario_id)
    ))
    graph = _synthetic_graph()

    def reader():
        for _ in range(10):
            try:
                evac.assess_roads(ev_sc.scenario_id, graph)
            except ScenarioNotFoundError:
                return "not_found_handled"
        return "ok"

    def deleter():
        flood.cleanup_scenario(fl_sc.scenario_id)
        return "deleted"

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(reader), ex.submit(reader), ex.submit(deleter)]
        results = [f.result(timeout=5.0) for f in futs]
    assert "deleted" in results
    # After deletion, assessment safely reports HAZARD_DATA_UNAVAILABLE (never crashes or assumes safe)
    post = evac.assess_roads(ev_sc.scenario_id, graph)
    assert all(r.overall_status == "HAZARD_DATA_UNAVAILABLE" for r in post.roads)

