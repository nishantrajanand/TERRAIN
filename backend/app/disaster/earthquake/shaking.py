"""Transparent distance-based relative shaking screening model (Step 6.4).

IMPORTANT SCIENTIFIC RULE:
This is a configurable relative screening heuristic (dimensionless 0–100 index),
NOT a published or validated Ground Motion Prediction Equation (GMPE).
It NEVER infers PGA, PGV, MMI, or spectral acceleration from magnitude alone.
"""

from __future__ import annotations

from app.disaster.earthquake.geo import EarthquakeGrid, haversine_km, hypocentral_distance_km
from app.disaster.earthquake.schemas import (
    AttenuationProfile,
    EarthquakeDistanceRing,
    EarthquakeScenarioConfig,
    EarthquakeShakingCell,
    ShakingCategory,
)

PROFILE_EXPONENTS: dict[AttenuationProfile, float] = {
    "rapid": 2.2,
    "standard": 1.5,
    "gradual": 1.0,
    "custom": 1.5,
}


def resolve_attenuation_exponent(config: EarthquakeScenarioConfig) -> float:
    if config.attenuation_profile == "custom":
        return float(config.attenuation_slope)
    return PROFILE_EXPONENTS[config.attenuation_profile]


def classify_shaking_index(index_0_100: float) -> ShakingCategory:
    if index_0_100 < 15.0:
        return "none"
    if index_0_100 < 35.0:
        return "low"
    if index_0_100 < 60.0:
        return "moderate"
    if index_0_100 < 80.0:
        return "high"
    return "very_high"


def compute_relative_shaking(
    epicentral_km: float,
    focal_depth_km: float,
    magnitude_mw: float,
    attenuation_exponent: float,
    site_amplification: float,
    reference_pga_g: float | None = None,
) -> tuple[float, float | None, float]:
    """Return (relative_index_0_100, optional_assumed_pga_g, hypocentral_km).

    Strictly monotonically non-increasing with epicentral distance for any fixed
    scenario configuration. Never converts magnitude directly into PGA.
    """
    r_hypo = hypocentral_distance_km(epicentral_km, focal_depth_km)
    r0 = max(1.0, focal_depth_km)
    ratio = r0 / max(r0, r_hypo)
    decay = ratio ** attenuation_exponent
    mag_scale = max(0.10, min(1.20, (magnitude_mw - 3.0) / 5.0))
    idx = max(0.0, min(100.0, 100.0 * mag_scale * decay * site_amplification))

    assumed_pga: float | None = None
    if reference_pga_g is not None:
        assumed_pga = round(max(0.0, reference_pga_g * decay * site_amplification), 5)

    return round(idx, 2), assumed_pga, round(r_hypo, 3)


def build_distance_rings(
    epicentre_lat: float, epicentre_lon: float, analysis_radius_km: float
) -> list[EarthquakeDistanceRing]:
    fractions = [0.25, 0.50, 0.75, 1.0]
    rings: list[EarthquakeDistanceRing] = []
    for f in fractions:
        r_km = round(analysis_radius_km * f, 2)
        rings.append(
            EarthquakeDistanceRing(
                radius_km=r_km,
                label=f"{r_km:g} km",
                epicentre_lat=epicentre_lat,
                epicentre_lon=epicentre_lon,
            )
        )
    return rings


def compute_shaking_field(
    grid: EarthquakeGrid,
    config: EarthquakeScenarioConfig,
    *,
    wave_sweep_radius_km: float | None = None,
) -> list[EarthquakeShakingCell]:
    """Compute shaking screening cells inside the configured analysis radius."""
    exp = resolve_attenuation_exponent(config)
    cells: list[EarthquakeShakingCell] = []
    for r in range(grid.rows):
        for c in range(grid.cols):
            clat, clon = grid.cell_center(r, c)
            d_epi = haversine_km(grid.epicentre_lat, grid.epicentre_lon, clat, clon)
            if d_epi > grid.analysis_radius_km:
                continue
            idx, assumed_pga, r_hypo = compute_relative_shaking(
                d_epi,
                config.focal_depth_km,
                config.magnitude_mw,
                exp,
                config.site_amplification_factor,
                config.reference_pga_g,
            )
            reached = True if wave_sweep_radius_km is None else (d_epi <= wave_sweep_radius_km)
            s, w, n, e = grid.cell_bounds(r, c)
            cells.append(
                EarthquakeShakingCell(
                    row=r,
                    col=c,
                    south=round(s, 6),
                    west=round(w, 6),
                    north=round(n, 6),
                    east=round(e, 6),
                    epicentral_distance_km=round(d_epi, 3),
                    hypocentral_distance_km=r_hypo,
                    shaking_index=idx,
                    category=classify_shaking_index(idx),
                    assumed_pga_g=assumed_pga,
                    wave_reached=reached,
                )
            )
    cells.sort(key=lambda item: item.shaking_index, reverse=True)
    return cells
