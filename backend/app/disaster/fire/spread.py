"""Discrete-time cellular-automata fire spread screening engine (Step 6.3).

State transitions:
    UNBURNABLE (0)  -> stays UNBURNABLE
    NODATA (4)      -> stays NODATA (never spreads through missing fuel!)
    UNBURNED (1)    -> BURNING (2) -> BURNED (3)

Screening formulas (explicitly NOT validated fire-dynamics predictions):
- Meteorological wind conversion: wind_to_deg = (wind_from_deg + 180) % 360.
- Wind alignment factor: W = clamp(exp(0.28 * (v_kmh / 10) * cos(theta)), 0.25, 2.8)
  where theta is the angle between neighbor step vector and wind_to vector.
- Fuel moisture damping: M = max(0.05, 1.0 - (moisture_pct / 100) * 0.85).
- Mild slope adjustment (only when valid DEM exists at both cells):
  S = clamp(1.0 + 0.015 * slope_pct, 0.75, 1.60).
- Distance normalization: D = mean_cell_size_m / dist_m.
- Single-neighbor step ignition probability:
  p_ij = clamp(base_prob * (dt_eff / 60) * fuel_load_j * M * W * S * D, 0, 0.98).
- Combined probability across burning neighbors: p_j = 1 - prod(1 - p_ij).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from app.disaster.fire.fuel import (
    STATE_BURNED,
    STATE_BURNING,
    STATE_NODATA,
    STATE_UNBURNABLE,
    STATE_UNBURNED,
    FireGrid,
)
from app.disaster.fire.schemas import FireScenarioConfig

# 8-neighbor Moore offsets: (drow, dcol)
NEIGHBORS_8: tuple[tuple[int, int], ...] = (
    (-1, 0),
    (-1, 1),
    (0, 1),
    (1, 1),
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, -1),
)

WIND_ALPHA = 0.28
MOISTURE_SLOPE = 0.85
DETERMINISTIC_THRESHOLD = 0.35


def wind_from_to_direction_deg(wind_from_deg: float) -> float:
    """Convert meteorological FROM azimuth to downwind TO azimuth [0, 360)."""
    return (wind_from_deg + 180.0) % 360.0


def wind_alignment_factor(
    dr: int,
    dc: int,
    cell_height_m: float,
    cell_width_m: float,
    wind_speed_kmh: float,
    wind_from_deg: float,
) -> float:
    """Compute directional wind factor for step (dr, dc) in raster coordinates (row 0 = North)."""
    if wind_speed_kmh <= 0.0:
        return 1.0
    dx = dc * cell_width_m
    dy = -dr * cell_height_m  # North is +y
    step_az_deg = math.degrees(math.atan2(dx, dy)) % 360.0
    wind_to_deg = wind_from_to_direction_deg(wind_from_deg)
    cos_theta = math.cos(math.radians(step_az_deg - wind_to_deg))
    val = math.exp(WIND_ALPHA * (wind_speed_kmh / 10.0) * cos_theta)
    return max(0.25, min(2.8, val))


def moisture_damping_factor(fuel_moisture_pct: float) -> float:
    """Monotonically decreasing screening factor as fuel moisture increases."""
    return max(0.05, min(1.0, 1.0 - (fuel_moisture_pct / 100.0) * MOISTURE_SLOPE))


def slope_adjustment_factor(
    elev_from: float | None, elev_to: float | None, dist_m: float
) -> float:
    """Gentle upslope spread boost when valid DEM values exist; neutral 1.0 otherwise."""
    if elev_from is None or elev_to is None or dist_m <= 1e-6:
        return 1.0
    slope_pct = ((elev_to - elev_from) / dist_m) * 100.0
    return max(0.75, min(1.60, 1.0 + 0.015 * slope_pct))


def initialize_states(grid: FireGrid) -> list[int]:
    """Initialize cell state array strictly from fuel eligibility (never turns NoData into fuel)."""
    out: list[int] = []
    for idx in range(grid.rows * grid.cols):
        fc = grid.fuel_class[idx]
        if fc == "unavailable":
            out.append(STATE_NODATA)
        elif grid.eligible[idx]:
            out.append(STATE_UNBURNED)
        else:
            out.append(STATE_UNBURNABLE)
    return out


def find_fire_front_indices(grid: FireGrid, states: list[int]) -> list[int]:
    """Return BURNING cell indices adjacent to at least one UNBURNED eligible cell."""
    front: list[int] = []
    rows, cols = grid.rows, grid.cols
    for idx, st in enumerate(states):
        if st != STATE_BURNING:
            continue
        r, c = divmod(idx, cols)
        for dr, dc in NEIGHBORS_8:
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols:
                if states[nr * cols + nc] == STATE_UNBURNED:
                    front.append(idx)
                    break
    return front


@dataclass
class SpreadStepResult:
    states: list[int]
    burn_elapsed_s: list[float]
    newly_burning: list[int]
    newly_burned: list[int]
    barriers_hit: int
    active_burning_count: int
    burned_count: int
    unburned_eligible_count: int
    front_count: int
    spread_direction_deg: float | None
    fuel_exhausted: bool
    events: list[tuple[str, str]] = field(default_factory=list)


def step_fire_spread(
    grid: FireGrid,
    states: list[int],
    burn_elapsed_s: list[float],
    config: FireScenarioConfig,
    *,
    dt_eff: float,
    wind_speed_kmh: float,
    wind_from_deg: float,
    rng: random.Random,
    origin_rc: tuple[int, int] | None = None,
    prev_spread_dir_deg: float | None = None,
) -> SpreadStepResult:
    """Advance fire cellular automaton by exactly `dt_eff` seconds without mutating inputs."""
    next_states = list(states)
    next_elapsed = list(burn_elapsed_s)
    events: list[tuple[str, str]] = []

    if dt_eff <= 0.0:
        burning_now = sum(1 for s in next_states if s == STATE_BURNING)
        burned_now = sum(1 for s in next_states if s == STATE_BURNED)
        unburned_now = sum(1 for s in next_states if s == STATE_UNBURNED)
        return SpreadStepResult(
            states=next_states,
            burn_elapsed_s=next_elapsed,
            newly_burning=[],
            newly_burned=[],
            barriers_hit=0,
            active_burning_count=burning_now,
            burned_count=burned_now,
            unburned_eligible_count=unburned_now,
            front_count=len(find_fire_front_indices(grid, next_states)),
            spread_direction_deg=prev_spread_dir_deg,
            fuel_exhausted=burning_now == 0 or unburned_now == 0,
            events=[],
        )

    rows, cols = grid.rows, grid.cols
    mean_cs = grid.mean_cell_size_m
    dt_scale = dt_eff / 60.0
    m_factor = moisture_damping_factor(config.fuel_moisture_pct)

    # Precompute neighbor directional geometry factors once per step
    neighbor_geom: list[tuple[int, int, float, float]] = []
    for dr, dc in NEIGHBORS_8:
        dist_m = math.hypot(dr * grid.cell_height_m, dc * grid.cell_width_m)
        w_fac = wind_alignment_factor(dr, dc, grid.cell_height_m, grid.cell_width_m, wind_speed_kmh, wind_from_deg)
        d_norm = mean_cs / max(1e-6, dist_m)
        neighbor_geom.append((dr, dc, dist_m, w_fac * d_norm))

    # Accumulate (1 - p_ij) survival probability for eligible UNBURNED neighbors
    survival_prod: dict[int, float] = {}
    barrier_touches = 0

    for idx, st in enumerate(states):
        if st != STATE_BURNING:
            continue
        r, c = divmod(idx, cols)
        h_from = grid.elevations[idx] if grid.elevations else None
        for dr, dc, dist_m, wd_fac in neighbor_geom:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < rows and 0 <= nc < cols):
                continue
            nidx = nr * cols + nc
            nst = states[nidx]
            if nst == STATE_UNBURNABLE:
                barrier_touches += 1
                continue
            if nst != STATE_UNBURNED:
                # Never spreads into NODATA, BURNING, or BURNED
                continue
            h_to = grid.elevations[nidx] if grid.elevations else None
            s_fac = slope_adjustment_factor(h_from, h_to, dist_m)
            f_load = grid.fuel_load[nidx]
            p_ij = config.base_spread_prob * dt_scale * f_load * m_factor * wd_fac * s_fac
            p_ij = max(0.0, min(0.98, p_ij))
            if p_ij <= 0.0:
                continue
            prev_surv = survival_prod.get(nidx, 1.0)
            survival_prod[nidx] = prev_surv * (1.0 - p_ij)

    # Apply ignitions in deterministic index order
    newly_burning: list[int] = []
    for nidx in sorted(survival_prod.keys()):
        p_ignite = 1.0 - survival_prod[nidx]
        ignited = (rng.random() < p_ignite) if config.stochastic_variation else (p_ignite >= DETERMINISTIC_THRESHOLD)
        if ignited:
            next_states[nidx] = STATE_BURNING
            next_elapsed[nidx] = 0.0
            newly_burning.append(nidx)

    # Advance burn duration and extinguish completed cells
    newly_burned: list[int] = []
    for idx, st in enumerate(states):
        if st != STATE_BURNING:
            continue
        next_elapsed[idx] += dt_eff
        if next_elapsed[idx] >= config.burn_duration_s:
            next_states[idx] = STATE_BURNED
            newly_burned.append(idx)

    # Compute mean spread azimuth from origin (or burning centroid) to newly ignited cells
    spread_dir_deg = prev_spread_dir_deg
    if newly_burning and origin_rc is not None:
        orow, ocol = origin_rc
        vx = 0.0
        vy = 0.0
        for nidx in newly_burning:
            nr, nc = divmod(nidx, cols)
            dx = (nc - ocol) * grid.cell_width_m
            dy = -(nr - orow) * grid.cell_height_m
            mag = math.hypot(dx, dy)
            if mag > 1e-6:
                vx += dx / mag
                vy += dy / mag
        if math.hypot(vx, vy) > 1e-6:
            spread_dir_deg = round(math.degrees(math.atan2(vx, vy)) % 360.0, 1)

    burning_now = sum(1 for s in next_states if s == STATE_BURNING)
    burned_now = sum(1 for s in next_states if s == STATE_BURNED)
    unburned_now = sum(1 for s in next_states if s == STATE_UNBURNED)
    front_count = len(find_fire_front_indices(grid, next_states))
    fuel_exhausted = burning_now == 0 or unburned_now == 0

    if newly_burning:
        events.append(("fire_spread", f"Fire spread to {len(newly_burning)} eligible cell(s) (active={burning_now})."))
    if barrier_touches > 0 and not newly_burning and burning_now > 0:
        events.append(("barrier_reached", f"Active fire front contacted {barrier_touches} non-fuel barrier edge(s)."))
    if (
        prev_spread_dir_deg is not None
        and spread_dir_deg is not None
        and abs(((spread_dir_deg - prev_spread_dir_deg + 180.0) % 360.0) - 180.0) >= 25.0
    ):
        events.append(
            ("front_direction_changed", f"Dominant spread azimuth shifted from {prev_spread_dir_deg:.0f}° to {spread_dir_deg:.0f}°.")
        )
    if fuel_exhausted and (newly_burning or newly_burned or burning_now == 0):
        reason = "no active burning cells remain" if burning_now == 0 else "no unburned eligible fuel cells remain"
        events.append(("fuel_exhausted", f"Spread halted: {reason}."))

    return SpreadStepResult(
        states=next_states,
        burn_elapsed_s=next_elapsed,
        newly_burning=newly_burning,
        newly_burned=newly_burned,
        barriers_hit=barrier_touches,
        active_burning_count=burning_now,
        burned_count=burned_now,
        unburned_eligible_count=unburned_now,
        front_count=front_count,
        spread_direction_deg=spread_dir_deg,
        fuel_exhausted=fuel_exhausted,
        events=events,
    )
