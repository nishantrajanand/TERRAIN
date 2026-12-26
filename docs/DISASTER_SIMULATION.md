# MIRROR — Step 6.1: Disaster Simulation Foundation & Scenario Engine

This document describes the common disaster simulation foundation implemented in Step 6.1 on branch `feature/disaster-simulation`.

> **Scope note:** Step 6.1 does **not** run flood physics, fire propagation, earthquake damage modelling, or emergency evacuation algorithms. All four scenario types are registered as deterministic framework placeholders until Steps 6.2–6.5.

---

## 1. Architecture

| Layer | Path | Responsibility |
|---|---|---|
| Schemas | `backend/app/schemas/disaster.py` | Validated Pydantic v2 models, explicit units, WGS84 bounding-box validation & area calculation |
| Resource limits | `backend/app/disaster/limits.py` | CPU-first hardware limits tuned for 16 GB RAM / RTX 5060 Laptop 8 GB VRAM / i7-14650HX |
| Lifecycle FSM | `backend/app/disaster/lifecycle.py` | Strict finite state machine preventing illegal lifecycle transitions |
| Engine contract | `backend/app/disaster/engine.py` | Abstract `DisasterSimulationEngine` interface + deterministic `FrameworkPlaceholderEngine` |
| Data inputs | `backend/app/disaster/inputs.py` | Honest input-reference builder connecting existing DEM, Buildings, Roads, Weather, and Traffic interfaces |
| Scenario manager | `backend/app/disaster/manager.py` | Thread-safe in-memory scenario registry, bounded `deque` event log, seed replay, cleanup |
| Local AI tools | `backend/app/disaster/ai_tools.py` | Approved read-only/validated tools with optional local Ollama (`qwen3:8b`) summarization |
| FastAPI router | `backend/app/api/v1/endpoints/disaster.py` | REST API mounted under `/api/v1/disaster` |
| Frontend panel | `frontend/src/components/disaster/DisasterPanel.tsx` | Compact light-theme panel for scenario creation, lifecycle playback, events, inputs, limits |
| Cesium layer | `frontend/src/geography/disasterLayer.ts` | Dedicated layer manager with cleanup-safe extension slots for `flood`, `fire`, `earthquake`, `evacuation` |

---

## 2. Scenario Lifecycle State Machine

```text
draft      -> configured, validated, stopped
configured -> configured, validated, stopped
validated  -> configured, validated, running, paused, stopped
running    -> paused, stopped, completed, error
paused     -> running, paused (step), completed, stopped, validated (reset)
completed  -> validated (reset), stopped
stopped    -> configured, validated (reset)
error      -> configured, validated (reset), stopped
```

Illegal transitions return HTTP `409 Conflict`. Single-step execution uses fixed `time_step_s` increments (never frame-rate dependent) and advances a seeded `random.Random(seed)` PRNG to produce reproducible SHA-256 `rng_state_digest` values.

---

