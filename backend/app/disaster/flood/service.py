"""Orchestrating service for Step 6.2 Flood & Water Inundation Screening."""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.core.config import Settings
from app.disaster.flood.exposure import compute_exposure
from app.disaster.flood.hydrology import (
    TerrainGrid,
    classify_depth,
    compute_water_level_depths,
    sample_flow_vectors,
    step_pluvial_depths_tracked,
)
from app.disaster.flood.schemas import (
    FLOOD_DEPTH_LEGEND,
    FLOOD_MODEL_DISCLAIMER,
    FLOOD_MODEL_VERSION,
    FloodDiagnosticsResponse,
    FloodExposureRequest,
    FloodExposureSummary,
    FloodExtentCell,
    FloodExtentResponse,
    FloodFlowResponse,
    FloodModelStatus,
    FloodRainfallInput,
    FloodScenarioConfig,
    FloodStateResponse,
    FloodTerrainDiagnostics,
    FloodWaterBalance,
)
from app.disaster.flood.terrain import TerrariumDEMFetcher
from app.disaster.manager import DisasterScenarioManager, ScenarioNotFoundError
from app.environment.providers.open_meteo import OpenMeteoClient
from app.geography.cache import LocalTTLCache


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


_STATIC_LIMITATIONS = [
    "Does NOT model storm drains, sewer networks, underground drainage, culverts, or hydraulic structures.",
    "Does NOT model river channel hydrodynamics, levee breaches, wave action, or 2D water momentum.",
    "Does NOT account for building-scale flow obstructions or street-curb micro-topography.",
    "AWS Terrarium DEM (~29–38 m/pixel) is a coarse regional elevation model, not survey-grade LiDAR.",
    "Results indicate screening-level low-lying accumulation zones — NOT verified street-level flood depths.",
]


