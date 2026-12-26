"""Relative heat exposure screening module (Step 6.3).

Produces a dimensionless screening index in [0, 100] around active burning cells
(or configured ignition points in standalone HEAT_EXPOSURE mode).

IMPORTANT: This module NEVER outputs degrees Celsius, flame temperatures, or
radiative heat flux in kW/m².
"""

from __future__ import annotations

import math

from app.disaster.fire.fuel import FireGrid
from app.disaster.fire.schemas import HeatCategory
from app.disaster.fire.spread import wind_from_to_direction_deg


def classify_heat_index(heat_index: float) -> HeatCategory:
    if heat_index < 15.0:
        return "none"
    if heat_index < 35.0:
        return "low"
    if heat_index < 60.0:
        return "moderate"
    if heat_index < 80.0:
        return "high"
    return "extreme"


def compute_heat_grid(
    grid: FireGrid,
    source_indices: list[int],
    prev_exposure_duration_s: list[float],
    *,
    dt_s: float,
    heat_decay_m: float,
    heat_radius_m: float,
    wind_speed_kmh: float,
    wind_from_deg: float,
    heat_wind_stretch: float,
) -> tuple[list[float], list[float], list[float]]:
    """Return (heat_index_0_100, min_distance_to_source_m, updated_exposure_duration_s).

    Uses bounded source-radius windows for fast CPU-only performance on 16 GB RAM laptops.
    """
    n = grid.rows * grid.cols
    heat_idx = [0.0] * n
    min_dist = [float("inf")] * n
    exp_dur = (
        list(prev_exposure_duration_s[:n]) + [0.0] * max(0, n - len(prev_exposure_duration_s))
    )

    if not source_indices:
        return heat_idx, min_dist, exp_dur

    rows, cols = grid.rows, grid.cols
    ch, cw = grid.cell_height_m, grid.cell_width_m
    r_span = max(1, int(math.ceil(heat_radius_m / max(1.0, ch))))
    c_span = max(1, int(math.ceil(heat_radius_m / max(1.0, cw))))
    wind_to_deg = wind_from_to_direction_deg(wind_from_deg)
    wind_rad = math.radians(wind_to_deg)
    wx = math.sin(wind_rad)
    wy = math.cos(wind_rad)
    wind_strength = min(1.0, max(0.0, wind_speed_kmh) / 40.0) if heat_wind_stretch > 0.0 else 0.0

    # Store survival = prod(1 - contribution) per cell inside radius
    survival = [1.0] * n
    touched: set[int] = set()

    # Cap active heat sources if unusually huge so CPU step stays sub-50 ms
    active_sources = source_indices[:400]

    for sidx in active_sources:
        sr, sc = divmod(sidx, cols)
        src_load = grid.fuel_load[sidx] if grid.fuel_load[sidx] > 0 else 0.85
        intensity = max(0.45, min(1.15, src_load))
        r0 = max(0, sr - r_span)
        r1 = min(rows - 1, sr + r_span)
        c0 = max(0, sc - c_span)
        c1 = min(cols - 1, sc + c_span)
        for r in range(r0, r1 + 1):
            dy = -(r - sr) * ch  # North is +y
            row_off = r * cols
            for c in range(c0, c1 + 1):
                dx = (c - sc) * cw
                dist_m = math.hypot(dx, dy)
                if dist_m > heat_radius_m:
                    continue
                j = row_off + c
                if dist_m < min_dist[j]:
                    min_dist[j] = dist_m
                base = intensity * math.exp(-dist_m / max(1.0, heat_decay_m))
                if wind_strength > 0.0 and dist_m > 1e-6:
                    cos_theta = (dx * wx + dy * wy) / dist_m
                    w_stretch = 1.0 + heat_wind_stretch * wind_strength * max(-0.35, cos_theta)
                    base *= w_stretch
                contrib = max(0.0, min(0.99, base))
                survival[j] *= (1.0 - contrib)
                touched.add(j)

    for j in touched:
        val = round(min(100.0, max(0.0, 100.0 * (1.0 - survival[j]))), 2)
        heat_idx[j] = val
        if dt_s > 0.0 and val >= 15.0:
            exp_dur[j] = round(exp_dur[j] + dt_s, 2)

    return heat_idx, min_dist, exp_dur