## 3. API Endpoints (`/api/v1/disaster`)

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/status` | Module metadata, scenario counts, resource limits, approved AI tools |
| `GET` | `/scenario-types` | List `FLOOD`, `FIRE`, `EARTHQUAKE`, `EVACUATION` contracts |
| `POST` | `/scenarios` | Create a new scenario (validates bbox & resource limits) |
| `GET` | `/scenarios` | List scenarios (optional `location_name` filter) |
| `GET` | `/scenarios/{scenario_id}` | Fetch scenario record |
| `PUT` | `/scenarios/{scenario_id}` | Update scenario (rejected if `running`) |
| `DELETE` | `/scenarios/{scenario_id}` | Stop, clean up runtime state, and delete scenario |
| `POST` | `/scenarios/{scenario_id}/validate` | Validate config, limits, and input availability |
| `POST` | `/scenarios/{scenario_id}/start` | Transition `validated` → `running` (enforces concurrent limit) |
| `POST` | `/scenarios/{scenario_id}/pause` | Transition `running` → `paused` |
| `POST` | `/scenarios/{scenario_id}/resume` | Transition `paused` → `running` |
| `POST` | `/scenarios/{scenario_id}/step` | Advance one deterministic fixed time step |
| `POST` | `/scenarios/{scenario_id}/reset` | Reset simulation clock to `t=0` and re-seed PRNG |
| `POST` | `/scenarios/{scenario_id}/stop` | Stop scenario and release runtime state |
| `GET` | `/scenarios/{scenario_id}/state` | Runtime state snapshot (empty `hazard_outputs` in Step 6.1) |
| `GET` | `/scenarios/{scenario_id}/events` | Bounded event log (`limit` query param, max `500`) |
| `POST` | `/ai/query` | Approved AI tools (`explain_scenario_config`, `summarize_input_data`, `explain_provenance_and_limitations`, `suggest_validated_parameters`, `summarize_scenario_events`) |

---

## 4. Configuration Schema & Units

- `bbox`: WGS84 degrees (`south`, `west`, `north`, `east`), validated with `north > south` and `east > west`.
- `config.time_step_s`: Fixed simulation step in **seconds** (`0.1`–`300.0` s).
- `config.max_duration_s`: Maximum duration in **seconds** (`<= 86400.0` s / 24 h).
- `config.random_seed`: Deterministic PRNG seed (`0`–`2,147,483,647`).
- `config.max_objects`: Per-scenario object cap (`<= 5000`).
- `config.target_update_hz`: Target update frequency in **Hz** (`<= 20.0` Hz).

---

## 5. Provenance Rules

Every input reference, event, and state response carries one of:
- `VERIFIED`: Directly obtained from authoritative/verified measurement sources.
- `DERIVED`: Computed from source data/geometry.
- `ESTIMATED`: Modelled or interpolated outputs (e.g., Open-Meteo weather/rainfall, AWS Terrarium DEM).
- `SIMULATED`: Generated by a MIRROR simulation (e.g., Step 4 traffic state).
- `UNAVAILABLE`: No valid dataset exists (all missing hazard datasets & Step 6.1 hazard outputs).

MIRROR never fabricates elevation, rainfall, building vulnerability, or hazard readings.

---

## 6. Resource Limits (CPU-First Defaults)

Configured via `backend/app/core/config.py`:
- `DISASTER_MAX_DURATION_S=86400.0` (24 h)
- `DISASTER_MAX_AREA_KM2=100.0` km²
- `DISASTER_MAX_OBJECTS=5000`
- `DISASTER_MAX_CONCURRENT_SCENARIOS=4`
- `DISASTER_MAX_EVENT_HISTORY=500`
- `DISASTER_MAX_UPDATE_HZ=20.0` Hz
- `DISASTER_MIN_TIME_STEP_S=0.1` s, `DISASTER_MAX_TIME_STEP_S=300.0` s

---

## 7. Known Limitations

- Scenarios are stored in memory in Step 6.1 (no database persistence yet).
- No domain-specific hazard physics or Cesium hazard overlays run in Step 6.1; the map renders only scenario bounding boxes and center markers.
- Hazard-specific datasets (river gauges, fuel load, fault/soil site-class, shelters/population) are marked `UNAVAILABLE` until configured in Steps 6.2–6.5.

---

## 8. Extending in Steps 6.2–6.5

Each future disaster step implements a concrete subclass of `DisasterSimulationEngine` (`backend/app/disaster/engine.py`), replaces its placeholder in `build_engine_registry()`, wires real datasets through `build_input_refs()`, and registers its Cesium overlay cleanup handler via `DisasterLayerController.registerSlot(slot, cleanupFn)`:

- **Step 6.2 (`FLOOD`)**: Shallow-water/runoff depth propagation on Terrarium DEM + Open-Meteo rainfall + river gauges.
- **Step 6.3 (`FIRE`)**: Wind-driven spread & thermal exposure using Open-Meteo wind + building/fuel datasets.
- **Step 6.4 (`EARTHQUAKE`)**: Ground-motion intensity & fragility impact using seismic inputs + Step 3 Building Intelligence.
- **Step 6.5 (`EVACUATION`)**: Road-closure-aware routing & shelter clearance coupled to Step 4 Traffic Simulation.

---

## 9. Step 6.2 — Flood & Water Inundation Screening

> **Scientific disclaimer:** Step 6.2 is a **deterministic, terrain-based flood screening model** — NOT a validated hydrodynamic flood solver or operational flood forecast.

### Modules (`backend/app/disaster/flood/`)
- `png_decoder.py`: Pure-Python stdlib (`struct` + `zlib`) decoder for 8-bit AWS Terrarium PNG tiles (all 5 scanline filters, zero extra dependencies).
- `terrain.py`: Real AWS Terrain Tiles (`z=12`, native ~`29–38 m/px` depending on latitude) fetcher with `data/cache/dem/` disk cache and explicit `None` NoData handling (never silently fills failed tiles with `0`).
- `hydrology.py`: Mild 1-pass noise pit filling (`<= 1.0 m`), finite-difference slope (degrees), D8 steepest-descent flow direction, topological-order flow accumulation, fixed-timestep `PLUVIAL` surface-water routing with simplified constant infiltration, and static `WATER_LEVEL` bathtub inundation.
- `exposure.py`: Building & road screening exposure (`none`, `low`, `moderate`, `high` from `>= 0.05 m` depth). Never claims structural damage, collapse, or road closure.
- `service.py`: Async `FloodScreeningService` offloading CPU-bound grid computation via `asyncio.to_thread()` so FastAPI never blocks.

### Data Sources & Provenance
- **Elevation:** AWS Terrain Tiles (Terrarium PNG / SRTM, USGS, ASTER). Vertical reference: approximate MSL (EGM96). Native `z=12` resolution is **~36 m/px in Pune/Mumbai** and **~29 m/px in New York** — not survey-grade LiDAR.
- **Rainfall:** Either `USER_DEFINED` hypothetical intensity (`mm/hr`) and duration (`min`), or optional Step 5 Open-Meteo NWP precipitation (strictly distinguishing model analysis vs forecast; never labeled observed rain-gauge data).
- **Water-Level Mode:** Hypothetical `USER_DEFINED` elevation (`m` above approximate MSL) compared against valid DEM cells only.
- **Missing Inputs:** Storm drainage/sewer networks, culverts, hydraulic structures, river gauges, and high-resolution LiDAR DEM (<5 m) are explicitly reported as `UNAVAILABLE`.

### Output Depth Categories (metres)
- `0.05–0.15 m`: Shallow (`#bae6fd`)
- `0.15–0.50 m`: Moderate (`#38bdf8`)
- `0.50–1.50 m`: Significant (`#0284c7`)
- `> 1.50 m`: Deep (`#1e3a8a`)

