"""Thread-safe orchestrating service for Step 6.3 Fire & Heat Propagation Screening.

Ties cleanly into Step 6.1 DisasterScenarioManager and Step 5 OpenMeteoClient.
Never fabricates missing fuel, wind, building materials, or emergency response data.
"""

from __future__ import annotations

import asyncio
import math
import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.core.config import Settings
from app.disaster.fire.exposure import evaluate_fire_exposure
from app.disaster.fire.fuel import (
    STATE_BURNED,
    STATE_BURNING,
    STATE_NODATA,
    STATE_TO_LABEL,
    STATE_UNBURNABLE,
    STATE_UNBURNED,
    FireGrid,
    build_fire_grid,
)
from app.disaster.fire.heat import classify_heat_index, compute_heat_grid
from app.disaster.fire.schemas import (
    FIRE_HEAT_LEGEND,
    FIRE_MODEL_DISCLAIMER,
    FIRE_MODEL_VERSION,
    FireDiagnosticsResponse,
    FireEventItem,
    FireExposureRequest,
    FireExposureSummary,
    FireFeaturePointInput,
    FireGridMeta,
    FireHeatCell,
    FireHeatResponse,
    FireIgnitionPoint,
    FireLineInput,
    FireModelStatus,
    FirePolygonInput,
    FirePrepareRequest,
    FireScenarioConfig,
    FireSpreadCell,
    FireSpreadResponse,
    FireSpreadSeriesPoint,
    FireStateResponse,
    FireWindInput,
)
from app.disaster.fire.spread import (
    find_fire_front_indices,
    initialize_states,
    step_fire_spread,
    wind_from_to_direction_deg,
)
from app.disaster.flood.terrain import TerrariumDEMFetcher
from app.disaster.manager import DisasterScenarioManager
from app.environment.providers.open_meteo import OpenMeteoClient
from app.geography.cache import LocalTTLCache


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


_STATIC_LIMITATIONS = [
    "Screening-level cellular automaton — NOT a validated wildfire model (e.g., FARSITE/Rothermel) or CFD fire-dynamics simulator.",
    "Does NOT predict flame temperature (°C), radiative heat flux (kW/m²), ignition time, or structural collapse.",
    "Building construction materials, fire resistance, and interior fuel loads are unavailable in OSM/OpenFreeMap.",
    "Vegetation fuel density and moisture are NOT remotely sensed — moisture is a USER_DEFINED assumption.",
    "Does NOT simulate fire-service dispatch, suppression water flow, smoke plume chemistry, or evacuation routing.",
]


@dataclass
class _FireSession:
    scenario_id: str
    config: FireScenarioConfig
    model_status: FireModelStatus = "READY"
    grid: FireGrid | None = None
    grid_meta: FireGridMeta | None = None
    wind: FireWindInput | None = None
    states: list[int] = field(default_factory=list)
    burn_elapsed_s: list[float] = field(default_factory=list)
    heat_indices: list[float] = field(default_factory=list)
    min_dist_grid_m: list[float] = field(default_factory=list)
    exposure_duration_s: list[float] = field(default_factory=list)
    ignition_points: list[FireIgnitionPoint] = field(default_factory=list)
    ignition_indices: list[int] = field(default_factory=list)
    origin_rc: tuple[int, int] | None = None
    rng: random.Random = field(default_factory=lambda: random.Random(42))
    sim_time_s: float = 0.0
    step_count: int = 0
    spread_direction_deg: float | None = None
    fuel_exhausted: bool = False
    series: list[FireSpreadSeriesPoint] = field(default_factory=list)
    events: deque[FireEventItem] = field(default_factory=lambda: deque(maxlen=250))
    next_seq: int = 1
    computation_ms: float = 0.0
    last_exposure: FireExposureSummary | None = None
    cached_buildings: list[FireFeaturePointInput] = field(default_factory=list)
    cached_roads: list[FireLineInput] = field(default_factory=list)
    cached_veg: list[FirePolygonInput] = field(default_factory=list)
    cached_water: list[FirePolygonInput] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing_inputs: list[str] = field(default_factory=list)
    updated_at: str = field(default_factory=_now_iso)


