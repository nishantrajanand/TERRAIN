"""Comprehensive automated tests for Step 6.3: Fire & Heat Propagation Intelligence."""

from __future__ import annotations

import asyncio
import math
import random

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.disaster.ai_tools import answer_disaster_query
from app.disaster.fire.exposure import evaluate_fire_exposure
from app.disaster.fire.fuel import (
    STATE_BURNED,
    STATE_BURNING,
    STATE_NODATA,
    STATE_UNBURNABLE,
    STATE_UNBURNED,
    build_fire_grid,
)
from app.disaster.fire.heat import classify_heat_index, compute_heat_grid
from app.disaster.fire.schemas import (
    FireExposureRequest,
    FireFeaturePointInput,
    FireLineInput,
    FirePolygonInput,
    FirePrepareRequest,
    FireScenarioConfig,
)
from app.disaster.fire.service import FireScreeningService
from app.disaster.fire.spread import (
    initialize_states,
    moisture_damping_factor,
    step_fire_spread,
    wind_alignment_factor,
)
from app.disaster.manager import DisasterScenarioManager
from app.environment.providers.open_meteo import OpenMeteoClient
from app.main import app
from app.schemas.disaster import (
    DisasterScenarioConfig,
    DisasterScenarioCreateRequest,
    GeoBoundingBox,
)


def _pune_bbox() -> GeoBoundingBox:
    return GeoBoundingBox(south=18.510, west=73.840, north=18.532, east=73.862)


def _nyc_bbox() -> GeoBoundingBox:
    return GeoBoundingBox(south=40.745, west=-74.000, north=40.767, east=-73.978)


def _veg_poly(south: float, west: float, north: float, east: float, cat: str = "forest") -> FirePolygonInput:
    return FirePolygonInput(
        id=f"veg-{cat}",
        name="Test Woodland",
        category=cat,
        tags={"landuse": cat},
        coordinates=[[west, south], [east, south], [east, north], [west, north], [west, south]],
    )


def _water_poly(south: float, west: float, north: float, east: float) -> FirePolygonInput:
    return FirePolygonInput(
        id="water-1",
        name="Test River",
        category="river",
        tags={"natural": "water"},
        coordinates=[[west, south], [east, south], [east, north], [west, north], [west, south]],
    )


def _make_buildings_grid(bbox: GeoBoundingBox, rows: int = 8, cols: int = 8) -> list[FireFeaturePointInput]:
    out: list[FireFeaturePointInput] = []
    for r in range(rows):
        for c in range(cols):
            lat = bbox.south + (r + 0.5) * (bbox.north - bbox.south) / rows
            lon = bbox.west + (c + 0.5) * (bbox.east - bbox.west) / cols
            out.append(FireFeaturePointInput(id=f"b-{r}-{c}", name=f"Bldg {r}-{c}", category="residential", center_lat=lat, center_lon=lon))
    return out