### Step 6.2 API Endpoints (`/api/v1/disaster/scenarios/{scenario_id}/flood/...`)
- `POST /configure` — Validate & save flood parameters (rejects negative rainfall/depth, missing `water_level_m` for `WATER_LEVEL` mode, invalid resolution/time steps).
- `POST /validate` — Validate scenario & return flood diagnostics.
- `POST /prepare-terrain` — Fetch real AWS Terrarium DEM tiles & build bounded terrain grid (`<= max_cells`).
- `POST /run` — Run bounded deterministic screening steps (offloaded off event loop).
- `POST /step` — Advance one fixed `time_step_s`.
- `POST /reset` — Reset depths and clock to `t=0`.
- `GET /state`, `GET /extent`, `GET /depth`, `GET /flow`, `POST /exposure`, `GET /exposure`, `GET /diagnostics`.

### Difference: Screening vs Hydrodynamic Simulation
This D8 terrain-screening engine identifies potential low-lying accumulation zones and relative surface flow paths on coarse DEM grids. It does **not** simulate 2D shallow-water momentum, underground storm drains, sewer backflow, river hydraulics, levees, culverts, or building-scale flow obstructions.

---

## 10. Step 6.3 — Fire & Heat Propagation Intelligence

> **Scientific disclaimer:** *"Scenario-based fire and heat screening. Not a validated fire-spread forecast or structural safety assessment."*