def _fit_extent(cells: list[FloodExtentCell], limit: int) -> tuple[list[FloodExtentCell], int]:
    """Cover every wet cell with at most `limit` rectangles. Display only; depths are not recomputed.

    Under the limit cells are returned as they are. Otherwise neighbouring blocks of one depth
    category are joined along each row, with the smallest block size that fits. Block size 1
    keeps the exact footprint; larger blocks may cover some dry ground inside a block.
    """
    if len(cells) <= limit:
        return list(cells), 1
    block = 1
    while True:
        groups: dict[tuple[int, int], list[FloodExtentCell]] = {}
        for c in cells:
            groups.setdefault((c.row // block, c.col // block), []).append(c)
        runs: list[list[FloodExtentCell]] = []
        previous = None
        for key in sorted(groups):
            group = groups[key]
            category = classify_depth(sum(c.depth_m for c in group) / len(group))
            if previous == (key[0], key[1] - 1, category):
                runs[-1].extend(group)
            else:
                if len(runs) > limit:
                    break
                runs.append(list(group))
            previous = (key[0], key[1], category)
        else:
            if len(runs) <= limit:
                return [_join(run) for run in runs], block
        block += 1


def _join(run: list[FloodExtentCell]) -> FloodExtentCell:
    depth = sum(c.depth_m for c in run) / len(run)
    return run[0].model_copy(update={
        "south": min(c.south for c in run), "west": min(c.west for c in run),
        "north": max(c.north for c in run), "east": max(c.east for c in run),
        "depth_m": round(depth, 3), "category": classify_depth(depth), "cell_count": len(run),
        "elevation_m": round(sum(c.elevation_m for c in run) / len(run), 2),
    })


@dataclass
class _FloodSession:
    scenario_id: str
    config: FloodScenarioConfig
    model_status: FloodModelStatus = "READY"
    grid: TerrainGrid | None = None
    terrain_diag: FloodTerrainDiagnostics | None = None
    rainfall: FloodRainfallInput | None = None
    depths: list[float] = field(default_factory=list)
    sim_time_s: float = 0.0
    step_count: int = 0
    computation_ms: float = 0.0
    last_exposure: FloodExposureSummary | None = None
    warnings: list[str] = field(default_factory=list)
    initial_volume_m3: float = 0.0
    cum_rain_depth_m: float = 0.0
    cum_rain_vol_m3: float = 0.0
    cum_infil_depth_m: float = 0.0
    cum_infil_vol_m3: float = 0.0
    cum_outflow_vol_m3: float = 0.0
    cum_clamped_vol_m3: float = 0.0
    updated_at: str = field(default_factory=_now_iso)


class FloodScreeningService:
    """Thread-safe CPU-first flood screening coordinator tied to Step 6.1 scenario IDs."""

    def __init__(
        self,
        settings: Settings,
        manager: DisasterScenarioManager,
        *,
        dem_fetcher: TerrariumDEMFetcher | None = None,
        open_meteo: OpenMeteoClient | None = None,
    ) -> None:
        self._settings = settings
        self._manager = manager
        self._dem = dem_fetcher or TerrariumDEMFetcher(cache_dir=settings.geo_cache_dir)
        self._open_meteo = open_meteo or OpenMeteoClient(
            weather_url=settings.open_meteo_weather_url,
            aq_url=settings.open_meteo_aq_url,
            timeout_seconds=settings.env_timeout_seconds,
            weather_cache=LocalTTLCache(f"{settings.geo_cache_dir}/env", ttl_seconds=settings.env_weather_cache_ttl_seconds),
            aq_cache=LocalTTLCache(f"{settings.geo_cache_dir}/env", ttl_seconds=settings.env_aq_cache_ttl_seconds),
        )
        self._sessions: dict[str, _FloodSession] = {}
        self._lock = threading.RLock()

    def _ensure_flood_scenario(self, scenario_id: str):
        rec = self._manager.get_scenario(scenario_id)
        if rec.scenario_type != "FLOOD":
            raise ValueError(f"Scenario '{scenario_id}' is type '{rec.scenario_type}', not 'FLOOD'.")
        return rec

    def _get_or_create_session(self, scenario_id: str) -> _FloodSession:
        self._ensure_flood_scenario(scenario_id)
        with self._lock:
            sess = self._sessions.get(scenario_id)
            if sess is None:
                cfg = FloodScenarioConfig()
                sess = _FloodSession(
                    scenario_id=scenario_id,
                    config=cfg,
                    rainfall=FloodRainfallInput(
                        intensity_mm_hr=cfg.rainfall_intensity_mm_hr,
                        duration_min=cfg.rainfall_duration_min,
                        source_type="user_defined",
                        source_label="Default USER_DEFINED scenario rainfall assumption",
                        provenance="estimated",
                    ),
                )
                self._sessions[scenario_id] = sess
            return sess

    def configure(self, scenario_id: str, config: FloodScenarioConfig) -> FloodDiagnosticsResponse:
        rec = self._ensure_flood_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            sess.config = config
            sess.sim_time_s = 0.0
            sess.step_count = 0
            sess.last_exposure = None
            if sess.grid is not None:
                sess.depths = [config.initial_water_depth_m if h is not None else 0.0 for h in sess.grid.elevations]
                valid_c = sum(1 for h in sess.grid.elevations if h is not None)
                sess.initial_volume_m3 = valid_c * config.initial_water_depth_m * sess.grid.cell_area_m2
                sess.model_status = "READY"
            sess.cum_rain_depth_m = 0.0
            sess.cum_rain_vol_m3 = 0.0
            sess.cum_infil_depth_m = 0.0
            sess.cum_infil_vol_m3 = 0.0
            sess.cum_outflow_vol_m3 = 0.0
            sess.cum_clamped_vol_m3 = 0.0
            sess.rainfall = FloodRainfallInput(
                intensity_mm_hr=config.rainfall_intensity_mm_hr,
                duration_min=config.rainfall_duration_min,
                source_type="user_defined",
                source_label="USER_DEFINED hypothetical rainfall assumption",
                provenance="estimated",
            )
            sess.updated_at = _now_iso()
            sess.warnings = [
                FLOOD_MODEL_DISCLAIMER,
                f"Scenario '{rec.name}' configured for {config.flood_type} mode (dt={config.time_step_s}s, res={config.grid_resolution_m}m).",
            ]
        return self.get_diagnostics(scenario_id)

    async def prepare_terrain(self, scenario_id: str) -> FloodDiagnosticsResponse:
        rec = self._ensure_flood_scenario(scenario_id)
        sess = self._get_or_create_session(scenario_id)
        t0 = time.perf_counter()
        grid, diag = await self._dem.build_grid(
            rec.bbox,
            target_res_m=sess.config.grid_resolution_m,
            max_cells=sess.config.max_cells,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        # Optional live Open-Meteo precipitation lookup (kept honestly labeled forecast/estimated)
        rainfall = sess.rainfall
        if sess.config.use_live_rainfall and sess.config.flood_type == "PLUVIAL":
            w = await self._open_meteo.fetch_weather(
                rec.center_lat, rec.center_lon, location_name=rec.location_name
            )
            if w.available:
                cur_p = next((o for o in w.current if o.parameter == "precipitation"), None)
                fc_pts = [pt for pt in w.hourly if pt.is_forecast][:3]
                fc_mm = sum(pt.precipitation_mm or 0.0 for pt in fc_pts)
                if cur_p and cur_p.value is not None and cur_p.value > 0:
                    rainfall = FloodRainfallInput(
                        intensity_mm_hr=cur_p.value,
                        duration_min=sess.config.rainfall_duration_min,
                        source_type="open_meteo_observed",
                        source_label="Open-Meteo NWP model precipitation (NOT a physical rain gauge)",
                        timestamp=w.observation_time,
                        is_forecast=False,
                        provenance="estimated",
                    )
                else:
                    # Report upcoming 3h mean forecast intensity honestly without faking observed rain
                    intensity = round(fc_mm / 3.0, 2) if fc_pts else 0.0
                    rainfall = FloodRainfallInput(
                        intensity_mm_hr=intensity,
                        duration_min=180.0 if fc_pts else 0.0,
                        source_type="open_meteo_forecast",
                        source_label="Open-Meteo 3-hour forecast mean precipitation (forecast, NOT observed)",
                        timestamp=w.observation_time,
                        is_forecast=True,
                        provenance="estimated",
                    )
            else:
                rainfall = FloodRainfallInput(
                    intensity_mm_hr=sess.config.rainfall_intensity_mm_hr,
                    duration_min=sess.config.rainfall_duration_min,
                    source_type="user_defined",
                    source_label="Open-Meteo unavailable — retained USER_DEFINED rainfall assumption",
                    provenance="estimated",
                )

        with self._lock:
            sess.grid = grid
            sess.terrain_diag = diag
            sess.rainfall = rainfall
            sess.sim_time_s = 0.0
            sess.step_count = 0
            sess.computation_ms = elapsed_ms
            sess.last_exposure = None
            if diag.valid_cells == 0:
                sess.depths = []
                sess.model_status = "DATA UNAVAILABLE"
                sess.warnings = [*diag.warnings, "No valid DEM elevation cells available — cannot execute flood screening."]
            else:
                sess.depths = [
                    sess.config.initial_water_depth_m if h is not None else 0.0
                    for h in grid.elevations
                ]
                sess.initial_volume_m3 = diag.valid_cells * sess.config.initial_water_depth_m * grid.cell_area_m2
                sess.model_status = "READY"
                sess.warnings = list(diag.warnings)
            sess.cum_rain_depth_m = 0.0
            sess.cum_rain_vol_m3 = 0.0
            sess.cum_infil_depth_m = 0.0
            sess.cum_infil_vol_m3 = 0.0
            sess.cum_outflow_vol_m3 = 0.0
            sess.cum_clamped_vol_m3 = 0.0
            sess.updated_at = _now_iso()
        return self.get_diagnostics(scenario_id)

    async def step_once(self, scenario_id: str) -> FloodStateResponse:
        sess = self._get_or_create_session(scenario_id)
        if sess.grid is None or sess.terrain_diag is None or sess.terrain_diag.valid_cells == 0:
            raise RuntimeError("Terrain not prepared or DEM data unavailable. Run prepare-terrain first.")

        def _compute_step():
            t0 = time.perf_counter()
            if sess.config.flood_type == "WATER_LEVEL":
                assert sess.config.water_level_m is not None
                new_depths = compute_water_level_depths(sess.grid, sess.config.water_level_m)
                next_t = min(sess.config.max_duration_s, sess.sim_time_s + sess.config.time_step_s)
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                return new_depths, next_t, ms, None
            rain_mm_hr = (
                sess.rainfall.intensity_mm_hr
                if sess.rainfall is not None
                else sess.config.rainfall_intensity_mm_hr
            )
            rain_dur_min = (
                sess.rainfall.duration_min
                if sess.rainfall is not None
                else sess.config.rainfall_duration_min
            )
            dt_eff = min(sess.config.time_step_s, max(0.0, sess.config.max_duration_s - sess.sim_time_s))
            delta = step_pluvial_depths_tracked(
                sess.grid,
                sess.depths,
                sim_time_s=sess.sim_time_s,
                time_step_s=dt_eff,
                rainfall_intensity_mm_hr=rain_mm_hr,
                rainfall_duration_min=rain_dur_min,
                infiltration_mm_hr=sess.config.infiltration_mm_hr,
            )
            next_t = min(sess.config.max_duration_s, sess.sim_time_s + dt_eff)
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return delta.depths, next_t, ms, delta

        new_depths, next_t, ms, delta = await asyncio.to_thread(_compute_step)
        with self._lock:
            sess.depths = new_depths
            if delta is not None:
                sess.cum_rain_depth_m += delta.rain_depth_m
                sess.cum_rain_vol_m3 += delta.rain_volume_m3
                sess.cum_infil_depth_m += delta.infiltration_depth_m
                sess.cum_infil_vol_m3 += delta.infiltration_volume_m3
                sess.cum_outflow_vol_m3 += delta.boundary_outflow_m3
                sess.cum_clamped_vol_m3 += delta.clamped_overflow_m3
            sess.sim_time_s = round(next_t, 4)
            sess.step_count += 1
            sess.computation_ms = ms
            sess.last_exposure = None
            sess.model_status = "COMPLETED" if sess.sim_time_s >= sess.config.max_duration_s else "PAUSED"
            sess.updated_at = _now_iso()
        return self.get_state(scenario_id)

    async def run_screening(self, scenario_id: str, *, max_steps: int = 30) -> FloodStateResponse:
        sess = self._get_or_create_session(scenario_id)
        if sess.grid is None or sess.terrain_diag is None or sess.terrain_diag.valid_cells == 0:
            raise RuntimeError("Terrain not prepared or DEM data unavailable. Run prepare-terrain first.")

        safe_steps = max(1, min(120, max_steps))
        with self._lock:
            sess.model_status = "RUNNING"

        def _compute_run():
            t0 = time.perf_counter()
            depths = list(sess.depths)
            sim_t = sess.sim_time_s
            steps = sess.step_count
            d_rain_d = d_rain_v = d_inf_d = d_inf_v = d_out_v = d_clp_v = 0.0
            if sess.config.flood_type == "WATER_LEVEL":
                assert sess.config.water_level_m is not None
                depths = compute_water_level_depths(sess.grid, sess.config.water_level_m)
                sim_t = sess.config.max_duration_s
                steps += 1
            else:
                rain_mm_hr = sess.rainfall.intensity_mm_hr if sess.rainfall else sess.config.rainfall_intensity_mm_hr
                rain_dur_min = sess.rainfall.duration_min if sess.rainfall else sess.config.rainfall_duration_min
                for _ in range(safe_steps):
                    if sim_t >= sess.config.max_duration_s:
                        break
                    dt_eff = min(sess.config.time_step_s, max(0.0, sess.config.max_duration_s - sim_t))
                    delta = step_pluvial_depths_tracked(
                        sess.grid,
                        depths,
                        sim_time_s=sim_t,
                        time_step_s=dt_eff,
                        rainfall_intensity_mm_hr=rain_mm_hr,
                        rainfall_duration_min=rain_dur_min,
                        infiltration_mm_hr=sess.config.infiltration_mm_hr,
                    )
                    depths = delta.depths
                    d_rain_d += delta.rain_depth_m
                    d_rain_v += delta.rain_volume_m3
                    d_inf_d += delta.infiltration_depth_m
                    d_inf_v += delta.infiltration_volume_m3
                    d_out_v += delta.boundary_outflow_m3
                    d_clp_v += delta.clamped_overflow_m3
                    sim_t = min(sess.config.max_duration_s, sim_t + dt_eff)
                    steps += 1
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return depths, sim_t, steps, ms, (d_rain_d, d_rain_v, d_inf_d, d_inf_v, d_out_v, d_clp_v)

        depths, sim_t, steps, ms, acc = await asyncio.to_thread(_compute_run)
        with self._lock:
            sess.depths = depths
            sess.cum_rain_depth_m += acc[0]
            sess.cum_rain_vol_m3 += acc[1]
            sess.cum_infil_depth_m += acc[2]
            sess.cum_infil_vol_m3 += acc[3]
            sess.cum_outflow_vol_m3 += acc[4]
            sess.cum_clamped_vol_m3 += acc[5]
            sess.sim_time_s = round(sim_t, 4)
            sess.step_count = steps
            sess.computation_ms = ms
            sess.last_exposure = None
            sess.model_status = "COMPLETED" if sim_t >= sess.config.max_duration_s else "PAUSED"
            sess.updated_at = _now_iso()
        return self.get_state(scenario_id)

    def reset_flood(self, scenario_id: str) -> FloodStateResponse:
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            if sess.grid is not None:
                sess.depths = [sess.config.initial_water_depth_m if h is not None else 0.0 for h in sess.grid.elevations]
                valid_c = sum(1 for h in sess.grid.elevations if h is not None)
                sess.initial_volume_m3 = valid_c * sess.config.initial_water_depth_m * sess.grid.cell_area_m2
                sess.model_status = "READY"
            else:
                sess.depths = []
                sess.initial_volume_m3 = 0.0
                sess.model_status = "DATA UNAVAILABLE"
            sess.cum_rain_depth_m = 0.0
            sess.cum_rain_vol_m3 = 0.0
            sess.cum_infil_depth_m = 0.0
            sess.cum_infil_vol_m3 = 0.0
            sess.cum_outflow_vol_m3 = 0.0
            sess.cum_clamped_vol_m3 = 0.0
            sess.sim_time_s = 0.0
            sess.step_count = 0
            sess.last_exposure = None
            sess.updated_at = _now_iso()
        return self.get_state(scenario_id)

    def cleanup_scenario(self, scenario_id: str) -> None:
        with self._lock:
            self._sessions.pop(scenario_id, None)

    def get_state(self, scenario_id: str) -> FloodStateResponse:
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            thresh = 0.05
            cell_area_m2 = sess.grid.cell_area_m2 if sess.grid else 0.0
            valid_count = (
                sum(1 for h in sess.grid.elevations if h is not None) if sess.grid else 0
            )
            inundated = [d for d in sess.depths if d >= thresh]
            inundated_area_m2 = len(inundated) * cell_area_m2
            area_km2 = inundated_area_m2 / 1_000_000.0

            # Exact volume-area-mean reconciliation in full float64 precision over the SAME threshold (>= 0.05 m).
            inundated_vol_m3 = sum(d * cell_area_m2 for d in inundated)
            total_dom_vol_m3 = sum(d * cell_area_m2 for d in sess.depths if d > 0.0)
            sub_thresh_vol_m3 = max(0.0, total_dom_vol_m3 - inundated_vol_m3)
            mean_inund_m = (
                inundated_vol_m3 / inundated_area_m2
                if inundated_area_m2 > 0.0
                else (0.0 if sess.grid else None)
            )
            mean_dom_m = (
                total_dom_vol_m3 / (valid_count * cell_area_m2)
                if valid_count > 0 and cell_area_m2 > 0.0
                else None
            )

            residual_m3 = (
                (sess.initial_volume_m3 + sess.cum_rain_vol_m3)
                - (
                    sess.cum_infil_vol_m3
                    + sess.cum_outflow_vol_m3
                    + sess.cum_clamped_vol_m3
                    + total_dom_vol_m3
                )
                if sess.config.flood_type == "PLUVIAL" and sess.grid is not None
                else 0.0
            )
            wb = FloodWaterBalance(
                inundation_threshold_m=thresh,
                initial_volume_m3=round(sess.initial_volume_m3, 6),
                cumulative_rainfall_depth_mm=round(sess.cum_rain_depth_m * 1000.0, 6),
                rainfall_input_volume_m3=round(sess.cum_rain_vol_m3, 6),
                cumulative_infiltration_depth_mm=round(sess.cum_infil_depth_m * 1000.0, 6),
                infiltration_loss_volume_m3=round(sess.cum_infil_vol_m3, 6),
                boundary_outflow_volume_m3=round(sess.cum_outflow_vol_m3, 6),
                retained_total_volume_m3=round(total_dom_vol_m3, 6),
                inundated_volume_m3=round(inundated_vol_m3, 6),
                sub_threshold_volume_m3=round(sub_thresh_vol_m3, 6),
                clamped_overflow_volume_m3=round(sess.cum_clamped_vol_m3, 6),
                mass_balance_residual_m3=round(residual_m3, 8),
            )

            cov = sess.terrain_diag.coverage_pct if sess.terrain_diag else 0.0
            pct = (
                round(min(100.0, (sess.sim_time_s / sess.config.max_duration_s) * 100.0), 1)
                if sess.config.max_duration_s > 0
                else 0.0
            )
            return FloodStateResponse(
                scenario_id=scenario_id,
                model_status=sess.model_status,
                flood_type=sess.config.flood_type,
                sim_time_s=sess.sim_time_s,
                max_duration_s=sess.config.max_duration_s,
                time_step_s=sess.config.time_step_s,
                step_count=sess.step_count,
                progress_pct=pct,
                inundation_threshold_m=thresh,
                inundated_cells=len(inundated),
                inundated_area_km2=area_km2,
                max_depth_m=round(max(inundated), 6) if inundated else (0.0 if sess.grid else None),
                mean_depth_m=mean_inund_m,
                mean_depth_valid_domain_m=mean_dom_m,
                total_volume_m3=round(inundated_vol_m3, 6),
                total_domain_water_volume_m3=round(total_dom_vol_m3, 6),
                water_balance=wb,
                terrain_coverage_pct=cov,
                missing_data_pct=round(max(0.0, 100.0 - cov), 1),
                terrain_resolution_m=sess.terrain_diag.grid_resolution_m if sess.terrain_diag else None,
                rainfall=sess.rainfall,
                water_level_m=sess.config.water_level_m if sess.config.flood_type == "WATER_LEVEL" else None,
                water_level_datum=sess.config.water_level_datum if sess.config.flood_type == "WATER_LEVEL" else None,
                legend=list(FLOOD_DEPTH_LEGEND),
                provenance="simulated" if sess.step_count > 0 else ("estimated" if sess.grid else "unavailable"),
                updated_at=sess.updated_at,
            )

    def get_extent(self, scenario_id: str, *, max_cells: int = 1200) -> FloodExtentResponse:
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            if sess.grid is None:
                return FloodExtentResponse(
                    scenario_id=scenario_id,
                    total_inundated_cells=0,
                    returned_cells=0,
                    cells=[],
                    provenance="unavailable",
                )
            grid = sess.grid
            cells: list[FloodExtentCell] = []
            for r in range(grid.rows):
                for c in range(grid.cols):
                    idx = r * grid.cols + c
                    h = grid.elevations[idx]
                    d = sess.depths[idx]
                    if h is None or d < 0.05:
                        continue
                    s, w, n, e = grid.cell_bounds(r, c)
                    cells.append(
                        FloodExtentCell(
                            row=r,
                            col=c,
                            south=round(s, 6),
                            west=round(w, 6),
                            north=round(n, 6),
                            east=round(e, 6),
                            elevation_m=round(h, 2),
                            depth_m=round(d, 3),
                            category=classify_depth(d),
                            flow_accumulation=grid.flow_acc[idx],
                        )
                    )
            total = len(cells)
            depths = [c.depth_m for c in cells]
            capped, block = _fit_extent(cells, max(1, min(2500, max_cells)))
            capped.sort(key=lambda item: item.depth_m, reverse=True)
            represented = sum(c.cell_count for c in capped)
            return FloodExtentResponse(
                scenario_id=scenario_id,
                truncated=represented < total,
                simplified=len(capped) < total,
                block_size=block,
                represented_cells=represented,
                min_depth_m=min(depths) if depths else None,
                max_depth_m=max(depths) if depths else None,
                total_inundated_cells=total,
                returned_cells=len(capped),
                cells=capped,
                provenance="simulated",
            )

    def get_flow(self, scenario_id: str, *, max_vectors: int = 240) -> FloodFlowResponse:
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            if sess.grid is None:
                return FloodFlowResponse(
                    scenario_id=scenario_id,
                    returned_vectors=0,
                    vectors=[],
                    provenance="unavailable",
                )
            vectors = sample_flow_vectors(sess.grid, max_vectors=max(10, min(500, max_vectors)))
            return FloodFlowResponse(
                scenario_id=scenario_id,
                returned_vectors=len(vectors),
                vectors=vectors,
                provenance="derived",
            )

    def evaluate_exposure(
        self, scenario_id: str, req: FloodExposureRequest
    ) -> FloodExposureSummary:
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            if sess.grid is None:
                return FloodExposureSummary(
                    scenario_id=scenario_id,
                    total_buildings_checked=0,
                    exposed_buildings_count=0,
                    total_roads_checked=0,
                    exposed_roads_count=0,
                    note="Terrain not prepared — exposure unavailable.",
                    provenance="unavailable",
                )
            summary = compute_exposure(
                scenario_id,
                sess.grid,
                sess.depths,
                buildings=req.buildings,
                roads=req.roads,
            )
            sess.last_exposure = summary
            return summary

    def get_last_exposure(self, scenario_id: str) -> FloodExposureSummary:
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            if sess.last_exposure is not None:
                return sess.last_exposure
            return FloodExposureSummary(
                scenario_id=scenario_id,
                total_buildings_checked=0,
                exposed_buildings_count=0,
                total_roads_checked=0,
                exposed_roads_count=0,
                note="No building/road features submitted yet for exposure screening.",
                provenance="unavailable",
            )

    def get_diagnostics(self, scenario_id: str) -> FloodDiagnosticsResponse:
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            missing = ["Storm drainage / sewer network", "River gauge measurements", "High-resolution LiDAR DEM (<5 m)"]
            if sess.terrain_diag is None or sess.terrain_diag.valid_cells == 0:
                missing.insert(0, "Prepared DEM terrain grid")
            return FloodDiagnosticsResponse(
                scenario_id=scenario_id,
                model_version=FLOOD_MODEL_VERSION,
                disclaimer=FLOOD_MODEL_DISCLAIMER,
                model_status=sess.model_status,
                flood_type=sess.config.flood_type,
                terrain=sess.terrain_diag,
                rainfall=sess.rainfall,
                water_level_m=sess.config.water_level_m if sess.config.flood_type == "WATER_LEVEL" else None,
                water_level_source=sess.config.water_level_source if sess.config.flood_type == "WATER_LEVEL" else None,
                water_level_datum=sess.config.water_level_datum if sess.config.flood_type == "WATER_LEVEL" else None,
                computation_ms=sess.computation_ms,
                missing_inputs=missing,
                assumptions=[
                    "Constant simplified infiltration loss (mm/h) across all terrain cells.",
                    "D8 steepest-descent surface routing without dynamic wave momentum.",
                    "Terrarium z=12 DEM (~29–38 m/px) approximates bare-earth/surface elevation.",
                ],
                limitations=list(_STATIC_LIMITATIONS),
                warnings=list(sess.warnings),
            )


_GLOBAL_FLOOD_SERVICE: FloodScreeningService | None = None
_FLOOD_LOCK = threading.Lock()


def get_flood_service(settings: Settings, manager: DisasterScenarioManager) -> FloodScreeningService:
    global _GLOBAL_FLOOD_SERVICE
    with _FLOOD_LOCK:
        if _GLOBAL_FLOOD_SERVICE is None:
            _GLOBAL_FLOOD_SERVICE = FloodScreeningService(settings, manager)
        return _GLOBAL_FLOOD_SERVICE