class FireScreeningService:
    """Thread-safe CPU-first fire & heat screening coordinator bound to Step 6.1 scenario IDs."""

    def __init__(
        self,
        settings: Settings,
        manager: DisasterScenarioManager,
        *,
        open_meteo: OpenMeteoClient | None = None,
        dem_fetcher: TerrariumDEMFetcher | None = None,
    ) -> None:
        self._settings = settings
        self._manager = manager
        self._open_meteo = open_meteo or OpenMeteoClient(
            weather_url=settings.open_meteo_weather_url,
            aq_url=settings.open_meteo_aq_url,
            timeout_seconds=settings.env_timeout_seconds,
            weather_cache=LocalTTLCache(f"{settings.geo_cache_dir}/env", ttl_seconds=settings.env_weather_cache_ttl_seconds),
            aq_cache=LocalTTLCache(f"{settings.geo_cache_dir}/env", ttl_seconds=settings.env_aq_cache_ttl_seconds),
        )
        self._dem = dem_fetcher or TerrariumDEMFetcher(cache_dir=settings.geo_cache_dir)
        self._sessions: dict[str, _FireSession] = {}
        self._lock = threading.RLock()

    def _log(
        self,
        sess: _FireSession,
        event_type: str,
        message: str,
        *,
        provenance: str = "SIMULATED",
        details: dict | None = None,
    ) -> None:
        sess.events.append(
            FireEventItem(
                seq=sess.next_seq,
                sim_time_s=round(sess.sim_time_s, 2),
                event_type=event_type,
                message=message,
                provenance=provenance,  # type: ignore[arg-type]
                details=details or {},
            )
        )
        sess.next_seq += 1

    def _ensure_fire_scenario(self, scenario_id: str):
        rec = self._manager.get_scenario(scenario_id)
        if rec.scenario_type != "FIRE":
            raise ValueError(f"Scenario '{scenario_id}' is type '{rec.scenario_type}', not 'FIRE'.")
        return rec

    def _default_wind(self, cfg: FireScenarioConfig) -> FireWindInput:
        return FireWindInput(
            wind_speed_kmh=cfg.wind_speed_kmh,
            wind_from_deg=cfg.wind_from_deg,
            wind_to_deg=round(wind_from_to_direction_deg(cfg.wind_from_deg), 1),
            ambient_temp_c=cfg.ambient_temp_c,
            relative_humidity_pct=cfg.relative_humidity_pct,
            source_type="user_defined",
            source_label="USER_DEFINED wind & weather assumptions (offline-capable)",
            is_forecast=False,
            timestamp=None,
            provenance="USER_DEFINED",
        )

    def _get_or_create_session(self, scenario_id: str) -> _FireSession:
        self._ensure_fire_scenario(scenario_id)
        with self._lock:
            sess = self._sessions.get(scenario_id)
            if sess is None:
                cfg = FireScenarioConfig()
                sess = _FireSession(
                    scenario_id=scenario_id,
                    config=cfg,
                    wind=self._default_wind(cfg),
                    rng=random.Random(cfg.random_seed),
                )
                self._log(
                    sess,
                    "scenario_initialized",
                    f"Initialized {cfg.mode} screening session (seed={cfg.random_seed}).",
                    provenance="USER_DEFINED",
                )
                self._sessions[scenario_id] = sess
            return sess

    def _validate_ignitions_in_bbox(self, rec, cfg: FireScenarioConfig) -> list[FireIgnitionPoint]:
        bbox = rec.bbox
        pts: list[FireIgnitionPoint] = []
        if cfg.ignition_lat is not None and cfg.ignition_lon is not None:
            if not (bbox.south <= cfg.ignition_lat <= bbox.north and bbox.west <= cfg.ignition_lon <= bbox.east):
                raise ValueError(
                    f"Ignition point ({cfg.ignition_lat:.5f}, {cfg.ignition_lon:.5f}) lies outside scenario bounding box."
                )
            pts.append(FireIgnitionPoint(lat=cfg.ignition_lat, lon=cfg.ignition_lon, label="Primary ignition"))
        else:
            pts.append(FireIgnitionPoint(lat=rec.center_lat, lon=rec.center_lon, label="Scenario center (default)"))

        for extra in cfg.additional_ignitions:
            if not (bbox.south <= extra.lat <= bbox.north and bbox.west <= extra.lon <= bbox.east):
                raise ValueError(
                    f"Additional ignition ({extra.lat:.5f}, {extra.lon:.5f}) lies outside scenario bounding box."
                )
            pts.append(extra)
        return pts

    def _reset_runtime_fields(self, sess: _FireSession, rec) -> None:
        sess.sim_time_s = 0.0
        sess.step_count = 0
        sess.spread_direction_deg = None
        sess.fuel_exhausted = False
        sess.series = []
        sess.last_exposure = None
        sess.rng = random.Random(sess.config.random_seed)
        if sess.grid is None:
            sess.states = []
            sess.burn_elapsed_s = []
            sess.heat_indices = []
            sess.min_dist_grid_m = []
            sess.exposure_duration_s = []
            sess.ignition_indices = []
            sess.origin_rc = None
            return

        grid = sess.grid
        n = grid.rows * grid.cols
        sess.states = initialize_states(grid)
        sess.burn_elapsed_s = [0.0] * n
        sess.exposure_duration_s = [0.0] * n
        sess.ignition_points = self._validate_ignitions_in_bbox(rec, sess.config)
        sess.ignition_indices = []

        for pt in sess.ignition_points:
            rc = grid.latlon_to_rc(pt.lat, pt.lon)
            if rc is None:
                continue
            idx = rc[0] * grid.cols + rc[1]
            # Snap to nearest eligible cell within 2 cells ONLY if origin cell itself is non-fuel?
            # Honesty rule: DO NOT invent fuel on water/NoData; log clearly if ignition lands on non-fuel.
            if sess.config.mode == "HEAT_EXPOSURE":
                sess.ignition_indices.append(idx)
                sess.states[idx] = STATE_BURNING
            elif sess.states[idx] == STATE_UNBURNED:
                sess.ignition_indices.append(idx)
                sess.states[idx] = STATE_BURNING
            else:
                # Explicitly warn without fabricating fuel on water/NoData
                sess.warnings.append(
                    f"Ignition '{pt.label}' landed on non-eligible cell ({grid.fuel_class[idx]}). "
                    "No fuel was fabricated; fire will not spread from this cell."
                )

        if sess.ignition_points:
            sess.origin_rc = grid.latlon_to_rc(sess.ignition_points[0].lat, sess.ignition_points[0].lon)
        else:
            sess.origin_rc = None

        # Compute initial t=0 heat field around active sources
        wind = sess.wind or self._default_wind(sess.config)
        h_idx, min_d, exp_dur = compute_heat_grid(
            grid,
            list(sess.ignition_indices),
            sess.exposure_duration_s,
            dt_s=0.0,
            heat_decay_m=sess.config.heat_decay_m,
            heat_radius_m=sess.config.heat_exposure_radius_m,
            wind_speed_kmh=wind.wind_speed_kmh,
            wind_from_deg=wind.wind_from_deg,
            heat_wind_stretch=sess.config.heat_wind_stretch,
        )
        sess.heat_indices = h_idx
        sess.min_dist_grid_m = min_d
        sess.exposure_duration_s = exp_dur

    def configure(self, scenario_id: str, config: FireScenarioConfig) -> FireDiagnosticsResponse:
        rec = self._ensure_fire_scenario(scenario_id)
        lim = self._manager.get_status().resource_limits
        if config.max_cells > lim.max_objects:
            raise ValueError(f"max_cells ({config.max_cells}) exceeds resource limit ({lim.max_objects}).")
        if config.max_duration_s > lim.max_duration_s:
            raise ValueError(f"max_duration_s ({config.max_duration_s}s) exceeds limit ({lim.max_duration_s}s).")
        if config.time_step_s < lim.min_time_step_s or config.time_step_s > lim.max_time_step_s:
            raise ValueError(
                f"time_step_s ({config.time_step_s}s) outside [{lim.min_time_step_s}, {lim.max_time_step_s}]."
            )
        pts = self._validate_ignitions_in_bbox(rec, config)

        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            sess.config = config
            sess.ignition_points = pts
            sess.wind = self._default_wind(config)
            sess.warnings = [FIRE_MODEL_DISCLAIMER]
            if sess.grid is not None:
                self._reset_runtime_fields(sess, rec)
                sess.model_status = "READY" if (sess.grid_meta and sess.grid_meta.eligible_fuel_cells > 0) or config.mode == "HEAT_EXPOSURE" else "DATA UNAVAILABLE"
            else:
                sess.model_status = "READY"
            self._log(
                sess,
                "scenario_configured",
                f"Configured {config.mode} (wind={config.wind_speed_kmh} km/h from {config.wind_from_deg}°, moisture={config.fuel_moisture_pct}%, seed={config.random_seed}).",
                provenance="USER_DEFINED",
            )
            sess.updated_at = _now_iso()
        return self.get_diagnostics(scenario_id)

    def validate(self, scenario_id: str) -> FireDiagnosticsResponse:
        rec = self._ensure_fire_scenario(scenario_id)
        sess = self._get_or_create_session(scenario_id)
        self._validate_ignitions_in_bbox(rec, sess.config)
        self._manager.validate_scenario(scenario_id)
        return self.get_diagnostics(scenario_id)

    async def prepare(self, scenario_id: str, payload: FirePrepareRequest | None = None) -> FireDiagnosticsResponse:
        rec = self._ensure_fire_scenario(scenario_id)
        sess = self._get_or_create_session(scenario_id)
        req = payload or FirePrepareRequest()
        t0 = time.perf_counter()

        # Optional DEM fetch for mild upslope adjustment (keeps NoData explicit)
        elevs: list[float | None] | None = None
        dem_res: float | None = None
        if req.fetch_dem:
            try:
                tgrid, tdiag = await self._dem.build_grid(
                    rec.bbox,
                    target_res_m=sess.config.grid_resolution_m,
                    max_cells=sess.config.max_cells,
                )
                elevs = tgrid.elevations
                dem_res = tdiag.source_dem_resolution_m or tdiag.native_resolution_m
            except Exception:
                elevs = None
                dem_res = None

        # Optional live weather from existing Step 5 Open-Meteo client (NEVER labeled physical station!)
        wind = self._default_wind(sess.config)
        if sess.config.use_live_weather:
            try:
                w = await self._open_meteo.fetch_weather(
                    rec.center_lat, rec.center_lon, location_name=rec.location_name
                )
                if w.available:
                    ws = next((o.value for o in w.current if o.parameter == "wind_speed_10m"), None)
                    wd = next((o.value for o in w.current if o.parameter == "wind_direction_10m"), None)
                    t2 = next((o.value for o in w.current if o.parameter == "temperature_2m"), None)
                    rh = next((o.value for o in w.current if o.parameter == "relative_humidity_2m"), None)
                    if ws is not None and wd is not None:
                        wind = FireWindInput(
                            wind_speed_kmh=round(float(ws), 2),
                            wind_from_deg=round(float(wd) % 360.0, 1),
                            wind_to_deg=round(wind_from_to_direction_deg(float(wd) % 360.0), 1),
                            ambient_temp_c=round(float(t2), 1) if t2 is not None else sess.config.ambient_temp_c,
                            relative_humidity_pct=round(float(rh), 1) if rh is not None else sess.config.relative_humidity_pct,
                            source_type="open_meteo_current_nwp",
                            source_label="Open-Meteo current NWP model (10 m wind — ESTIMATED, NOT physical station)",
                            is_forecast=False,
                            timestamp=w.observation_time,
                            provenance="ESTIMATED",
                        )
                    else:
                        wind = FireWindInput(
                            **{
                                **self._default_wind(sess.config).model_dump(),
                                "source_label": "Open-Meteo missing wind fields — using USER_DEFINED assumption",
                            }
                        )
                else:
                    wind = FireWindInput(
                        **{
                            **self._default_wind(sess.config).model_dump(),
                            "source_label": "Open-Meteo unavailable (offline) — using USER_DEFINED assumption",
                        }
                    )
            except Exception:
                wind = FireWindInput(
                    **{
                        **self._default_wind(sess.config).model_dump(),
                        "source_label": "Open-Meteo fetch failed — using USER_DEFINED assumption",
                    }
                )

        def _build():
            return build_fire_grid(
                rec.bbox,
                sess.config,
                buildings=req.buildings,
                roads=req.roads,
                vegetation_polygons=req.vegetation_polygons,
                water_polygons=req.water_polygons,
                elevations=elevs,
                dem_source_resolution_m=dem_res,
            )

        grid, meta = await asyncio.to_thread(_build)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        with self._lock:
            sess.grid = grid
            sess.grid_meta = meta
            sess.wind = wind
            sess.cached_buildings = list(req.buildings)
            sess.cached_roads = list(req.roads)
            sess.cached_veg = list(req.vegetation_polygons)
            sess.cached_water = list(req.water_polygons)
            sess.computation_ms = elapsed_ms
            sess.warnings = [FIRE_MODEL_DISCLAIMER]
            sess.missing_inputs = [
                "Verified building construction material & combustibility dataset (unavailable in OSM).",
                "Verified vegetation fuel-load density & live fuel moisture measurements (USER_DEFINED assumption used).",
                "Physical weather station wind observation at exact ignition point (NWP or USER_DEFINED used).",
                "Fire-service suppression, hydrants, and verified response-time data (not modeled).",
            ]
            if not req.fetch_dem:
                sess.missing_inputs.append("Terrain DEM slope not attached (optional fetch_dem=false; flat-slope factor 1.0 used).")
            if not req.vegetation_polygons:
                sess.missing_inputs.append("No OSM vegetation/park polygons supplied for this bounding box.")
            if not req.buildings:
                sess.missing_inputs.append("No OSM building footprints supplied for this bounding box.")
            if grid.missing_fuel_reason:
                sess.warnings.append(grid.missing_fuel_reason)

            self._reset_runtime_fields(sess, rec)
            if sess.config.mode != "HEAT_EXPOSURE" and meta.eligible_fuel_cells == 0:
                sess.model_status = "DATA UNAVAILABLE"
            else:
                sess.model_status = "READY"
            for pt in sess.ignition_points:
                self._log(
                    sess,
                    "ignition_registered",
                    f"Registered ignition '{pt.label}' at ({pt.lat:.5f}, {pt.lon:.5f}) for {sess.config.mode}.",
                    provenance="USER_DEFINED",
                )
            sess.updated_at = _now_iso()
        return self.get_diagnostics(scenario_id)

    def _active_heat_sources(self, sess: _FireSession) -> list[int]:
        if sess.config.mode == "HEAT_EXPOSURE":
            return list(sess.ignition_indices)
        return [i for i, st in enumerate(sess.states) if st == STATE_BURNING]

    def _ensure_runnable(self, sess: _FireSession, rec) -> None:
        if rec.status == "stopped":
            raise RuntimeError("Scenario is STOPPED. Reset or validate before executing fire screening.")
        if sess.grid is None or sess.grid_meta is None:
            raise RuntimeError("Fire fuel grid not prepared. Call /fire/prepare first.")
        if sess.config.mode != "HEAT_EXPOSURE" and sess.grid_meta.eligible_fuel_cells == 0:
            raise RuntimeError(
                sess.grid.missing_fuel_reason
                or "No eligible fuel cells available — cannot propagate fire without fuel data or explicit assumptions."
            )

    async def step_once(self, scenario_id: str) -> FireStateResponse:
        rec = self._ensure_fire_scenario(scenario_id)
        sess = self._get_or_create_session(scenario_id)
        self._ensure_runnable(sess, rec)
        if sess.model_status in ("COMPLETED", "STOPPED") or sess.sim_time_s >= sess.config.max_duration_s:
            return self.get_state(scenario_id)

        def _compute_one():
            t0 = time.perf_counter()
            grid = sess.grid
            assert grid is not None
            wind = sess.wind or self._default_wind(sess.config)
            dt_eff = min(sess.config.time_step_s, max(0.0, sess.config.max_duration_s - sess.sim_time_s))

            if sess.config.mode == "HEAT_EXPOSURE":
                sources = list(sess.ignition_indices)
                h_idx, min_d, exp_dur = compute_heat_grid(
                    grid,
                    sources,
                    sess.exposure_duration_s,
                    dt_s=dt_eff,
                    heat_decay_m=sess.config.heat_decay_m,
                    heat_radius_m=sess.config.heat_exposure_radius_m,
                    wind_speed_kmh=wind.wind_speed_kmh,
                    wind_from_deg=wind.wind_from_deg,
                    heat_wind_stretch=sess.config.heat_wind_stretch,
                )
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                return None, h_idx, min_d, exp_dur, dt_eff, ms

            spread_res = step_fire_spread(
                grid,
                sess.states,
                sess.burn_elapsed_s,
                sess.config,
                dt_eff=dt_eff,
                wind_speed_kmh=wind.wind_speed_kmh,
                wind_from_deg=wind.wind_from_deg,
                rng=sess.rng,
                origin_rc=sess.origin_rc,
                prev_spread_dir_deg=sess.spread_direction_deg,
            )
            sources = [i for i, st in enumerate(spread_res.states) if st == STATE_BURNING]
            h_idx, min_d, exp_dur = compute_heat_grid(
                grid,
                sources,
                sess.exposure_duration_s,
                dt_s=dt_eff,
                heat_decay_m=sess.config.heat_decay_m,
                heat_radius_m=sess.config.heat_exposure_radius_m,
                wind_speed_kmh=wind.wind_speed_kmh,
                wind_from_deg=wind.wind_from_deg,
                heat_wind_stretch=sess.config.heat_wind_stretch,
            )
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return spread_res, h_idx, min_d, exp_dur, dt_eff, ms

        spread_res, h_idx, min_d, exp_dur, dt_eff, ms = await asyncio.to_thread(_compute_one)

        with self._lock:
            grid = sess.grid
            assert grid is not None
            sess.sim_time_s = round(min(sess.config.max_duration_s, sess.sim_time_s + dt_eff), 4)
            sess.step_count += 1
            sess.heat_indices = h_idx
            sess.min_dist_grid_m = min_d
            sess.exposure_duration_s = exp_dur
            sess.computation_ms = ms
            sess.last_exposure = None

            if spread_res is not None:
                sess.states = spread_res.states
                sess.burn_elapsed_s = spread_res.burn_elapsed_s
                sess.spread_direction_deg = spread_res.spread_direction_deg
                sess.fuel_exhausted = spread_res.fuel_exhausted
                for etype, emsg in spread_res.events:
                    self._log(sess, etype, emsg)
                burning = spread_res.active_burning_count
                burned = spread_res.burned_count
                new_b = len(spread_res.newly_burning)
            else:
                burning = len(sess.ignition_indices)
                burned = 0
                new_b = 0

            area_km2 = ((burning + burned) * grid.cell_area_m2) / 1_000_000.0
            burned_km2 = (burned * grid.cell_area_m2) / 1_000_000.0
            sess.series.append(
                FireSpreadSeriesPoint(
                    step=sess.step_count,
                    sim_time_s=sess.sim_time_s,
                    burning_cells=burning,
                    burned_cells=burned,
                    new_burning_cells=new_b,
                    affected_area_km2=area_km2,
                    burned_area_km2=burned_km2,
                    spread_direction_deg=sess.spread_direction_deg,
                )
            )
            if sess.sim_time_s >= sess.config.max_duration_s or (spread_res is not None and spread_res.active_burning_count == 0):
                sess.model_status = "COMPLETED"
                self._log(sess, "simulation_completed", f"Fire screening completed at t={sess.sim_time_s:.1f}s.")
            else:
                sess.model_status = "PAUSED"
            sess.updated_at = _now_iso()
        return self.get_state(scenario_id)

    async def run_screening(self, scenario_id: str, *, max_steps: int = 20) -> FireStateResponse:
        rec = self._ensure_fire_scenario(scenario_id)
        sess = self._get_or_create_session(scenario_id)
        self._ensure_runnable(sess, rec)
        safe_steps = max(1, min(120, max_steps))
        with self._lock:
            sess.model_status = "RUNNING"
        for _ in range(safe_steps):
            if sess.model_status in ("COMPLETED", "STOPPED") or sess.sim_time_s >= sess.config.max_duration_s:
                break
            await self.step_once(scenario_id)
            if sess.model_status == "COMPLETED":
                break
        return self.get_state(scenario_id)

    def reset_fire(self, scenario_id: str) -> FireStateResponse:
        rec = self._ensure_fire_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            self._reset_runtime_fields(sess, rec)
            sess.model_status = (
                "READY"
                if sess.grid is not None
                and ((sess.grid_meta and sess.grid_meta.eligible_fuel_cells > 0) or sess.config.mode == "HEAT_EXPOSURE")
                else ("DATA UNAVAILABLE" if sess.grid is not None else "READY")
            )
            self._log(sess, "scenario_reset", f"Reset fire screening state to t=0.0s (seed={sess.config.random_seed}).", provenance="USER_DEFINED")
            sess.updated_at = _now_iso()
        return self.get_state(scenario_id)

    def evaluate_exposure(self, scenario_id: str, payload: FireExposureRequest) -> FireExposureSummary:
        self._ensure_fire_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            if sess.grid is None:
                return FireExposureSummary(
                    scenario_id=scenario_id,
                    mode=sess.config.mode,
                    total_buildings_checked=0,
                    exposed_buildings_count=0,
                    total_roads_checked=0,
                    exposed_roads_count=0,
                    provenance="UNAVAILABLE",
                )
            b_in = payload.buildings or sess.cached_buildings
            r_in = payload.roads or [
                FireFeaturePointInput(
                    id=rd.id,
                    name=rd.name,
                    category=rd.category,
                    center_lat=rd.coordinates[len(rd.coordinates) // 2][1],
                    center_lon=rd.coordinates[len(rd.coordinates) // 2][0],
                )
                for rd in sess.cached_roads
                if rd.coordinates
            ]
            sources = self._active_heat_sources(sess)
            summary = evaluate_fire_exposure(
                scenario_id,
                sess.config.mode,
                sess.grid,
                sess.states,
                sess.heat_indices,
                sess.min_dist_grid_m,
                sess.exposure_duration_s,
                buildings=b_in,
                roads=r_in,
                active_source_indices=sources,
            )
            if summary.exposed_buildings_count > 0:
                self._log(sess, "building_exposed", f"{summary.exposed_buildings_count} building(s) entered fire/heat screening exposure zone.")
            if summary.exposed_roads_count > 0:
                self._log(sess, "road_exposed", f"{summary.exposed_roads_count} road midpoint(s) entered fire/heat screening exposure zone.")
            sess.last_exposure = summary
            sess.updated_at = _now_iso()
            return summary

    def get_last_exposure(self, scenario_id: str) -> FireExposureSummary:
        self._ensure_fire_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            if sess.last_exposure is not None:
                return sess.last_exposure
            return FireExposureSummary(
                scenario_id=scenario_id,
                mode=sess.config.mode,
                total_buildings_checked=0,
                exposed_buildings_count=0,
                total_roads_checked=0,
                exposed_roads_count=0,
                provenance="UNAVAILABLE",
            )

    def get_state(self, scenario_id: str) -> FireStateResponse:
        self._ensure_fire_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            grid = sess.grid
            burning = sum(1 for s in sess.states if s == STATE_BURNING)
            burned = sum(1 for s in sess.states if s == STATE_BURNED)
            unburned = sum(1 for s in sess.states if s == STATE_UNBURNED)
            unburnable = sum(1 for s in sess.states if s == STATE_UNBURNABLE)
            nodata = sum(1 for s in sess.states if s == STATE_NODATA)
            front_c = len(find_fire_front_indices(grid, sess.states)) if grid else 0
            area_km2 = ((burning + burned) * grid.cell_area_m2 / 1_000_000.0) if grid else 0.0
            burned_km2 = (burned * grid.cell_area_m2 / 1_000_000.0) if grid else 0.0
            peak_h = max(sess.heat_indices) if sess.heat_indices else 0.0
            heat_exp = sum(1 for v in sess.heat_indices if v >= 15.0)
            pct = (
                round(min(100.0, (sess.sim_time_s / sess.config.max_duration_s) * 100.0), 1)
                if sess.config.max_duration_s > 0
                else 0.0
            )
            prov = "SIMULATED" if sess.step_count > 0 else ("USER_DEFINED" if grid else "UNAVAILABLE")
            return FireStateResponse(
                scenario_id=scenario_id,
                mode=sess.config.mode,
                model_status=sess.model_status,
                sim_time_s=sess.sim_time_s,
                max_duration_s=sess.config.max_duration_s,
                time_step_s=sess.config.time_step_s,
                step_count=sess.step_count,
                progress_pct=pct,
                ignition_points=list(sess.ignition_points),
                active_burning_cells=burning,
                burned_cells=burned,
                unburned_eligible_cells=unburned,
                unburnable_cells=unburnable,
                nodata_cells=nodata,
                fire_front_cells=front_c,
                affected_area_km2=area_km2,
                burned_area_km2=burned_km2,
                spread_direction_deg=sess.spread_direction_deg,
                fuel_exhausted=sess.fuel_exhausted,
                wind=sess.wind,
                fuel_moisture_pct=sess.config.fuel_moisture_pct,
                heat_peak_index=round(peak_h, 2),
                heat_exposed_cells=heat_exp,
                provenance=prov,
                updated_at=sess.updated_at,
            )

    def get_spread(self, scenario_id: str, *, max_cells: int = 1200) -> FireSpreadResponse:
        self._ensure_fire_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            grid = sess.grid
            wind = sess.wind or self._default_wind(sess.config)
            if grid is None:
                return FireSpreadResponse(
                    scenario_id=scenario_id,
                    mode=sess.config.mode,
                    model_status=sess.model_status,
                    wind_to_deg=wind.wind_to_deg,
                    wind_speed_kmh=wind.wind_speed_kmh,
                    provenance="UNAVAILABLE",
                )
            front_set = set(find_fire_front_indices(grid, sess.states))
            cells: list[FireSpreadCell] = []
            front_cells: list[FireSpreadCell] = []
            # Priority order: BURNING, BURNED, UNBURNABLE barriers (water/road) capped cleanly
            for idx, st in enumerate(sess.states):
                if st == STATE_UNBURNED or st == STATE_NODATA:
                    continue
                if st == STATE_UNBURNABLE and grid.fuel_class[idx] not in ("non_fuel_water", "non_fuel_road"):
                    continue
                r, c = divmod(idx, grid.cols)
                s, w, n, e = grid.cell_bounds(r, c)
                item = FireSpreadCell(
                    row=r,
                    col=c,
                    south=round(s, 6),
                    west=round(w, 6),
                    north=round(n, 6),
                    east=round(e, 6),
                    state=STATE_TO_LABEL[st],  # type: ignore[arg-type]
                    fuel_class=grid.fuel_class[idx],
                    fuel_provenance=grid.fuel_provenance[idx],
                    burn_elapsed_s=round(sess.burn_elapsed_s[idx], 1),
                    is_front=idx in front_set,
                )
                if item.is_front:
                    front_cells.append(item)
                cells.append(item)
            # Prioritize burning/burned over barriers when truncating
            order = {"BURNING": 0, "BURNED": 1, "UNBURNABLE": 2}
            cells.sort(key=lambda x: order.get(x.state, 9))
            total = len(cells)
            cap = max(1, min(2500, max_cells))
            capped = cells[:cap]
            return FireSpreadResponse(
                scenario_id=scenario_id,
                mode=sess.config.mode,
                model_status=sess.model_status,
                truncated=total > len(capped),
                total_reported_cells=total,
                returned_cells=len(capped),
                cells=capped,
                front_cells=front_cells[:400],
                series=list(sess.series),
                spread_direction_deg=sess.spread_direction_deg,
                wind_to_deg=wind.wind_to_deg,
                wind_speed_kmh=wind.wind_speed_kmh,
                provenance="SIMULATED" if sess.step_count > 0 else "USER_DEFINED",
            )

    def get_heat(self, scenario_id: str, *, max_cells: int = 1200) -> FireHeatResponse:
        self._ensure_fire_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            grid = sess.grid
            wind = sess.wind or self._default_wind(sess.config)
            if grid is None:
                return FireHeatResponse(scenario_id=scenario_id, mode=sess.config.mode, provenance="UNAVAILABLE")
            cells: list[FireHeatCell] = []
            for idx, val in enumerate(sess.heat_indices):
                if val < 15.0:
                    continue
                r, c = divmod(idx, grid.cols)
                s, w, n, e = grid.cell_bounds(r, c)
                d = sess.min_dist_grid_m[idx]
                cells.append(
                    FireHeatCell(
                        row=r,
                        col=c,
                        south=round(s, 6),
                        west=round(w, 6),
                        north=round(n, 6),
                        east=round(e, 6),
                        heat_index=round(val, 2),
                        category=classify_heat_index(val),
                        exposure_duration_s=round(sess.exposure_duration_s[idx], 1),
                        distance_to_fire_m=round(d, 1) if math.isfinite(d) else 0.0,
                    )
                )
            cells.sort(key=lambda x: x.heat_index, reverse=True)
            total = len(cells)
            peak = cells[0].heat_index if cells else 0.0
            mean_exp = round(sum(c.heat_index for c in cells) / total, 2) if total else 0.0
            cap = max(1, min(2500, max_cells))
            capped = cells[:cap]
            return FireHeatResponse(
                scenario_id=scenario_id,
                mode=sess.config.mode,
                peak_index=peak,
                mean_exposed_index=mean_exp,
                exposed_cells=total,
                returned_cells=len(capped),
                truncated=total > len(capped),
                cells=capped,
                legend=list(FIRE_HEAT_LEGEND),
                wind_stretch_applied=wind.wind_speed_kmh > 0 and sess.config.heat_wind_stretch > 0,
                provenance="SIMULATED" if sess.step_count > 0 or sess.ignition_indices else "UNAVAILABLE",
            )

    def get_diagnostics(self, scenario_id: str) -> FireDiagnosticsResponse:
        self._ensure_fire_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            wind = sess.wind or self._default_wind(sess.config)
            assumptions = [
                f"Mode: {sess.config.mode} (base p={sess.config.base_spread_prob}/60s, burn duration={sess.config.burn_duration_s}s).",
                f"Fuel moisture assumption: {sess.config.fuel_moisture_pct}% (USER_DEFINED — not sensor-measured).",
                f"Wind: {wind.wind_speed_kmh} km/h from {wind.wind_from_deg}° toward {wind.wind_to_deg}° ({wind.source_type}).",
                f"Urban fuel assumption: {'ENABLED' if sess.config.assume_urban_fuel else 'DISABLED'}; unmapped vegetation assumption: {'ENABLED' if sess.config.assume_vegetation_fuel else 'DISABLED'}.",
                "Heat output is a dimensionless relative index (0–100), NOT physical temperature (°C) or heat flux (kW/m²).",
            ]
            prov_sum = {
                "fuel_grid": "DERIVED" if (sess.grid_meta and (sess.grid_meta.vegetation_cells or sess.grid_meta.water_barrier_cells)) else "USER_DEFINED",
                "fuel_moisture": "USER_DEFINED",
                "wind": wind.provenance,
                "spread_outputs": "SIMULATED" if sess.step_count > 0 else "UNAVAILABLE",
                "heat_index": "SIMULATED" if sess.heat_indices else "UNAVAILABLE",
                "building_materials": "UNAVAILABLE",
            }
            return FireDiagnosticsResponse(
                scenario_id=scenario_id,
                mode=sess.config.mode,
                model_version=FIRE_MODEL_VERSION,
                model_status=sess.model_status,
                config=sess.config,
                grid=sess.grid_meta,
                wind=wind,
                computation_ms=sess.computation_ms,
                missing_inputs=list(sess.missing_inputs),
                assumptions=assumptions,
                limitations=list(_STATIC_LIMITATIONS),
                warnings=list(sess.warnings),
                events=list(sess.events)[-60:],
                provenance_summary=prov_sum,
                updated_at=sess.updated_at,
            )

    def cleanup_scenario(self, scenario_id: str) -> None:
        with self._lock:
            self._sessions.pop(scenario_id, None)


_GLOBAL_FIRE_SERVICE: FireScreeningService | None = None
_FIRE_LOCK = threading.Lock()


def get_fire_service(settings: Settings, manager: DisasterScenarioManager) -> FireScreeningService:
    global _GLOBAL_FIRE_SERVICE
    with _FIRE_LOCK:
        if _GLOBAL_FIRE_SERVICE is None:
            _GLOBAL_FIRE_SERVICE = FireScreeningService(settings, manager)
        return _GLOBAL_FIRE_SERVICE