Step 6.3 implements three distinct deterministic, CPU-first screening modes under `backend/app/disaster/fire/`:

1. **`URBAN_FIRE`**: Ignition in a building/urban location spreading across explicitly assumed urban fuel cells (`USER_DEFINED` — never claims verified building construction materials or interior fuel loads).
2. **`VEGETATION_FIRE`**: Spread across OSM/MIRROR-tagged vegetation/park/woodland polygons (`DERIVED` from tags). If no vegetation polygons exist and `assume_vegetation_fuel=false`, cells remain `UNAVAILABLE`/`NODATA` and propagation is honestly blocked. Wide arterial roads can act as non-fuel breaks when `roads_as_barriers=true`; water bodies always act as hard `UNBURNABLE` barriers.
3. **`HEAT_EXPOSURE`**: Standalone dimensionless **relative heat exposure index (`0–100`)** around active fire cells or configured ignition points. Strictly NOT degrees Celsius (`°C`), flame temperature, or radiative heat flux (`kW/m²`).

### Modules (`backend/app/disaster/fire/`)
- `schemas.py`: Validated Pydantic v2 models for all three modes, fuel classes, provenance (`VERIFIED`, `DERIVED`, `ESTIMATED`, `USER_DEFINED`, `SIMULATED`, `UNAVAILABLE`), heat legend, exposure items, events, and diagnostics.
- `fuel.py`: Bounded latitude-adjusted grid builder (`cell_height_m`, `cell_width_m`, `cell_area_m2 = cell_height_m × cell_width_m`) reusing `compute_grid_dimensions` from Step 6.2. Performs ray-casting point-in-polygon classification for OSM water/vegetation, building centroids, and arterial road barriers. Never fabricates missing fuel.
- `spread.py`: Discrete-time 8-neighbor cellular automaton (`UNBURNABLE → UNBURNED → BURNING → BURNED`, plus `NODATA`). Never spreads into `UNBURNABLE`, `NODATA`, outside bbox, or after `COMPLETED`/`STOPPED`. Handles partial final time steps (`dt_eff = min(time_step_s, max_duration_s - sim_time_s)`).
- `heat.py`: Separate bounded-window relative heat index calculator (`0–100`) with cumulative exposure duration tracking (`H >= 15`).
- `exposure.py`: Centroid-based (buildings) and midpoint-based (roads) proximity & heat exposure screening. Never claims structural collapse, destruction, or official road closures.
- `service.py`: Thread-safe `FireScreeningService` tied to `DisasterScenarioManager`, reusing Step 5 `OpenMeteoClient` for optional NWP wind/temp/RH (`ESTIMATED`, never physical station) with seamless offline fallback to `USER_DEFINED` assumptions. Offloads CPU computation via `asyncio.to_thread()`.

### Screening Formulas & Units
- Meteorological wind conversion: `wind_to_deg = (wind_from_deg + 180) mod 360`
- Wind alignment factor (clamped `[0.25, 2.8]`, neutral `1.0` when `v = 0`):
  `W = exp(0.28 · (v_kmh / 10) · cos(step_az - wind_to_deg))`
- Fuel moisture damping (`moisture_pct` in `[5, 100]`):
  `M = max(0.05, 1.0 - (moisture_pct / 100) · 0.85)`
- Optional DEM slope adjustment (neutral `1.0` if DEM unattached or NoData):
  `S = clamp(1.0 + 0.015 · slope_pct, 0.75, 1.60)`
- Anisotropic distance normalization:
  `D = mean_cell_size_m / dist_m`
- Single-neighbor ignition screening probability per step `dt_eff` (s):
  `p_ij = clamp(base_spread_prob · (dt_eff / 60) · fuel_load_j · M · W · S · D, 0, 0.98)`
