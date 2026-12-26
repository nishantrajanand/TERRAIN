"""Thread-safe orchestrating service for Step 6.4 Earthquake Screening.

CPU-first, bounded grids, deterministic outputs, honest provenance & DATA UNAVAILABLE
for missing geological/fault/soil/Vs30/seismic-design datasets.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.core.config import Settings
from app.disaster.earthquake.geo import EarthquakeGrid, build_earthquake_grid
from app.disaster.earthquake.infrastructure import evaluate_infrastructure
from app.disaster.earthquake.schemas import (
    EARTHQUAKE_MODEL_DISCLAIMER,
    EARTHQUAKE_MODEL_VERSION,
    EarthquakeBuildingInput,
    EarthquakeBuildingsResponse,
    EarthquakeDiagnosticsResponse,
    EarthquakeEventItem,
    EarthquakeGridMeta,
    EarthquakeInfraInput,
    EarthquakeInfrastructureResponse,
    EarthquakeModelStatus,
    EarthquakePrepareRequest,
    EarthquakeProvenanceEntry,
    EarthquakeProvenanceResponse,
    EarthquakeScenarioConfig,
    EarthquakeShakingCell,
    EarthquakeShakingResponse,
    EarthquakeStateResponse,
)
from app.disaster.earthquake.shaking import (
    build_distance_rings,
    compute_shaking_field,
    resolve_attenuation_exponent,
)
from app.disaster.earthquake.vulnerability import evaluate_buildings
from app.disaster.manager import DisasterScenarioManager


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


_STATIC_LIMITATIONS = [
    "Distance-decay relative shaking screening (0–100) — NOT a validated Ground Motion Prediction Equation (GMPE).",
    "Does NOT compute or infer physical PGA, PGV, MMI, or spectral acceleration from magnitude alone.",
    "Geological soil classification (Vs30), basin effects, groundwater depth, and active fault rupture data are UNAVAILABLE.",
    "Does NOT infer liquefaction risk, fault ruptures, or landslide probability from elevation alone.",
    "Does NOT predict building collapse, damage grades, casualties, bridge failure, or road closures.",
]


@dataclass
class _EqSession:
    scenario_id: str
    config: EarthquakeScenarioConfig
    epicentre_lat: float
    epicentre_lon: float
    model_status: EarthquakeModelStatus = "READY"
    grid: EarthquakeGrid | None = None
    grid_meta: EarthquakeGridMeta | None = None
    shaking_cells: list[EarthquakeShakingCell] = field(default_factory=list)
    buildings_result: EarthquakeBuildingsResponse | None = None
    infra_result: EarthquakeInfrastructureResponse | None = None
    cached_buildings: list[EarthquakeBuildingInput] = field(default_factory=list)
    cached_infra: list[EarthquakeInfraInput] = field(default_factory=list)
    sim_time_s: float = 0.0
    step_count: int = 0
    wave_sweep_radius_km: float = 0.0
    computation_ms: float = 0.0
    events: deque[EarthquakeEventItem] = field(default_factory=lambda: deque(maxlen=250))
    next_seq: int = 1
    warnings: list[str] = field(default_factory=list)
    missing_inputs: list[str] = field(default_factory=list)
    updated_at: str = field(default_factory=_now_iso)


class EarthquakeScreeningService:
    """Thread-safe CPU-first earthquake screening coordinator bound to Step 6.1 scenarios."""

    def __init__(self, settings: Settings, manager: DisasterScenarioManager) -> None:
        self._settings = settings
        self._manager = manager
        self._sessions: dict[str, _EqSession] = {}
        self._lock = threading.RLock()

    def _log(self, sess: _EqSession, event_type: str, msg: str, prov: str = "SIMULATED") -> None:
        sess.events.append(
            EarthquakeEventItem(
                seq=sess.next_seq,
                sim_time_s=round(sess.sim_time_s, 2),
                event_type=event_type,
                message=msg,
                provenance=prov,  # type: ignore[arg-type]
            )
        )
        sess.next_seq += 1

    def _ensure_eq_scenario(self, scenario_id: str):
        rec = self._manager.get_scenario(scenario_id)
        if rec.scenario_type != "EARTHQUAKE":
            raise ValueError(f"Scenario '{scenario_id}' is type '{rec.scenario_type}', not 'EARTHQUAKE'.")
        return rec

    def _get_or_create_session(self, scenario_id: str) -> _EqSession:
        rec = self._ensure_eq_scenario(scenario_id)
        with self._lock:
            sess = self._sessions.get(scenario_id)
            if sess is None:
                cfg = EarthquakeScenarioConfig()
                sess = _EqSession(
                    scenario_id=scenario_id,
                    config=cfg,
                    epicentre_lat=rec.center_lat,
                    epicentre_lon=rec.center_lon,
                )
                self._log(sess, "scenario_initialized", f"Initialized earthquake screening (Mw {cfg.magnitude_mw}, depth {cfg.focal_depth_km} km).", "USER_DEFINED")
                self._sessions[scenario_id] = sess
            return sess

    def _recompute_wave_flags(self, sess: _EqSession) -> None:
        r_wave = sess.wave_sweep_radius_km
        for c in sess.shaking_cells:
            c.wave_reached = c.epicentral_distance_km <= r_wave

    def configure(self, scenario_id: str, config: EarthquakeScenarioConfig) -> EarthquakeDiagnosticsResponse:
        rec = self._ensure_eq_scenario(scenario_id)
        lim = self._manager.get_status().resource_limits
        if config.max_cells > lim.max_objects:
            raise ValueError(f"max_cells ({config.max_cells}) exceeds resource limit ({lim.max_objects}).")
        if config.max_duration_s > lim.max_duration_s:
            raise ValueError(f"max_duration_s ({config.max_duration_s}s) exceeds limit ({lim.max_duration_s}s).")
        if config.time_step_s < lim.min_time_step_s or config.time_step_s > lim.max_time_step_s:
            raise ValueError(f"time_step_s ({config.time_step_s}s) outside [{lim.min_time_step_s}, {lim.max_time_step_s}].")

        elat = config.epicentre_lat if config.epicentre_lat is not None else rec.center_lat
        elon = config.epicentre_lon if config.epicentre_lon is not None else rec.center_lon

        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            sess.config = config
            # Results from the previous configuration must not be read as current.
            sess.buildings_result = None
            sess.infra_result = None
            sess.grid = None
            sess.grid_meta = None
            sess.shaking_cells = []
            sess.epicentre_lat = elat
            sess.epicentre_lon = elon
            sess.sim_time_s = 0.0
            sess.step_count = 0
            sess.wave_sweep_radius_km = 0.0
            sess.model_status = "READY"
            sess.warnings = [EARTHQUAKE_MODEL_DISCLAIMER]
            self._log(
                sess,
                "scenario_configured",
                f"Configured Mw {config.magnitude_mw} at ({elat:.4f}, {elon:.4f}), depth={config.focal_depth_km} km, radius={config.analysis_radius_km} km, profile={config.attenuation_profile}.",
                "USER_DEFINED",
            )
            sess.updated_at = _now_iso()
        return self.get_diagnostics(scenario_id)

    def validate(self, scenario_id: str) -> EarthquakeDiagnosticsResponse:
        self._ensure_eq_scenario(scenario_id)
        self._get_or_create_session(scenario_id)
        self._manager.validate_scenario(scenario_id)
        return self.get_diagnostics(scenario_id)

    async def prepare(
        self, scenario_id: str, payload: EarthquakePrepareRequest | None = None
    ) -> EarthquakeDiagnosticsResponse:
        self._ensure_eq_scenario(scenario_id)
        sess = self._get_or_create_session(scenario_id)
        req = payload or EarthquakePrepareRequest()
        t0 = time.perf_counter()

        def _compute():
            exp = resolve_attenuation_exponent(sess.config)
            grid, meta = build_earthquake_grid(
                sess.epicentre_lat,
                sess.epicentre_lon,
                sess.config.analysis_radius_km,
                target_res_m=sess.config.grid_resolution_m,
                max_cells=sess.config.max_cells,
                attenuation_profile=sess.config.attenuation_profile,
                attenuation_exponent=exp,
            )
            cells = compute_shaking_field(grid, sess.config, wave_sweep_radius_km=0.0)
            b_res = evaluate_buildings(
                scenario_id,
                sess.epicentre_lat,
                sess.epicentre_lon,
                sess.config,
                req.buildings,
                submitted_coverage=req.building_coverage,
            )
            i_res = evaluate_infrastructure(
                scenario_id,
                sess.epicentre_lat,
                sess.epicentre_lon,
                sess.config,
                req.infrastructure,
                submitted_layer_coverage=req.infrastructure_coverage,
            )
            return grid, meta, cells, b_res, i_res

        grid, meta, cells, b_res, i_res = await asyncio.to_thread(_compute)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        with self._lock:
            sess.grid = grid
            sess.grid_meta = meta
            sess.shaking_cells = cells
            sess.buildings_result = b_res
            sess.infra_result = i_res
            sess.cached_buildings = list(req.buildings)
            sess.cached_infra = list(req.infrastructure)
            sess.sim_time_s = 0.0
            sess.step_count = 0
            sess.wave_sweep_radius_km = 0.0
            sess.computation_ms = elapsed_ms
            sess.model_status = "READY"
            sess.warnings = [EARTHQUAKE_MODEL_DISCLAIMER]
            if b_res.coverage and b_res.coverage.truncated:
                sess.warnings.append(
                    f"Partial building sample (client-reported eligible): analyzed {b_res.coverage.server_analyzed_count}/{b_res.coverage.eligible_in_radius} "
                    f"({b_res.coverage.coverage_pct:.1f}%, omitted {b_res.coverage.omitted}, method={b_res.coverage.selection_method})."
                )
            if i_res.truncated:
                sess.warnings.append(
                    "Partial infrastructure sample: one or more layers exceeded per-layer processing limits."
                )
            if b_res.server_duplicates_removed > 0 or i_res.server_duplicates_removed > 0:
                sess.warnings.append(
                    f"Backend deduplicated {b_res.server_duplicates_removed} building ID(s) and {i_res.server_duplicates_removed} infrastructure ID(s) in the received payload."
                )
            if (b_res.client_reported_duplicates_removed or 0) > 0 or (i_res.client_reported_duplicates_removed or 0) > 0:
                sess.warnings.append(
                    f"Client reported {b_res.client_reported_duplicates_removed or 0} building and {i_res.client_reported_duplicates_removed or 0} infrastructure duplicate ID(s) removed before submission (not independently verified)."
                )
            sess.missing_inputs = [
                "Geological soil site-class / Vs30 amplification dataset (DATA UNAVAILABLE).",
                "Active fault geometry & rupture mechanism dataset (DATA UNAVAILABLE).",
                "Groundwater & liquefaction susceptibility dataset (DATA UNAVAILABLE).",
                "Verified seismic design code / retrofit records for buildings (DATA UNAVAILABLE).",
            ]
            if not req.buildings:
                sess.missing_inputs.append("No building footprints supplied for exposure screening.")
            if not req.infrastructure:
                sess.missing_inputs.append("No infrastructure features supplied for exposure screening.")
            self._log(
                sess,
                "grid_prepared",
                f"Prepared {meta.rows}×{meta.cols} grid ({meta.cells_within_radius} cells in {meta.analysis_radius_km} km), {b_res.total_checked} buildings & {i_res.total_checked} infra checked.",
                "DERIVED",
            )
            sess.updated_at = _now_iso()
        return self.get_diagnostics(scenario_id)

    async def step_once(self, scenario_id: str) -> EarthquakeStateResponse:
        rec = self._ensure_eq_scenario(scenario_id)
        sess = self._get_or_create_session(scenario_id)
        if rec.status == "stopped":
            raise RuntimeError("Scenario is STOPPED. Validate or reset before stepping.")
        if sess.grid is None:
            raise RuntimeError("Earthquake grid not prepared. Call /earthquake/prepare first.")
        if sess.model_status == "COMPLETED" or sess.sim_time_s >= sess.config.max_duration_s:
            return self.get_state(scenario_id)

        with self._lock:
            dt_eff = min(sess.config.time_step_s, max(0.0, sess.config.max_duration_s - sess.sim_time_s))
            sess.sim_time_s = round(min(sess.config.max_duration_s, sess.sim_time_s + dt_eff), 4)
            sess.step_count += 1
            sess.wave_sweep_radius_km = round(
                min(sess.config.analysis_radius_km, sess.sim_time_s * sess.config.wave_sweep_km_per_s), 3
            )
            self._recompute_wave_flags(sess)
            if sess.sim_time_s >= sess.config.max_duration_s or sess.wave_sweep_radius_km >= sess.config.analysis_radius_km:
                sess.model_status = "COMPLETED"
                self._log(sess, "simulation_completed", f"Screening sweep reached {sess.wave_sweep_radius_km:.2f} km at t={sess.sim_time_s:.1f}s.")
            else:
                sess.model_status = "PAUSED"
                self._log(sess, "wave_sweep_step", f"Illustrative screening sweep radius={sess.wave_sweep_radius_km:.2f} km (t={sess.sim_time_s:.1f}s).")
            sess.updated_at = _now_iso()
        return self.get_state(scenario_id)

    async def run_screening(self, scenario_id: str, *, max_steps: int = 20) -> EarthquakeStateResponse:
        rec = self._ensure_eq_scenario(scenario_id)
        sess = self._get_or_create_session(scenario_id)
        if rec.status == "stopped":
            raise RuntimeError("Scenario is STOPPED. Validate or reset before running.")
        if sess.grid is None:
            raise RuntimeError("Earthquake grid not prepared. Call /earthquake/prepare first.")
        safe_steps = max(1, min(120, max_steps))
        with self._lock:
            sess.model_status = "RUNNING"
        for _ in range(safe_steps):
            if sess.model_status == "COMPLETED" or sess.sim_time_s >= sess.config.max_duration_s:
                break
            await self.step_once(scenario_id)
        return self.get_state(scenario_id)

    def reset_eq(self, scenario_id: str) -> EarthquakeStateResponse:
        self._ensure_eq_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            sess.sim_time_s = 0.0
            sess.step_count = 0
            sess.wave_sweep_radius_km = 0.0
            sess.model_status = "READY"
            self._recompute_wave_flags(sess)
            self._log(sess, "scenario_reset", "Reset earthquake screening clock and sweep radius to 0.", "USER_DEFINED")
            sess.updated_at = _now_iso()
        return self.get_state(scenario_id)

    def get_state(self, scenario_id: str) -> EarthquakeStateResponse:
        self._ensure_eq_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            exp = resolve_attenuation_exponent(sess.config)
            peak = max((c.shaking_index for c in sess.shaking_cells), default=0.0)
            exp_cells = sum(1 for c in sess.shaking_cells if c.shaking_index >= 15.0)
            pct = (
                round(min(100.0, (sess.sim_time_s / sess.config.max_duration_s) * 100.0), 1)
                if sess.config.max_duration_s > 0
                else 0.0
            )
            b = sess.buildings_result
            inf = sess.infra_result
            return EarthquakeStateResponse(
                scenario_id=scenario_id,
                model_status=sess.model_status,
                epicentre_lat=sess.epicentre_lat,
                epicentre_lon=sess.epicentre_lon,
                magnitude_mw=sess.config.magnitude_mw,
                focal_depth_km=sess.config.focal_depth_km,
                analysis_radius_km=sess.config.analysis_radius_km,
                attenuation_profile=sess.config.attenuation_profile,
                attenuation_exponent=exp,
                site_amplification_factor=sess.config.site_amplification_factor,
                reference_pga_g=sess.config.reference_pga_g,
                sim_time_s=sess.sim_time_s,
                max_duration_s=sess.config.max_duration_s,
                time_step_s=sess.config.time_step_s,
                step_count=sess.step_count,
                progress_pct=pct,
                wave_sweep_radius_km=sess.wave_sweep_radius_km,
                peak_shaking_index=round(peak, 2),
                exposed_cells=exp_cells,
                exposed_buildings_count=b.exposed_count if b else 0,
                total_buildings_checked=b.total_checked if b else 0,
                unknown_vulnerability_count=b.unknown_or_insufficient_count if b else 0,
                insufficient_data_count=b.insufficient_data_count if b else 0,
                unknown_vulnerability_only_count=b.unknown_count if b else 0,
                confirmed_indicator_count=b.confirmed_indicator_count if b else 0,
                buildings_truncated=bool(b.coverage.truncated) if (b and b.coverage) else False,
                buildings_coverage_pct=b.coverage.coverage_pct if (b and b.coverage) else 100.0,
                building_duplicates_removed=b.server_duplicates_removed if b else 0,
                building_client_duplicates_removed=b.client_reported_duplicates_removed if b else None,
                exposed_infrastructure_count=inf.exposed_count if inf else 0,
                total_infrastructure_checked=inf.total_checked if inf else 0,
                infrastructure_truncated=inf.truncated if inf else False,
                infra_duplicates_removed=inf.server_duplicates_removed if inf else 0,
                infra_client_duplicates_removed=inf.client_reported_duplicates_removed if inf else None,
                provenance="ESTIMATED" if sess.grid else "UNAVAILABLE",
                updated_at=sess.updated_at,
            )

    def get_shaking(self, scenario_id: str, *, max_cells: int = 1200) -> EarthquakeShakingResponse:
        self._ensure_eq_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            rings = build_distance_rings(sess.epicentre_lat, sess.epicentre_lon, sess.config.analysis_radius_km)
            if sess.grid is None:
                return EarthquakeShakingResponse(
                    scenario_id=scenario_id,
                    epicentre_lat=sess.epicentre_lat,
                    epicentre_lon=sess.epicentre_lon,
                    wave_sweep_radius_km=sess.wave_sweep_radius_km,
                    rings=rings,
                    provenance="UNAVAILABLE",
                )
            visible = [c for c in sess.shaking_cells if c.shaking_index >= 15.0]
            cap = max(1, min(2500, max_cells))
            capped = visible[:cap]
            return EarthquakeShakingResponse(
                scenario_id=scenario_id,
                reference_pga_user_defined=sess.config.reference_pga_g is not None,
                epicentre_lat=sess.epicentre_lat,
                epicentre_lon=sess.epicentre_lon,
                wave_sweep_radius_km=sess.wave_sweep_radius_km,
                peak_index=round(visible[0].shaking_index, 2) if visible else 0.0,
                exposed_cells=len(visible),
                returned_cells=len(capped),
                truncated=len(visible) > len(capped),
                cells=capped,
                rings=rings,
                provenance="USER_DEFINED" if sess.config.reference_pga_g is not None else "ESTIMATED",
            )

    def get_buildings(self, scenario_id: str) -> EarthquakeBuildingsResponse:
        self._ensure_eq_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            if sess.buildings_result is not None:
                return sess.buildings_result
            return EarthquakeBuildingsResponse(
                scenario_id=scenario_id,
                total_checked=0,
                exposed_count=0,
                unknown_or_insufficient_count=0,
                returned_count=0,
            )

    def get_infrastructure(self, scenario_id: str) -> EarthquakeInfrastructureResponse:
        self._ensure_eq_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            if sess.infra_result is not None:
                return sess.infra_result
            return EarthquakeInfrastructureResponse(
                scenario_id=scenario_id,
                total_checked=0,
                exposed_count=0,
                returned_count=0,
            )

    def get_diagnostics(self, scenario_id: str) -> EarthquakeDiagnosticsResponse:
        self._ensure_eq_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            exp = resolve_attenuation_exponent(sess.config)
            assumptions = [
                f"Magnitude Mw={sess.config.magnitude_mw}, depth={sess.config.focal_depth_km} km, radius={sess.config.analysis_radius_km} km (USER_DEFINED).",
                f"Distance-decay profile: {sess.config.attenuation_profile} (exponent k={exp}) — screening heuristic, NOT a validated GMPE.",
                f"Site amplification multiplier: {sess.config.site_amplification_factor} (USER_DEFINED; neutral=1.0).",
                (
                    f"Reference PGA: {sess.config.reference_pga_g} g (USER_DEFINED input; spatial field is assumed screening distribution)."
                    if sess.config.reference_pga_g is not None
                    else "Reference PGA: NOT supplied (relative 0–100 index only; Mw is never converted to PGA)."
                ),
                f"Wave sweep speed: {sess.config.wave_sweep_km_per_s} km/s (illustrative stepping speed, NOT P/S-wave physics).",
            ]
            return EarthquakeDiagnosticsResponse(
                scenario_id=scenario_id,
                model_status=sess.model_status,
                config=sess.config,
                grid=sess.grid_meta,
                computation_ms=sess.computation_ms,
                missing_inputs=list(sess.missing_inputs),
                assumptions=assumptions,
                limitations=list(_STATIC_LIMITATIONS),
                warnings=list(sess.warnings),
                events=list(sess.events)[-60:],
                updated_at=sess.updated_at,
            )

    def get_provenance(self, scenario_id: str) -> EarthquakeProvenanceResponse:
        self._ensure_eq_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create_session(scenario_id)
            entries = [
                EarthquakeProvenanceEntry(
                    field="Epicentre, Mw, focal depth, radius",
                    source="Scenario configuration",
                    provenance="USER_DEFINED",
                    note="Configured directly by user; no live earthquake feed claimed.",
                ),
                EarthquakeProvenanceEntry(
                    field="Relative shaking index (0–100)",
                    source=f"Distance-decay screening ({EARTHQUAKE_MODEL_VERSION})",
                    provenance="ESTIMATED",
                    note="Deterministic screening heuristic; NOT a validated GMPE, MMI, or observed PGA.",
                ),
                EarthquakeProvenanceEntry(
                    field="Optional reference PGA (g)",
                    source="User input" if sess.config.reference_pga_g is not None else "Not provided",
                    provenance="USER_DEFINED" if sess.config.reference_pga_g is not None else "UNAVAILABLE",
                    note="Never inferred from magnitude alone.",
                ),
                EarthquakeProvenanceEntry(
                    field="Building footprints, height & tags",
                    source="OpenFreeMap / TERRAIN Building Intelligence (Step 3)",
                    provenance="DERIVED",
                    note="Material/year tags are VERIFIED only where explicitly present in source; otherwise UNAVAILABLE.",
                ),
                EarthquakeProvenanceEntry(
                    field="Infrastructure (roads/bridges/rail/facilities)",
                    source="OpenFreeMap / OSM vector layers",
                    provenance="DERIVED",
                    note="Point/midpoint proximity screening only; no failure or closure claims.",
                ),
                EarthquakeProvenanceEntry(
                    field="Geological / soil / Vs30 / faults / liquefaction",
                    source="None configured in TERRAIN",
                    provenance="UNAVAILABLE",
                    note="DATA UNAVAILABLE — never inferred from elevation alone.",
                ),
            ]
            return EarthquakeProvenanceResponse(scenario_id=scenario_id, entries=entries)

    def cleanup_scenario(self, scenario_id: str) -> None:
        with self._lock:
            self._sessions.pop(scenario_id, None)


_GLOBAL_EQ_SERVICE: EarthquakeScreeningService | None = None
_EQ_LOCK = threading.Lock()


def get_earthquake_service(
    settings: Settings, manager: DisasterScenarioManager
) -> EarthquakeScreeningService:
    global _GLOBAL_EQ_SERVICE
    with _EQ_LOCK:
        if _GLOBAL_EQ_SERVICE is None:
            _GLOBAL_EQ_SERVICE = EarthquakeScreeningService(settings, manager)
        return _GLOBAL_EQ_SERVICE
