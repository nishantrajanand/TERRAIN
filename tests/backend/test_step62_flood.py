"""Automated tests for Step 6.2: Flood & Water Inundation Screening."""

from __future__ import annotations

import asyncio
import struct
import zlib

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.disaster.flood.exposure import compute_exposure
from app.disaster.flood.hydrology import (
    build_terrain_grid,
    classify_depth,
    compute_water_level_depths,
    sample_flow_vectors,
    step_pluvial_depths,
)
from app.disaster.flood.png_decoder import decode_png_rgb, terrarium_rgb_to_metres
from app.disaster.flood.schemas import (
    ExposureFeatureInput,
    FloodScenarioConfig,
)
from app.disaster.flood.service import FloodScreeningService
from app.disaster.flood.terrain import TerrariumDEMFetcher, compute_grid_dimensions, native_terrarium_resolution_m
from app.disaster.manager import DisasterScenarioManager
from app.main import app
from app.schemas.disaster import DisasterScenarioCreateRequest, GeoBoundingBox


def _make_terrarium_png(width: int, height: int, elev_fn) -> bytes:
    """Create a valid 8-bit RGB Terrarium PNG buffer for testing."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type 0 (None)
        for x in range(width):
            h = elev_fn(x, y)
            encoded = int(round((h + 32768.0) * 256.0))
            r = (encoded >> 16) & 0xFF
            g = (encoded >> 8) & 0xFF
            b = encoded & 0xFF
            raw.extend((r, g, b))

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _sloped_valley_grid(rows: int = 8, cols: int = 8):
    elevs: list[float | None] = []
    for r in range(rows):
        for c in range(cols):
            # Valley running north-south down column 4
            dist = abs(c - 4)
            elevs.append(100.0 + dist * 4.0 + (rows - 1 - r) * 0.5)
    return build_terrain_grid(
        rows=rows,
        cols=cols,
        south=18.50,
        west=73.84,
        north=18.52,
        east=73.86,
        cell_size_m=50.0,
        elevations=elevs,
    )


def test_png_decoder_and_terrarium_formula_and_nodata():
    png = _make_terrarium_png(4, 4, lambda x, y: 550.25 + x * 10.0)
    w, h, ch, buf = decode_png_rgb(png)
    assert (w, h, ch) == (4, 4, 3)
    assert terrarium_rgb_to_metres(buf[0], buf[1], buf[2]) == pytest.approx(550.25, abs=0.02)
    # Out-of-range elevation rejected as NoData (None)
    assert terrarium_rgb_to_metres(0, 0, 0) is None
    assert terrarium_rgb_to_metres(255, 255, 255) is None


def test_native_resolution_and_bounded_grid_dimensions():
    assert 30.0 < native_terrarium_resolution_m(18.52, 12) < 40.0
    assert 25.0 < native_terrarium_resolution_m(40.75, 12) < 35.0
    bbox = GeoBoundingBox(south=18.50, west=73.80, north=18.60, east=73.90)
    rows, cols, res = compute_grid_dimensions(bbox, 25.0, 2000)
    assert rows * cols <= 2000
    assert res > 25.0


def test_d8_flow_accumulation_pluvial_determinism_and_water_level():
    grid = _sloped_valley_grid(8, 8)
    # Valley outlet cell (row 7, col 4) must accumulate more upstream cells than ridge (row 0, col 0)
    assert grid.flow_acc[7 * 8 + 4] > grid.flow_acc[0]
    assert len(sample_flow_vectors(grid, max_vectors=20)) > 0

    # Deterministic fixed-timestep pluvial accumulation
    d0 = [0.0] * (8 * 8)
    d1 = step_pluvial_depths(
        grid, d0, sim_time_s=0.0, time_step_s=60.0,
        rainfall_intensity_mm_hr=60.0, rainfall_duration_min=30.0, infiltration_mm_hr=5.0,
    )
    d2 = step_pluvial_depths(
        grid, d0, sim_time_s=0.0, time_step_s=60.0,
        rainfall_intensity_mm_hr=60.0, rainfall_duration_min=30.0, infiltration_mm_hr=5.0,
    )
    assert d1 == d2
    assert max(d1) > 0.0

    # Water-level inundation strictly equals max(0, water_level - elev)
    wl = compute_water_level_depths(grid, 102.0)
    assert wl[7 * 8 + 4] == pytest.approx(2.0, abs=0.01)
    assert wl[0] == 0.0
    assert classify_depth(0.02) == "none"
    assert classify_depth(0.10) == "shallow"
    assert classify_depth(0.30) == "moderate"
    assert classify_depth(0.80) == "significant"
    assert classify_depth(2.00) == "deep"


def test_missing_dem_tiles_preserved_as_nodata_and_exposure_honest():
    bbox = GeoBoundingBox(south=18.51, west=73.85, north=18.52, east=73.86)
    fail_transport = httpx.MockTransport(lambda _req: httpx.Response(503))
    fetcher = TerrariumDEMFetcher(cache_dir=None, transport=fail_transport)
    grid, diag = asyncio.run(fetcher.build_grid(bbox, target_res_m=150.0, max_cells=400))
    assert diag.valid_cells == 0
    assert diag.missing_cells == diag.total_cells
    assert diag.provenance == "unavailable"
    assert all(h is None for h in grid.elevations)

    # Exposure screening on valid valley grid
    vgrid = _sloped_valley_grid(8, 8)
    depths = compute_water_level_depths(vgrid, 102.0)
    lat_low, lon_low = vgrid.cell_center(7, 4)
    lat_high, lon_high = vgrid.cell_center(0, 0)
    exp = compute_exposure(
        "s-test",
        vgrid,
        depths,
        buildings=[
            ExposureFeatureInput(id="b1", name="Low Bldg", category="residential", center_lat=lat_low, center_lon=lon_low),
            ExposureFeatureInput(id="b2", name="High Bldg", category="office", center_lat=lat_high, center_lon=lon_high),
        ],
        roads=[
            ExposureFeatureInput(id="r1", name="Valley Rd", category="primary", center_lat=lat_low, center_lon=lon_low),
        ],
    )
    assert exp.exposed_buildings_count == 1
    assert exp.exposed_roads_count == 1
    assert exp.buildings[0].building_id == "b1"
    assert exp.buildings[0].exposure_category == "high"
    assert "structural damage" in exp.buildings[0].note.lower()


def test_flood_service_lifecycle_and_validation_errors():
    settings = Settings(ollama_enabled=False)
    mgr = DisasterScenarioManager(settings)
    rec = mgr.create_scenario(
        DisasterScenarioCreateRequest(
            scenario_type="FLOOD",
            name="Pune Flood Unit",
            location_name="Pune",
            bbox=GeoBoundingBox(south=18.51, west=73.84, north=18.525, east=73.855),
        )
    )
    png = _make_terrarium_png(64, 64, lambda x, y: 540.0 + abs(x - 32) * 0.8 + y * 0.1)
    ok_transport = httpx.MockTransport(lambda _req: httpx.Response(200, content=png))
    svc = FloodScreeningService(
        settings,
        mgr,
        dem_fetcher=TerrariumDEMFetcher(cache_dir=None, transport=ok_transport),
    )

    # Invalid negative rainfall rejected by Pydantic
    with pytest.raises(ValueError):
        FloodScenarioConfig(rainfall_intensity_mm_hr=-5.0)
    # WATER_LEVEL requires water_level_m
    with pytest.raises(ValueError):
        FloodScenarioConfig(flood_type="WATER_LEVEL", water_level_m=None)

    svc.configure(rec.scenario_id, FloodScenarioConfig(flood_type="WATER_LEVEL", water_level_m=560.0, grid_resolution_m=150.0))
    diag = asyncio.run(svc.prepare_terrain(rec.scenario_id))
    assert diag.model_status == "READY"
    assert diag.terrain is not None and diag.terrain.valid_cells > 0
    assert any("drainage" in m.lower() for m in diag.missing_inputs)

    st = asyncio.run(svc.run_screening(rec.scenario_id))
    assert st.model_status == "COMPLETED"
    assert st.inundated_cells > 0
    assert st.max_depth_m is not None and st.max_depth_m > 0
    assert st.provenance == "simulated"

    ext = svc.get_extent(rec.scenario_id)
    assert ext.returned_cells > 0
    fl = svc.get_flow(rec.scenario_id)
    assert fl.returned_vectors > 0

    rs = svc.reset_flood(rec.scenario_id)
    assert rs.step_count == 0 and rs.model_status == "READY"


def test_flood_api_endpoints_and_step4_5_regressions():
    client = TestClient(app)
    created = client.post(
        "/api/v1/disaster/scenarios",
        json={
            "scenario_type": "FLOOD",
            "name": "API Flood",
            "location_name": "Pune",
            "bbox": {"south": 18.51, "west": 73.84, "north": 18.525, "east": 73.855},
        },
    )
    assert created.status_code == 201
    sid = created.json()["scenario_id"]

    # Negative rainfall rejected (422)
    bad = client.post(f"/api/v1/disaster/scenarios/{sid}/flood/configure", json={"rainfall_intensity_mm_hr": -10})
    assert bad.status_code == 422

    assert client.get(f"/api/v1/disaster/scenarios/{sid}/flood/state").status_code == 200
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/flood/diagnostics").status_code == 200
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/flood/extent").status_code == 200
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/flood/flow").status_code == 200
    assert client.delete(f"/api/v1/disaster/scenarios/{sid}").status_code == 204

    # Regressions
    assert client.get("/api/v1/traffic/status").status_code == 200
    assert client.get("/api/v1/environment/status").status_code == 200


def test_numerical_integrity_volume_balance_anisotropic_grid_and_pune_95mm():
    """Verify exact physical reconciliation, partial rainfall overlap, DAG acyclicity, and Pune 95 mm/hr x 20 min."""
    # 1. Latitude-dependent cell area: identical degree bbox is smaller in NYC than Pune
    pune_bbox = GeoBoundingBox(south=18.5064, west=73.8395, north=18.5364, east=73.8695)
    nyc_bbox = GeoBoundingBox(south=40.7430, west=-74.0005, north=40.7730, east=-73.9705)
    assert pune_bbox.area_km2 == pytest.approx(10.576, abs=0.05)
    assert nyc_bbox.area_km2 < pune_bbox.area_km2

    # 2. Grid footprint reconciles with bbox area
    grid_p = build_terrain_grid(
        rows=51, cols=49,
        south=pune_bbox.south, west=pune_bbox.west, north=pune_bbox.north, east=pune_bbox.east,
        cell_size_m=65.0,
        elevations=[540.0 + abs(c - 24) * 0.9 + (50 - r) * 0.08 for r in range(51) for c in range(49)],
    )
    assert grid_p.bbox_area_km2 == pytest.approx(pune_bbox.area_km2, rel=1e-3)
    assert grid_p.cell_height_m != pytest.approx(grid_p.cell_width_m, abs=0.1)

    # 3. Verify D8 graph is strictly acyclic (every arrow goes strictly downhill) and flow_acc conserves sources
    for idx, d_i in enumerate(grid_p.flow_dir):
        if d_i < 0:
            continue
        r, c = divmod(idx, grid_p.cols)
        from app.disaster.flood.hydrology import D8_NEIGHBORS
        dr, dc, _ = D8_NEIGHBORS[d_i]
        nr, nc = r + dr, c + dc
        assert grid_p.conditioned[nr * grid_p.cols + nc] < grid_p.conditioned[idx]
    valid_cells = sum(1 for h in grid_p.elevations if h is not None)
    sink_acc_sum = sum(grid_p.flow_acc[i] for i, d in enumerate(grid_p.flow_dir) if d < 0 and grid_p.elevations[i] is not None)
    # Every valid cell contributes to exactly one sink or leaves via a boundary edge arrow
    assert sink_acc_sum <= valid_cells
    assert grid_p.flow_acc[50 * 49 + 24] > 1

    # 4. Exact mass balance on Pune 95 mm/hr for 20 minutes (theoretical gross rain = 31.667 mm)
    settings = Settings(ollama_enabled=False)
    mgr = DisasterScenarioManager(settings)
    rec = mgr.create_scenario(
        DisasterScenarioCreateRequest(
            scenario_type="FLOOD",
            name="Pune 95mm Audit",
            location_name="Pune",
            bbox=pune_bbox,
        )
    )
    png = _make_terrarium_png(64, 64, lambda x, y: 540.0 + abs(x - 32) * 0.8 + y * 0.05)
    svc = FloodScreeningService(
        settings,
        mgr,
        dem_fetcher=TerrariumDEMFetcher(cache_dir=None, transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=png))),
    )
    svc.configure(
        rec.scenario_id,
        FloodScenarioConfig(
            flood_type="PLUVIAL",
            rainfall_intensity_mm_hr=95.0,
            rainfall_duration_min=20.0,
            infiltration_mm_hr=5.0,
            grid_resolution_m=65.0,
            time_step_s=60.0,
            max_duration_s=1800.0,
        ),
    )
    asyncio.run(svc.prepare_terrain(rec.scenario_id))
    st = asyncio.run(svc.run_screening(rec.scenario_id, max_steps=30))
    wb = st.water_balance

    # Exact gross rainfall depth: 95 mm/hr * (20 / 60) hr = 31.667 mm — NO extra rain after 20 min!
    assert wb.cumulative_rainfall_depth_mm == pytest.approx(95.0 * (20.0 / 60.0), abs=0.01)
    # Mass balance residual must reconcile to near-zero (machine float precision)
    assert abs(wb.mass_balance_residual_m3) < 0.05
    # Exact reconciliation: inundated_volume_m3 == inundated_area_m2 * mean_depth_m
    if st.inundated_cells > 0 and st.mean_depth_m is not None:
        recomputed_vol = (st.inundated_area_km2 * 1_000_000.0) * st.mean_depth_m
        assert st.total_volume_m3 == pytest.approx(recomputed_vol, rel=0.01)
    # Total domain water == inundated + sub-threshold
    assert st.total_domain_water_volume_m3 == pytest.approx(
        wb.inundated_volume_m3 + wb.sub_threshold_volume_m3, abs=0.1
    )

    # 5. Partial final rainfall time step (dt=90s across 120s rain duration -> exact 120s rain total)
    from app.disaster.flood.hydrology import step_pluvial_depths_tracked
    d = [0.0] * (51 * 49)
    p1 = step_pluvial_depths_tracked(
        grid_p, d, sim_time_s=0.0, time_step_s=90.0,
        rainfall_intensity_mm_hr=60.0, rainfall_duration_min=2.0, infiltration_mm_hr=0.0,
    )
    p2 = step_pluvial_depths_tracked(
        grid_p, p1.depths, sim_time_s=90.0, time_step_s=90.0,
        rainfall_intensity_mm_hr=60.0, rainfall_duration_min=2.0, infiltration_mm_hr=0.0,
    )
    # 60 mm/hr for 2 minutes = EXACTLY 2.0 mm (0.002 m), NOT 3.0 mm!
    assert (p1.rain_depth_m + p2.rain_depth_m) * 1000.0 == pytest.approx(2.0, abs=1e-6)


def test_api_json_serialization_precision_reconciles_within_0_1_m3():
    """Acceptance test against serialized HTTP JSON payload (not just internal Python objects)."""
    from app.api.v1.endpoints.disaster import _flood
    from app.disaster.manager import get_disaster_manager

    settings = Settings(ollama_enabled=False)
    mgr = get_disaster_manager(settings)
    png = _make_terrarium_png(64, 64, lambda x, y: 540.0 + abs(x - 32) * 0.8 + y * 0.05)
    test_svc = FloodScreeningService(
        settings,
        mgr,
        dem_fetcher=TerrariumDEMFetcher(cache_dir=None, transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=png))),
    )
    app.dependency_overrides[_flood] = lambda: test_svc
    try:
        client = TestClient(app)
        sc = client.post(
            "/api/v1/disaster/scenarios",
            json={
                "scenario_type": "FLOOD",
                "name": "JSON Precision Test",
                "location_name": "Pune",
                "bbox": {"south": 18.5064, "west": 73.8395, "north": 18.5364, "east": 73.8695},
            },
        )
        assert sc.status_code == 201
        sid = sc.json()["scenario_id"]

        assert client.post(
            f"/api/v1/disaster/scenarios/{sid}/flood/configure",
            json={
                "flood_type": "PLUVIAL",
                "rainfall_intensity_mm_hr": 95.0,
                "rainfall_duration_min": 20.0,
                "infiltration_mm_hr": 5.0,
                "grid_resolution_m": 65.0,
                "time_step_s": 60.0,
                "max_duration_s": 1200.0,
            },
        ).status_code == 200
        assert client.post(f"/api/v1/disaster/scenarios/{sid}/flood/prepare-terrain").status_code == 200
        run_r = client.post(f"/api/v1/disaster/scenarios/{sid}/flood/run?max_steps=20")
        assert run_r.status_code == 200

        # Parse raw HTTP JSON response directly from GET /flood/state
        st = client.get(f"/api/v1/disaster/scenarios/{sid}/flood/state").json()
        wb = st["water_balance"]
        reconciled = (st["inundated_area_km2"] * 1_000_000.0) * st["mean_depth_m"]
        diff_m3 = abs(reconciled - wb["inundated_volume_m3"])

        assert diff_m3 < 0.1, f"Serialized JSON mismatch {diff_m3:.6f} m³ >= 0.1 m³"
        assert st["total_volume_m3"] == wb["inundated_volume_m3"]
        assert abs((wb["inundated_volume_m3"] + wb["sub_threshold_volume_m3"]) - wb["retained_total_volume_m3"]) < 0.1
        assert abs(wb["mass_balance_residual_m3"]) < 0.01
        client.delete(f"/api/v1/disaster/scenarios/{sid}")
    finally:
        app.dependency_overrides.pop(_flood, None)