- Combined neighbor probability:
  `p_j = 1 - prod(1 - p_ij)` (seeded `random.Random(seed)` when `stochastic_variation=true`; threshold `0.35` when `false`)
- Relative heat screening index (`0–100`, dimensionless):
  `h_sj = intensity · exp(-dist_m / heat_decay_m) · (1 + heat_wind_stretch · min(1, v_kmh / 40) · max(-0.35, cos(theta)))`
  `H_j = min(100, 100 · (1 - prod(1 - clamp(h_sj, 0, 0.99))))`
  Categories: `none (<15)`, `low (15–35)`, `moderate (35–60)`, `high (60–80)`, `extreme (>=80)`.

### Data Sources & Provenance
- **Vegetation & Water Polygons:** OpenFreeMap/OSM tags (`DERIVED` where present; unmapped cells stay `UNAVAILABLE` unless user opts in).
- **Buildings & Roads:** OpenFreeMap/OSM footprints and centerlines (`USER_DEFINED` assumed fuel in `URBAN_FIRE`; building materials and fire resistance are `UNAVAILABLE`).
- **Wind, Air Temp (2 m), Relative Humidity:** Optional Step 5 Open-Meteo NWP API (`ESTIMATED`, non-commercial CC BY 4.0) or manual `USER_DEFINED` offline assumptions.
- **Fuel Moisture:** Always `USER_DEFINED` assumption (not remotely sensed).
- **Optional Terrain Slope:** AWS Terrarium `z=12` DEM (`~28.9–36.2 m/px`), NoData preserved as `None`.

### Step 6.3 API Endpoints (`/api/v1/disaster/scenarios/{scenario_id}/fire/...`)
- `POST /configure` — Validate & save fire mode, ignition, wind, moisture, grid, and seed settings.
- `POST /validate` — Validate ignition bounds and Step 6.1 scenario limits.
- `POST /prepare` — Build fuel grid from OSM features (+ optional DEM & Open-Meteo NWP wind).
- `POST /run` — Execute bounded deterministic screening steps (off event loop).
- `POST /step` — Advance one fixed `time_step_s` (exact partial final step clamping).
- `POST /reset` — Reset burn states, elapsed timers, heat exposure, and PRNG to `t=0`.
- `GET /state`, `GET /spread`, `GET /heat`, `POST /exposure`, `GET /exposure`, `GET /diagnostics`.

### Known Limitations (Screening Heuristic vs Validated Physics)
- Does **not** implement Rothermel/FARSITE wildfire spread, ember spotting, CFD plumes, or radiant heat transfer (`kW/m²`).
- Does **not** predict flame temperature (`°C`), building ignition time, structural collapse, or fire-service response/suppression.
- Exposure checks use building centroids and road midpoints — not full geometry intersections.
- All outputs are reproducible screening estimates tied to the configured seed and explicit assumptions.

---

## 11. Step 6.4 — Earthquake Impact & Vulnerability Screening

> **Scientific disclaimer:** *"Earthquake scenario screening based on configured assumptions and available geographic data. Not a validated seismic hazard forecast or structural safety assessment."*

Step 6.4 implements a deterministic, CPU-first, distance-based **relative shaking screening engine** (`backend/app/disaster/earthquake/`). It is **NOT** a published or validated Ground Motion Prediction Equation (GMPE), and it never fabricates PGA, PGV, MMI, spectral acceleration, structural collapse probabilities, casualties, liquefaction, active fault ruptures, or landslides.

