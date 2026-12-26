"""Reconfiguring an earthquake scenario must drop stored per-feature results."""
from types import SimpleNamespace as NS

from app.disaster.earthquake.service import EarthquakeScreeningService


def test_configure_clears_stored_results():
    sess = NS(buildings_result="old", infra_result="old", grid="old", grid_meta="old", shaking_cells=["old"])
    limits = NS(max_objects=10, max_duration_s=10, min_time_step_s=1, max_time_step_s=5)
    fake = NS(_ensure_eq_scenario=lambda _: NS(center_lat=1, center_lon=2),
              _manager=NS(get_status=lambda: NS(resource_limits=limits)),
              _lock=__import__("threading").RLock(), _get_or_create_session=lambda _: sess,
              _log=lambda *a: None, get_diagnostics=lambda _: None)
    config = NS(max_cells=1, max_duration_s=1, time_step_s=1, epicentre_lat=None, epicentre_lon=None,
                magnitude_mw=5, focal_depth_km=10, analysis_radius_km=5, attenuation_profile="x")
    EarthquakeScreeningService.configure(fake, "s", config)
    assert sess.buildings_result is None and sess.infra_result is None
    assert sess.grid is None and sess.grid_meta is None and sess.shaking_cells == []
