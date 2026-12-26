"""Comprehensive automated tests for Step 6.4: Earthquake Impact & Vulnerability Screening.

NOTE: Building/infrastructure lists in this file are clearly labeled SYNTHETIC test
fixtures used solely to exercise deterministic calculations and schemas.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.disaster.earthquake.geo import build_earthquake_grid, haversine_km, hypocentral_distance_km
from app.disaster.earthquake.infrastructure import evaluate_infrastructure
from app.disaster.earthquake.schemas import (
    EarthquakeBuildingInput,
    EarthquakeInfraInput,
    EarthquakePrepareRequest,
    EarthquakeScenarioConfig,
)
from app.disaster.earthquake.service import EarthquakeScreeningService
from app.disaster.earthquake.shaking import compute_relative_shaking, compute_shaking_field
from app.disaster.earthquake.vulnerability import evaluate_buildings
from app.disaster.manager import DisasterScenarioManager
from app.main import app
from app.schemas.disaster import DisasterScenarioConfig, DisasterScenarioCreateRequest, GeoBoundingBox


def _make_eq_service() -> tuple[DisasterScenarioManager, EarthquakeScreeningService]:
    settings = Settings(ollama_enabled=False)
    mgr = DisasterScenarioManager(settings)
    return mgr, EarthquakeScreeningService(settings, mgr)


def _create_eq(mgr: DisasterScenarioManager, name: str, lat: float, lon: float, half: float = 0.02):
    return mgr.create_scenario(
        DisasterScenarioCreateRequest(
            scenario_type="EARTHQUAKE",
            name=name,
            location_name=name,
            bbox=GeoBoundingBox(south=lat - half, west=lon - half, north=lat + half, east=lon + half),
            config=DisasterScenarioConfig(time_step_s=5.0, max_duration_s=60.0, random_seed=42),
        )
    )


def test_haversine_distance_and_hypocentral_geometry():
    # Exact zero distance
    assert haversine_km(18.5214, 73.8545, 18.5214, 73.8545) == pytest.approx(0.0, abs=1e-9)
    # 1 degree latitude ≈ 111.195 km
    assert haversine_km(18.0, 73.85, 19.0, 73.85) == pytest.approx(111.195, abs=0.2)
    # Pune -> Mumbai ≈ 118–121 km
    assert 115.0 < haversine_km(18.5204, 73.8567, 19.0760, 72.8777) < 125.0
    # Hypocentral Pythagoras check
    assert hypocentral_distance_km(3.0, 4.0) == pytest.approx(5.0)


def test_attenuation_monotonicity_and_no_auto_pga():
    prev_idx = 101.0
    for d_km in [0.0, 0.5, 1.0, 2.5, 5.0, 10.0, 25.0]:
        idx, pga, _ = compute_relative_shaking(d_km, 10.0, 6.2, 1.5, 1.0, reference_pga_g=None)
        assert pga is None  # NEVER infer PGA from Mw alone
        assert idx <= prev_idx
        prev_idx = idx

    # With explicit USER_DEFINED reference_pga_g, scaled output stays monotonic
    idx0, pga0, _ = compute_relative_shaking(0.0, 10.0, 6.2, 1.5, 1.0, reference_pga_g=0.25)
    idx5, pga5, _ = compute_relative_shaking(5.0, 10.0, 6.2, 1.5, 1.0, reference_pga_g=0.25)
    assert pga0 == pytest.approx(0.25)
    assert pga5 is not None and pga5 < pga0
    assert idx5 < idx0


def test_config_validation_and_grid_bounds():
    with pytest.raises(ValueError):
        EarthquakeScenarioConfig(epicentre_lat=18.52, epicentre_lon=None)
    with pytest.raises(ValueError):
        EarthquakeScenarioConfig(magnitude_mw=12.0)
    with pytest.raises(ValueError):
        EarthquakeScenarioConfig(focal_depth_km=-5.0)
    with pytest.raises(ValueError):
        EarthquakeScenarioConfig(time_step_s=120.0, max_duration_s=60.0)

    grid, meta = build_earthquake_grid(
        40.7128, -74.0060, 5.0, target_res_m=150.0, max_cells=400, attenuation_profile="standard", attenuation_exponent=1.5
    )
    assert meta.total_cells <= 400
    assert meta.cells_within_radius <= meta.total_cells
    cells = compute_shaking_field(grid, EarthquakeScenarioConfig(analysis_radius_km=5.0))
    assert all(c.epicentral_distance_km <= 5.0 for c in cells)


def test_vulnerability_missing_attributes_and_infrastructure_screening():
    cfg = EarthquakeScenarioConfig(magnitude_mw=6.0, focal_depth_km=8.0, analysis_radius_km=5.0)
    # SYNTHETIC test fixtures
    synthetic_bldgs = [
        EarthquakeBuildingInput(id="b-empty", name="No Tags", center_lat=18.521, center_lon=73.854, tags={}),
        EarthquakeBuildingInput(id="b-partial", name="Material Only", center_lat=18.522, center_lon=73.855, tags={"building:material": "brick"}),
        EarthquakeBuildingInput(
            id="b-full", name="Both Tags", center_lat=18.5215, center_lon=73.8545,
            height_m=12.0, height_source="osm_height", levels=4,
            tags={"building:material": "concrete", "start_date": "1998"},
        ),
    ]
    b_res = evaluate_buildings("s1", 18.521, 73.854, cfg, synthetic_bldgs)
    by_id = {b.building_id: b for b in b_res.items}
    assert by_id["b-empty"].vulnerability_indicator == "INSUFFICIENT_DATA"
    assert by_id["b-empty"].material_provenance == "UNAVAILABLE"
    assert by_id["b-partial"].vulnerability_indicator == "UNKNOWN"
    assert by_id["b-full"].material_provenance == "VERIFIED"
    assert by_id["b-full"].year_provenance == "VERIFIED"
    assert by_id["b-full"].height_provenance == "VERIFIED"
    assert b_res.unknown_or_insufficient_count == 2

    # SYNTHETIC infrastructure fixtures
    synthetic_infra = [
        EarthquakeInfraInput(id="rd-1", name="Main Rd", layer="roads", category="primary", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="br-1", name="River Bridge", layer="bridges", category="bridge", center_lat=18.524, center_lon=73.856),
        EarthquakeInfraInput(id="rl-1", name="Rail Line", layer="railways", category="rail", center_lat=18.525, center_lon=73.857),
        EarthquakeInfraInput(id="fc-1", name="Hospital", layer="facilities", category="hospital", center_lat=18.522, center_lon=73.855),
    ]
    i_res = evaluate_infrastructure("s1", 18.521, 73.854, cfg, synthetic_infra)
    assert i_res.total_checked == 4
    assert i_res.exposed_count == 4
    assert "failure" in i_res.limitation.lower()


def test_deterministic_repeatability_and_three_cities_service():
    mgr, svc = _make_eq_service()
    for city, lat, lon in [("Pune", 18.5214, 73.8545), ("Mumbai", 19.0760, 72.8777), ("New York", 40.7128, -74.0060)]:
        sc1 = _create_eq(mgr, f"{city} A", lat, lon)
        sc2 = _create_eq(mgr, f"{city} B", lat, lon)
        cfg = EarthquakeScenarioConfig(magnitude_mw=6.1, focal_depth_km=10.0, analysis_radius_km=4.0, grid_resolution_m=260.0)
        svc.configure(sc1.scenario_id, cfg)
        svc.configure(sc2.scenario_id, cfg)
        asyncio.run(svc.prepare(sc1.scenario_id, EarthquakePrepareRequest()))
        asyncio.run(svc.prepare(sc2.scenario_id, EarthquakePrepareRequest()))
        sh1 = svc.get_shaking(sc1.scenario_id)
        sh2 = svc.get_shaking(sc2.scenario_id)
        assert sh1.is_validated_gmpe is False
        assert sh1.peak_index == sh2.peak_index
        assert len(sh1.cells) == len(sh2.cells)
        st = asyncio.run(svc.step_once(sc1.scenario_id))
        assert st.geological_data_status == "DATA UNAVAILABLE"
        assert st.wave_sweep_radius_km > 0
        rs = svc.reset_eq(sc1.scenario_id)
        assert rs.step_count == 0 and rs.wave_sweep_radius_km == 0.0


def test_api_endpoints_ai_tool_cleanup_and_coexistence():
    client = TestClient(app)
    sc = client.post(
        "/api/v1/disaster/scenarios",
        json={
            "scenario_type": "EARTHQUAKE",
            "name": "API EQ Test",
            "location_name": "Pune",
            "bbox": {"south": 18.50, "west": 73.83, "north": 18.54, "east": 73.87},
        },
    )
    assert sc.status_code == 201
    sid = sc.json()["scenario_id"]

    # Reject invalid magnitude (422)
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/earthquake/configure", json={"magnitude_mw": 15.0}).status_code == 422

    assert client.post(
        f"/api/v1/disaster/scenarios/{sid}/earthquake/configure",
        json={"magnitude_mw": 5.9, "focal_depth_km": 12.0, "analysis_radius_km": 4.0, "grid_resolution_m": 250.0, "time_step_s": 5.0, "max_duration_s": 30.0},
    ).status_code == 200
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/earthquake/validate").status_code == 200
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/earthquake/prepare", json={}).status_code == 200
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/earthquake/step").status_code == 200
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/earthquake/run?max_steps=4").status_code == 200

    assert client.get(f"/api/v1/disaster/scenarios/{sid}/earthquake/state").json()["geological_data_status"] == "DATA UNAVAILABLE"
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/earthquake/shaking").json()["is_validated_gmpe"] is False
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/earthquake/buildings").status_code == 200
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/earthquake/infrastructure").status_code == 200
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/earthquake/diagnostics").status_code == 200
    prov = client.get(f"/api/v1/disaster/scenarios/{sid}/earthquake/provenance").json()
    assert any(e["provenance"] == "UNAVAILABLE" for e in prov["entries"])

    ai_r = client.post(
        "/api/v1/disaster/ai/query",
        json={"prompt": "Explain earthquake assumptions and geological data", "scenario_id": sid, "use_ollama": False},
    )
    assert ai_r.status_code == 200
    assert "earthquake" in ai_r.json()["tool_called"]
    assert "DATA UNAVAILABLE" in ai_r.json()["summary"]

    # Coexistence: FLOOD + FIRE + EARTHQUAKE
    fl_id = client.post("/api/v1/disaster/scenarios", json={"scenario_type": "FLOOD", "name": "CoFl", "location_name": "Pune", "bbox": {"south": 18.51, "west": 73.84, "north": 18.52, "east": 73.85}}).json()["scenario_id"]
    fi_id = client.post("/api/v1/disaster/scenarios", json={"scenario_type": "FIRE", "name": "CoFi", "location_name": "Pune", "bbox": {"south": 18.51, "west": 73.84, "north": 18.52, "east": 73.85}}).json()["scenario_id"]
    assert client.get(f"/api/v1/disaster/scenarios/{fl_id}/flood/state").status_code == 200
    assert client.get(f"/api/v1/disaster/scenarios/{fi_id}/fire/state").status_code == 200
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/earthquake/state").status_code == 200

    # Reset & delete clean up
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/earthquake/reset").json()["step_count"] == 0
    for xid in (sid, fl_id, fi_id):
        assert client.delete(f"/api/v1/disaster/scenarios/{xid}").status_code == 204
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/earthquake/state").status_code == 404


def test_deduplication_missing_ids_shared_coords_and_coverage_reconciliation():
    """Verify Step 6.4.2 dedup, missing-ID safety, separated vulnerability counts, and coverage metadata."""
    from app.disaster.earthquake.schemas import EarthquakeLayerCoverage

    cfg = EarthquakeScenarioConfig(magnitude_mw=6.0, focal_depth_km=10.0, analysis_radius_km=5.0)
    # SYNTHETIC fixtures:
    # - duplicate stable ID 'b-dup' (counted once)
    # - two distinct IDs 'b-same-1' and 'b-same-2' sharing EXACT coordinates (BOTH kept!)
    # - two missing-ID buildings (BOTH kept, missing_ids_count=2!)
    # - one partial (material only -> UNKNOWN), one both material+year (-> LOW/MODERATE indicator)
    b_list = [
        EarthquakeBuildingInput(id="b-dup", center_lat=18.521, center_lon=73.854, tags={}),
        EarthquakeBuildingInput(id="b-dup", center_lat=18.521, center_lon=73.854, tags={}),
        EarthquakeBuildingInput(id="b-same-1", center_lat=18.522, center_lon=73.855, tags={"building:material": "brick"}),
        EarthquakeBuildingInput(id="b-same-2", center_lat=18.522, center_lon=73.855, tags={"building:material": "concrete", "start_date": "2010"}),
        EarthquakeBuildingInput(id="", center_lat=18.523, center_lon=73.856, tags={}),
        EarthquakeBuildingInput(id="   ", center_lat=18.523, center_lon=73.856, tags={}),
    ]
    fe_cov = EarthquakeLayerCoverage(
        loaded=8000,
        deduplicated=8000,
        duplicates_removed=0,
        missing_ids=0,
        eligible_in_radius=7500,
        submitted=6,
        analyzed=5,
        omitted=7495,
        coverage_pct=0.1,
        truncated=True,
        selection_method="epicentre_priority_stratified_radial_azimuth",
    )
    b_res = evaluate_buildings("s-dedup", 18.521, 73.854, cfg, b_list, submitted_coverage=fe_cov)
    assert b_res.total_checked == 5
    assert b_res.duplicates_removed == 1
    assert b_res.missing_ids_count == 2
    assert b_res.confirmed_indicator_count == 1
    assert b_res.unknown_count == 1
    assert b_res.insufficient_data_count == 3
    assert b_res.unknown_or_insufficient_count == 4
    assert b_res.coverage is not None
    assert b_res.coverage.truncated is True
    assert b_res.coverage.loaded == 8000
    assert b_res.coverage.client_reported_loaded == 8000
    assert b_res.coverage.client_reported_eligible_in_radius == 7500
    assert b_res.coverage.submitted_count == 6
    assert b_res.coverage.server_duplicates_removed == 1
    assert b_res.coverage.server_unique_count == 5
    assert b_res.coverage.server_in_radius_count == 5
    assert b_res.coverage.server_outside_radius_count == 0
    assert b_res.coverage.server_analyzed_count == 5
    assert b_res.coverage.server_unanalyzed_count == 0
    assert b_res.coverage.omitted == 7494
    assert b_res.coverage.eligible_in_radius == 7499

    # Infrastructure dedup per layer: same ID in 'roads' twice -> counted ONCE;
    # same ID in 'roads' AND 'bridges' -> BOTH kept (different layer categories!)
    i_list = [
        EarthquakeInfraInput(id="id-1", layer="roads", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="id-1", layer="roads", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="id-1", layer="bridges", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="", layer="roads", center_lat=18.522, center_lon=73.855),
        EarthquakeInfraInput(id="", layer="roads", center_lat=18.522, center_lon=73.855),
    ]
    i_res = evaluate_infrastructure("s-dedup", 18.521, 73.854, cfg, i_list)
    assert i_res.total_checked == 4
    assert i_res.duplicates_removed == 1
    assert i_res.server_duplicates_removed == 1
    assert i_res.missing_ids_count == 2
    assert i_res.by_layer["roads"] == 3
    assert i_res.by_layer["bridges"] == 1


def test_step644_schema_validation_trust_boundary_and_dual_dedup():
    """Step 6.4.4 regression tests using clearly labeled SYNTHETIC fixtures."""
    from app.disaster.earthquake.schemas import EarthquakeLayerCoverage

    cfg = EarthquakeScenarioConfig(magnitude_mw=6.0, focal_depth_km=10.0, analysis_radius_km=5.0)

    # 1. Negative counts and invalid coverage_pct must be rejected (no silent clamping)
    for bad_kwargs in [
        {"loaded": -1},
        {"omitted": -2},
        {"duplicates_removed": -3},
        {"missing_ids": -4},
        {"coverage_pct": -0.1},
        {"coverage_pct": 100.1},
        {"loaded": 5, "duplicates_removed": 6},
        {"loaded": 5, "deduplicated": 5, "eligible_in_radius": 6},
        {"loaded": 5, "deduplicated": 5, "eligible_in_radius": 3, "omitted": 4},
        {"client_reported_loaded": 5, "client_reported_duplicates_removed": 6},
    ]:
        with pytest.raises(ValueError):
            EarthquakeLayerCoverage(**bad_kwargs)

    # 2. Valid zero-feature coverage (no division-by-zero)
    zero_b = evaluate_buildings("s-zero", 18.521, 73.854, cfg, [])
    assert zero_b.coverage is not None
    assert zero_b.coverage.coverage_pct == 100.0
    assert zero_b.coverage.truncated is False
    assert zero_b.coverage.server_unique_count == 0
    zero_i = evaluate_infrastructure("s-zero", 18.521, 73.854, cfg, [])
    assert zero_i.total_checked == 0 and zero_i.truncated is False

    # 3. Forged client metadata cannot alter server-verified counts
    forged = EarthquakeLayerCoverage(
        client_reported_loaded=99999,
        client_reported_eligible_in_radius=50000,
        client_reported_duplicates_removed=40000,
        client_reported_missing_ids=777,
        client_selection_method="fake_client_claim",
        loaded=99999,
        deduplicated=59999,
        duplicates_removed=40000,
        missing_ids=777,
        eligible_in_radius=50000,
        submitted=2,
        analyzed=2,
        omitted=49998,
        coverage_pct=0.0,
        truncated=True,
        selection_method="fake_client_claim",
    )
    b_forged = evaluate_buildings(
        "s-forge",
        18.521,
        73.854,
        cfg,
        [
            EarthquakeBuildingInput(id="r1", center_lat=18.521, center_lon=73.854),
            EarthquakeBuildingInput(id="r2", center_lat=18.522, center_lon=73.855),
        ],
        submitted_coverage=forged,
    )
    assert b_forged.server_duplicates_removed == 0
    assert b_forged.client_reported_duplicates_removed == 40000
    assert b_forged.server_unique_count == 2
    assert b_forged.server_in_radius_count == 2
    assert b_forged.coverage is not None
    assert b_forged.coverage.submitted_count == 2
    assert b_forged.coverage.server_duplicates_removed == 0
    assert b_forged.coverage.server_missing_ids == 0
    assert "not be independently verified" in b_forged.trust_boundary_note.lower()

    # 4. Dual FE+BE deduplication: BE duplicate must NOT be counted as omitted!
    fe_dual = EarthquakeLayerCoverage(
        loaded=3, deduplicated=2, duplicates_removed=1, missing_ids=0,
        eligible_in_radius=2, submitted=2, analyzed=2, omitted=0,
        coverage_pct=100.0, truncated=False, selection_method="complete",
    )
    b_dual = evaluate_buildings(
        "s-dual",
        18.521,
        73.854,
        cfg,
        [
            EarthquakeBuildingInput(id="x1", center_lat=18.521, center_lon=73.854),
            EarthquakeBuildingInput(id="x1", center_lat=18.521, center_lon=73.854),
        ],
        submitted_coverage=fe_dual,
    )
    assert b_dual.coverage is not None
    assert b_dual.coverage.server_duplicates_removed == 1
    assert b_dual.coverage.client_reported_duplicates_removed == 1
    assert b_dual.coverage.server_unique_count == 1
    assert b_dual.coverage.server_in_radius_count == 1
    assert b_dual.coverage.server_analyzed_count == 1
    assert b_dual.coverage.server_unanalyzed_count == 0
    assert b_dual.coverage.omitted == 0
    assert b_dual.coverage.truncated is False
    assert b_dual.coverage.selection_method == "complete"
    assert b_dual.coverage.coverage_pct == 100.0

    # 5. Client falsely claims 'complete' while submitting fewer than eligible
    fe_lie = EarthquakeLayerCoverage(
        loaded=10, deduplicated=10, duplicates_removed=0, missing_ids=0,
        eligible_in_radius=10, submitted=2, analyzed=2, omitted=0,
        coverage_pct=100.0, truncated=False, selection_method="complete",
    )
    b_lie = evaluate_buildings(
        "s-lie",
        18.521,
        73.854,
        cfg,
        [
            EarthquakeBuildingInput(id="a1", center_lat=18.521, center_lon=73.854),
            EarthquakeBuildingInput(id="a2", center_lat=18.522, center_lon=73.855),
        ],
        submitted_coverage=fe_lie,
    )
    assert b_lie.coverage is not None
    assert b_lie.coverage.omitted == 8
    assert b_lie.coverage.truncated is True
    assert b_lie.coverage.selection_method == "client_reported_subset"

    # 6. Duplicate IDs within EACH infra category + out-of-radius separation
    i_multi = [
        EarthquakeInfraInput(id="dup-r", layer="roads", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="dup-r", layer="roads", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="dup-b", layer="bridges", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="dup-b", layer="bridges", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="dup-rl", layer="railways", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="dup-rl", layer="railways", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="dup-f", layer="facilities", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="dup-f", layer="facilities", center_lat=18.521, center_lon=73.854),
        EarthquakeInfraInput(id="out-r", layer="roads", center_lat=19.0, center_lon=73.854),
    ]
    ir = evaluate_infrastructure("s-multi", 18.521, 73.854, cfg, i_multi)
    assert ir.server_duplicates_removed == 4
    assert ir.server_unique_count == 5
    assert ir.server_in_radius_count == 4
    assert ir.server_outside_radius_count == 1
    assert ir.layer_coverage["roads"].server_outside_radius_count == 1
    assert ir.layer_coverage["roads"].server_unique_count == 2
    assert ir.layer_coverage["bridges"].server_duplicates_removed == 1
    assert ir.layer_coverage["railways"].server_duplicates_removed == 1
    assert ir.layer_coverage["facilities"].server_duplicates_removed == 1

    # 7. API rejects negative coverage via HTTP 422
    client = TestClient(app)
    sid = client.post(
        "/api/v1/disaster/scenarios",
        json={
            "scenario_type": "EARTHQUAKE",
            "name": "API Neg Cov Test",
            "location_name": "Pune",
            "bbox": {"south": 18.50, "west": 73.83, "north": 18.54, "east": 73.87},
        },
    ).json()["scenario_id"]
    try:
        r_bad = client.post(
            f"/api/v1/disaster/scenarios/{sid}/earthquake/prepare",
            json={"building_coverage": {"loaded": -5}},
        )
        assert r_bad.status_code == 422
        r_pct = client.post(
            f"/api/v1/disaster/scenarios/{sid}/earthquake/prepare",
            json={"building_coverage": {"coverage_pct": 120.0}},
        )
        assert r_pct.status_code == 422
    finally:
        client.delete(f"/api/v1/disaster/scenarios/{sid}")