### Modules (`backend/app/disaster/earthquake/`)
- `schemas.py`: Pydantic v2 models for configuration, shaking cells, distance rings, building vulnerability indicators, infrastructure exposure, diagnostics, and provenance (`VERIFIED`, `DERIVED`, `ESTIMATED`, `USER_DEFINED`, `SIMULATED`, `UNAVAILABLE`).
- `geo.py`: Spherical **Haversine** great-circle epicentral distance (`km`), hypocentral distance (`sqrt(d_epi² + z²)`), and bounded grid generation centered on the epicentre (`<= max_cells`).
- `shaking.py`: Configurable relative distance-decay screening index (`0–100`) with strict monotonicity against epicentral distance and optional `USER_DEFINED` reference PGA scaling (never inferred from `Mw` alone).
- `vulnerability.py`: Transparent building attribute screening using explicit OSM/MIRROR tags (`building:material`, `start_date`/`year_built`, `height`, `levels`). Missing structural tags report `INSUFFICIENT_DATA` / `UNKNOWN` — never assumed safe or unsafe.
- `infrastructure.py`: Proximity & shaking-zone screening for `roads`, `bridges`, `railways`, and `facilities`. Never claims failure or closure.
- `service.py`: Thread-safe `EarthquakeScreeningService` with `asyncio.to_thread()` CPU offloading, lifecycle guards, and honest `geological_data_status = "DATA UNAVAILABLE"`.

### Screening Equations & Units
- Haversine distance (`km`): `d_epi = 2 R · arcsin(sqrt(sin²(Δφ/2) + cos(φ1)cos(φ2)sin²(Δλ/2)))`, `R = 6371.0088 km`
- Hypocentral distance (`km`): `R_hypo = sqrt(d_epi² + z²)` (`z = focal_depth_km`)
- Reference depth (`km`): `R0 = max(1.0, z)`
- Decay exponent `k`: `rapid = 2.2`, `standard = 1.5`, `gradual = 1.0`, `custom = attenuation_slope`
- Normalized magnitude scaling heuristic (NOT a GMPE): `M_f = clamp((Mw - 3.0) / 5.0, 0.10, 1.20)`
- Relative shaking index (`0–100`, dimensionless):
  `S = clamp(100 · M_f · (R0 / max(R0, R_hypo))^k · A_site, 0, 100)`
  Categories: `none (<15)`, `low (15–35)`, `moderate (35–60)`, `high (60–80)`, `very_high (>=80)`.
- Optional user-supplied reference PGA (`g`, `USER_DEFINED`):
  `a_assumed = ref_pga_g · (R0 / max(R0, R_hypo))^k · A_site` (never computed when `ref_pga_g` is omitted).
- Illustrative uniform sweep radius during stepping (NOT real P/S-wave velocity physics):
  `r_sweep_km = min(analysis_radius_km, sim_time_s · wave_sweep_km_per_s)`.

### Data Sources & Provenance
- **Epicentre, Mw, focal depth, radius, site amplification, optional ref PGA:** `USER_DEFINED` scenario configuration.
- **Relative shaking index (`0–100`):** `ESTIMATED` screening heuristic.
- **Buildings & tags:** OpenFreeMap/MIRROR Building Intelligence (`DERIVED`; explicit `building:material` / `start_date` marked `VERIFIED`, missing marked `UNAVAILABLE`).
- **Infrastructure (`roads`, `bridges`, `railways`, `facilities`):** OpenFreeMap/OSM (`DERIVED`, point/midpoint proximity only).
- **Geology / soil / Vs30 / active faults / groundwater / liquefaction:** **`UNAVAILABLE` (`DATA UNAVAILABLE`)**.

### Step 6.4 API Endpoints (`/api/v1/disaster/scenarios/{scenario_id}/earthquake/...`)
- `POST /configure`, `POST /validate`, `POST /prepare`, `POST /run`, `POST /step`, `POST /reset`
- `GET /state`, `GET /shaking`, `GET /buildings`, `GET /infrastructure`, `GET /diagnostics`, `GET /provenance`
- `DELETE /scenarios/{scenario_id}` cleans up earthquake session state alongside flood and fire.

### Example Scenario
- **Mw 5.8, depth 12 km, radius 5 km, profile=`standard` (`k=1.5`), site amp `1.0`, no `ref_pga_g`:** Deterministic peak `56.0/100` at epicentre (`0 km`), monotonically decreasing across concentric rings (`1.25`, `2.5`, `3.75`, `5.0 km`). Geological status reports `DATA UNAVAILABLE`.