def _make_service(offline: bool = True) -> tuple[DisasterScenarioManager, FireScreeningService]:
    settings = Settings(ollama_enabled=False)
    mgr = DisasterScenarioManager(settings)
    if offline:
        def _fail(_req: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("Offline test")
        om = OpenMeteoClient(transport=httpx.MockTransport(_fail))
    else:
        om = None
    return mgr, FireScreeningService(settings, mgr, open_meteo=om)


def _create_fire_sc(mgr: DisasterScenarioManager, name: str = "Test Fire", bbox: GeoBoundingBox | None = None, location: str = "Pune"):
    bb = bbox or _pune_bbox()
    return mgr.create_scenario(
        DisasterScenarioCreateRequest(
            scenario_type="FIRE",
            name=name,
            location_name=location,
            bbox=bb,
            config=DisasterScenarioConfig(time_step_s=60.0, max_duration_s=1800.0, random_seed=42),
        )
    )


def test_config_validation_rejects_invalid_inputs():
    # Invalid coordinates
    with pytest.raises(ValueError):
        FireScenarioConfig(ignition_lat=95.0, ignition_lon=73.85)
    # Pair mismatch
    with pytest.raises(ValueError):
        FireScenarioConfig(ignition_lat=18.52, ignition_lon=None)
    # Negative wind speed
    with pytest.raises(ValueError):
        FireScenarioConfig(wind_speed_kmh=-5.0)
    # Invalid time step / exceeding max_duration_s
    with pytest.raises(ValueError):
        FireScenarioConfig(time_step_s=0.0)
    with pytest.raises(ValueError):
        FireScenarioConfig(time_step_s=120.0, max_duration_s=60.0)
    # Invalid moisture & unsupported mode
    with pytest.raises(ValueError):
        FireScenarioConfig(fuel_moisture_pct=150.0)
    with pytest.raises(ValueError):
        FireScenarioConfig(mode="VOLCANO")  # type: ignore[arg-type]


def test_missing_fuel_stays_unavailable_never_fabricated():
    bbox = _pune_bbox()
    cfg = FireScenarioConfig(mode="VEGETATION_FIRE", assume_vegetation_fuel=False)
    grid, meta = build_fire_grid(bbox, cfg)
    assert meta.eligible_fuel_cells == 0
    assert meta.nodata_cells == meta.total_cells
    assert grid.missing_fuel_reason is not None
    states = initialize_states(grid)
    assert all(s == STATE_NODATA for s in states)


def test_non_fuel_water_barrier_and_nodata_block_spread():
    bbox = _pune_bbox()
    mid_lon = (bbox.west + bbox.east) * 0.5
    cfg = FireScenarioConfig(
        mode="VEGETATION_FIRE",
        assume_vegetation_fuel=True,
        wind_speed_kmh=25.0,
        wind_from_deg=270.0,  # blowing west -> east across barrier
        base_spread_prob=0.95,
        fuel_moisture_pct=10.0,
        stochastic_variation=False,
        grid_resolution_m=150.0,
    )
    # Vertical water river splitting west and east halves completely
    river = _water_poly(bbox.south, mid_lon - 0.0022, bbox.north, mid_lon + 0.0022)
    grid, meta = build_fire_grid(bbox, cfg, water_polygons=[river])
    assert meta.water_barrier_cells > 0
    states = initialize_states(grid)
    # Ignite west side
    r_mid = grid.rows // 2
    c_west = max(1, grid.cols // 4)
    start_idx = r_mid * grid.cols + c_west
    assert states[start_idx] == STATE_UNBURNED
    states[start_idx] = STATE_BURNING
    elapsed = [0.0] * len(states)
    rng = random.Random(42)

    for _ in range(18):
        res = step_fire_spread(
            grid, states, elapsed, cfg, dt_eff=60.0, wind_speed_kmh=25.0, wind_from_deg=270.0, rng=rng, origin_rc=(r_mid, c_west)
        )
        states = res.states
        elapsed = res.burn_elapsed_s

    # East of the river must remain completely untouched
    for r in range(grid.rows):
        for c in range(grid.cols):
            _, clon = grid.cell_center(r, c)
            idx = r * grid.cols + c
            if grid.fuel_class[idx] == "non_fuel_water":
                assert states[idx] == STATE_UNBURNABLE
            elif clon > mid_lon + 0.0025:
                assert states[idx] == STATE_UNBURNED


def test_wind_direction_and_moisture_influence_spread():
    # Downwind (east step when wind blows FROM west = 270°) > upwind (west step)
    w_east = wind_alignment_factor(0, 1, 60.0, 60.0, 30.0, 270.0)
    w_west = wind_alignment_factor(0, -1, 60.0, 60.0, 30.0, 270.0)
    assert w_east > 1.5
    assert w_west < 0.7
    assert w_east > w_west * 2.5
    # Calm wind = neutral 1.0
    assert wind_alignment_factor(0, 1, 60.0, 60.0, 0.0, 270.0) == 1.0

    # Higher fuel moisture strictly lowers damping factor
    assert moisture_damping_factor(15.0) > moisture_damping_factor(50.0) > moisture_damping_factor(90.0)


def test_determinism_identical_seed_and_stochastic_difference():
    bbox = _pune_bbox()
    cfg = FireScenarioConfig(
        mode="VEGETATION_FIRE",
        assume_vegetation_fuel=True,
        grid_resolution_m=150.0,
        base_spread_prob=0.45,
        wind_speed_kmh=15.0,
        wind_from_deg=270.0,
        stochastic_variation=True,
    )
    grid, _ = build_fire_grid(bbox, cfg)

    def _run_seed(seed: int) -> list[int]:
        st = initialize_states(grid)
        idx0 = (grid.rows // 2) * grid.cols + (grid.cols // 2)
        st[idx0] = STATE_BURNING
        el = [0.0] * len(st)
        rng = random.Random(seed)
        for _ in range(8):
            res = step_fire_spread(grid, st, el, cfg, dt_eff=60.0, wind_speed_kmh=15.0, wind_from_deg=270.0, rng=rng)
            st, el = res.states, res.burn_elapsed_s
        return st

    a1 = _run_seed(1234)
    a2 = _run_seed(1234)
    b = _run_seed(9999)
    assert a1 == a2
    assert a1 != b


def test_urban_vegetation_heat_modes_and_lifecycle():
    mgr, svc = _make_service(offline=True)
    bbox = _pune_bbox()

    # A. URBAN_FIRE (offline user-defined)
    sc_u = _create_fire_sc(mgr, "Urban Pune", bbox)
    svc.configure(sc_u.scenario_id, FireScenarioConfig(
        mode="URBAN_FIRE",
        ignition_lat=18.521, ignition_lon=73.851,
        assume_urban_fuel=True, assume_vegetation_fuel=True,
        use_live_weather=True,  # Offline fallback must stay USER_DEFINED
        wind_speed_kmh=18.0, wind_from_deg=270.0,
        grid_resolution_m=140.0, time_step_s=60.0, max_duration_s=200.0,
    ))
    bldgs = _make_buildings_grid(bbox, 10, 10)
    roads = [FireLineInput(id="r1", name="Main Rd", category="primary", coordinates=[[73.845, 18.515], [73.858, 18.515]])]
    diag_u = asyncio.run(svc.prepare(sc_u.scenario_id, FirePrepareRequest(buildings=bldgs, roads=roads)))
    assert diag_u.wind is not None and diag_u.wind.provenance == "USER_DEFINED"
    assert diag_u.grid is not None and diag_u.grid.urban_assumed_cells > 0
    assert any("material" in m.lower() for m in diag_u.missing_inputs)

    # Run hits partial final step: 3*60 = 180, then dt_eff = 20 -> 200.0s exact
    st_u = asyncio.run(svc.run_screening(sc_u.scenario_id, max_steps=10))
    assert st_u.model_status == "COMPLETED"
    assert st_u.sim_time_s == pytest.approx(200.0)
    assert st_u.step_count == 4
    assert st_u.affected_area_km2 > 0

    # No propagation after completion
    st_after = asyncio.run(svc.step_once(sc_u.scenario_id))
    assert st_after.step_count == st_u.step_count

    # Exposure screening after run (before reset)
    exp = svc.evaluate_exposure(
        sc_u.scenario_id,
        FireExposureRequest(
            buildings=bldgs,
            roads=[FireFeaturePointInput(id="r1", name="Main Rd", category="primary", center_lat=18.521, center_lon=73.851)],
        ),
    )
    assert exp.exposed_buildings_count > 0
    assert "centroid" in exp.geometry_limitation.lower()

    # Reset clears stale fire state and cached exposure cleanly
    rs = svc.reset_fire(sc_u.scenario_id)
    assert rs.step_count == 0 and rs.sim_time_s == 0.0 and rs.burned_cells == 0
    assert svc.get_last_exposure(sc_u.scenario_id).exposed_buildings_count == 0

    # B. VEGETATION_FIRE with real OSM-style forest polygon
    sc_v = _create_fire_sc(mgr, "Veg Pune", bbox)
    svc.configure(sc_v.scenario_id, FireScenarioConfig(
        mode="VEGETATION_FIRE",
        ignition_lat=18.521, ignition_lon=73.851,
        assume_vegetation_fuel=False,
        grid_resolution_m=140.0, time_step_s=60.0, max_duration_s=300.0,
    ))
    veg = _veg_poly(18.515, 73.845, 18.527, 73.857, "forest")
    diag_v = asyncio.run(svc.prepare(sc_v.scenario_id, FirePrepareRequest(vegetation_polygons=[veg])))
    assert diag_v.grid is not None and diag_v.grid.vegetation_cells > 0
    st_v = asyncio.run(svc.run_screening(sc_v.scenario_id, max_steps=5))
    assert st_v.provenance == "SIMULATED"
    assert st_v.active_burning_cells + st_v.burned_cells >= 1

    # C. HEAT_EXPOSURE standalone mode (relative index 0-100, NOT °C or kW/m²)
    sc_h = _create_fire_sc(mgr, "Heat Pune", bbox)
    svc.configure(sc_h.scenario_id, FireScenarioConfig(
        mode="HEAT_EXPOSURE",
        ignition_lat=18.521, ignition_lon=73.851,
        wind_speed_kmh=20.0, wind_from_deg=270.0,
        grid_resolution_m=140.0, time_step_s=60.0, max_duration_s=180.0,
    ))
    asyncio.run(svc.prepare(sc_h.scenario_id, FirePrepareRequest()))
    asyncio.run(svc.step_once(sc_h.scenario_id))
    heat = svc.get_heat(sc_h.scenario_id)
    assert heat.unit == "relative_index_0_100"
    assert heat.is_physical_temperature is False
    assert heat.is_radiative_flux_kw_m2 is False
    assert heat.peak_index > 50.0 and heat.peak_index <= 100.0
    assert heat.exposed_cells > 0
    assert classify_heat_index(85.0) == "extreme"
    assert classify_heat_index(10.0) == "none"


def test_stop_blocks_propagation_and_latitude_area_differs():
    mgr, svc = _make_service()
    sc = _create_fire_sc(mgr, "Stop Test", _pune_bbox())
    svc.configure(sc.scenario_id, FireScenarioConfig(mode="URBAN_FIRE", assume_vegetation_fuel=True, grid_resolution_m=150.0))
    asyncio.run(svc.prepare(sc.scenario_id, FirePrepareRequest(buildings=_make_buildings_grid(_pune_bbox(), 4, 4))))
    mgr.validate_scenario(sc.scenario_id)
    mgr.stop(sc.scenario_id)
    with pytest.raises(RuntimeError, match="STOPPED"):
        asyncio.run(svc.step_once(sc.scenario_id))

    # Same degree bbox yields smaller cell area in NYC (40.75°N) than Pune (18.52°N)
    cfg = FireScenarioConfig(mode="VEGETATION_FIRE", assume_vegetation_fuel=True, grid_resolution_m=150.0)
    _, meta_pune = build_fire_grid(_pune_bbox(), cfg)
    _, meta_nyc = build_fire_grid(_nyc_bbox(), cfg)
    assert meta_nyc.bbox_area_km2 < meta_pune.bbox_area_km2
    assert meta_nyc.cell_width_m < meta_pune.cell_width_m


def test_api_endpoints_events_ai_tool_and_regressions():
    client = TestClient(app)
    created = client.post(
        "/api/v1/disaster/scenarios",
        json={
            "scenario_type": "FIRE",
            "name": "API Fire Test",
            "location_name": "Pune",
            "bbox": {"south": 18.515, "west": 73.845, "north": 18.529, "east": 73.859},
        },
    )
    assert created.status_code == 201
    sid = created.json()["scenario_id"]

    # Reject invalid wind speed via FastAPI Pydantic (422)
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/fire/configure", json={"wind_speed_kmh": -12}).status_code == 422
    # Reject ignition outside bbox (400)
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/fire/configure", json={"ignition_lat": 40.75, "ignition_lon": -73.99}).status_code == 400

    assert client.post(
        f"/api/v1/disaster/scenarios/{sid}/fire/configure",
        json={"mode": "URBAN_FIRE", "assume_urban_fuel": True, "assume_vegetation_fuel": True, "grid_resolution_m": 140.0, "time_step_s": 60.0, "max_duration_s": 180.0},
    ).status_code == 200
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/fire/validate").status_code == 200
    prep = client.post(f"/api/v1/disaster/scenarios/{sid}/fire/prepare", json={})
    assert prep.status_code == 200
    assert any(e["event_type"] == "ignition_registered" for e in prep.json()["events"])

    assert client.post(f"/api/v1/disaster/scenarios/{sid}/fire/step").status_code == 200
    st = client.get(f"/api/v1/disaster/scenarios/{sid}/fire/state")
    assert st.status_code == 200 and st.json()["step_count"] == 1
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/fire/spread").status_code == 200
    heat = client.get(f"/api/v1/disaster/scenarios/{sid}/fire/heat")
    assert heat.status_code == 200 and heat.json()["is_physical_temperature"] is False
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/fire/exposure").status_code == 200
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/fire/diagnostics").status_code == 200

    # Grounded AI tool (offline — no Ollama)
    ai_r = client.post(
        "/api/v1/disaster/ai/query",
        json={"prompt": "Summarize fire assumptions and wind provenance", "scenario_id": sid, "use_ollama": False},
    )
    assert ai_r.status_code == 200
    assert "fire" in ai_r.json()["tool_called"]
    assert "USER_DEFINED" in ai_r.json()["summary"]

    # Reset & delete clean up stale state
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/fire/reset").json()["step_count"] == 0
    assert client.delete(f"/api/v1/disaster/scenarios/{sid}").status_code == 204
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/fire/state").status_code == 404

    # Existing flood, traffic, environment routes unaffected
    fl_sc = client.post(
        "/api/v1/disaster/scenarios",
        json={"scenario_type": "FLOOD", "name": "Flood Check", "location_name": "Pune", "bbox": {"south": 18.51, "west": 73.84, "north": 18.52, "east": 73.85}},
    )
    assert fl_sc.status_code == 201
    fsid = fl_sc.json()["scenario_id"]
    assert client.get(f"/api/v1/disaster/scenarios/{fsid}/flood/state").status_code == 200
    assert client.delete(f"/api/v1/disaster/scenarios/{fsid}").status_code == 204
    assert client.get("/api/v1/traffic/status").status_code == 200
    assert client.get("/api/v1/environment/status").status_code == 200
