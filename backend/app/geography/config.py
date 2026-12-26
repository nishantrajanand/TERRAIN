"""Geographical data-source and provider configuration."""

from dataclasses import dataclass

from app.core.config import Settings


@dataclass(frozen=True)
class GeographyConfig:
    default_crs_epsg: int
    geocoding_provider: str
    imagery_provider: str
    osm_tile_url: str | None
    osm_attribution: str
    satellite_tile_url: str | None
    satellite_attribution: str
    terrain_provider: str
    terrain_url: str | None
    cesium_ion_configured: bool
    google_3d_tiles_enabled: bool
    google_3d_tiles_configured: bool
    overpass_base_url: str
    max_overpass_area_km2: float

    @property
    def tile_source_configured(self) -> bool:
        if self.imagery_provider == "satellite_xyz":
            return bool(self.satellite_tile_url or self.osm_tile_url)
        return bool(self.osm_tile_url)

    @property
    def tile_source_type(self) -> str:
        if self.imagery_provider == "satellite_xyz" and self.satellite_tile_url:
            return "satellite_xyz"
        if self.osm_tile_url:
            return "openstreetmap_raster"
        return "unconfigured"


def get_geography_config(settings: Settings) -> GeographyConfig:
    osm_url = settings.osm_tile_url.strip() or None
    sat_url = settings.satellite_tile_url.strip() or None
    terrain_url = settings.terrain_url.strip() or None

    return GeographyConfig(
        default_crs_epsg=settings.default_crs_epsg,
        geocoding_provider=settings.geocoding_provider,
        imagery_provider=settings.imagery_provider,
        osm_tile_url=osm_url,
        osm_attribution=settings.osm_attribution.strip() or "OpenStreetMap contributors",
        satellite_tile_url=sat_url,
        satellite_attribution=settings.satellite_attribution.strip(),
        terrain_provider=settings.terrain_provider,
        terrain_url=terrain_url,
        cesium_ion_configured=bool(settings.cesium_ion_token.strip()),
        google_3d_tiles_enabled=settings.google_3d_tiles_enabled,
        google_3d_tiles_configured=bool(
            settings.google_3d_tiles_enabled and settings.google_maps_3d_tiles_api_key.strip()
        ),
        overpass_base_url=settings.overpass_base_url.strip(),
        max_overpass_area_km2=settings.max_overpass_area_km2,
    )
