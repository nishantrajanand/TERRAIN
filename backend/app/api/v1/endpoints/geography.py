"""Geography API endpoints: providers, search, locations, buildings, infrastructure, and sync."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import (
    get_geocoding_provider,
    get_geography_repository,
    get_geography_sync_service,
    get_location_store,
)
from app.core.config import Settings, get_settings
from app.geography.building_intelligence import (
    compute_nearby_infrastructure,
    get_cached_intelligence,
    normalize_building_intelligence,
    search_buildings,
)
from app.geography.config import get_geography_config
from app.geography.location_store import LocationStore
from app.geography.providers.base import GeocodingProvider
from app.geography.providers.openfreemap import OpenFreeMapTileProvider
from app.geography.repository import GeographyRepository
from app.geography.sync_service import GeographySyncService
from app.schemas.building_intelligence import (
    BuildingInspectRequest,
    BuildingIntelligenceRecord,
    BuildingProvenanceResponse,
    BuildingSearchRequest,
    BuildingSearchResponse,
    NearbyInfrastructureRequest,
    NearbyInfrastructureResponse,
)
from app.schemas.geography import (
    ActiveLocationState,
    AreaDataRequest,
    AreaDataResponse,
    BoundingBox,
    BuildingFeature,
    BuildingListResponse,
    GeocodeResponse,
    GeographySummaryResponse,
    InfrastructureListResponse,
    ProviderConfigResponse,
    SaveLocationRequest,
    VectorFeature,
)

router = APIRouter(prefix="/geography", tags=["Geography"])


def _optional_bbox(
    south: float | None,
    west: float | None,
    north: float | None,
    east: float | None,
) -> BoundingBox | None:
    vals = (south, west, north, east)
    if all(v is None for v in vals):
        return None
    if any(v is None for v in vals):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide all four bounding box parameters (south, west, north, east) together.",
        )
    try:
        return BoundingBox(south=south, west=west, north=north, east=east)  # type: ignore[arg-type]
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.get("/providers", response_model=ProviderConfigResponse, summary="Active geography providers")
async def read_providers(
    settings: Settings = Depends(get_settings),
) -> ProviderConfigResponse:
    """Return safe, non-secret provider metadata for initializing the CesiumJS map engine."""
    cfg = get_geography_config(settings)
    return ProviderConfigResponse(
        default_crs_epsg=cfg.default_crs_epsg,
        geocoding={
            "provider": cfg.geocoding_provider,
            "base_url": settings.nominatim_base_url,
            "min_interval_seconds": settings.nominatim_min_interval_seconds,
            "attribution": "© OpenStreetMap contributors (Nominatim)",
        },
        imagery={
            "provider": cfg.imagery_provider,
            "osm_tile_url": cfg.osm_tile_url,
            "osm_attribution": cfg.osm_attribution,
            "satellite_configured": bool(cfg.satellite_tile_url),
            "satellite_tile_url": cfg.satellite_tile_url,
            "satellite_attribution": cfg.satellite_attribution or None,
        },
        terrain={
            "provider": cfg.terrain_provider,
            "terrain_url": cfg.terrain_url,
            "cesium_ion_configured": cfg.cesium_ion_configured,
            "fallback": "ellipsoid",
        },
        vector_data={
            "provider": "overpass",
            "base_url": cfg.overpass_base_url,
            "endpoints": settings.overpass_endpoint_list,
            "max_retries": settings.overpass_max_retries,
            "max_area_km2": cfg.max_overpass_area_km2,
            "attribution": "© OpenStreetMap contributors (Overpass API)",
        },
        google_3d_tiles={
            "enabled": cfg.google_3d_tiles_enabled,
            "configured": cfg.google_3d_tiles_configured,
            "required": False,
            "note": (
                "Optional provider. Set GOOGLE_3D_TILES_ENABLED=true and "
                "GOOGLE_MAPS_3D_TILES_API_KEY in .env (never commit API keys)."
            ),
        },
        default_layer_visibility={
            "imagery": True,
            "terrain": True,
            "buildings": True,
            "roads": True,
            "railways": True,
            "bridges": True,
            "tunnels": True,
            "parks": True,
            "water": True,
            "facilities": True,
        },
        offline_cache_enabled=True,
        cache_ttl_seconds=settings.geo_cache_ttl_seconds,
    )


@router.get("/search", response_model=GeocodeResponse, summary="Search geographical locations")
async def search_locations(
    q: str = Query(..., min_length=1, max_length=200, description="City, town, address, or place"),
    limit: int = Query(default=6, ge=1, le=10),
    geocoder: GeocodingProvider = Depends(get_geocoding_provider),
) -> GeocodeResponse:
    """Resolve user search text into geographical candidates via configured geocoder."""
    return await geocoder.search(q, limit=limit)


@router.get("/location", response_model=ActiveLocationState, summary="Get saved location")
async def read_active_location(
    store: LocationStore = Depends(get_location_store),
) -> ActiveLocationState:
    return store.load()


@router.put("/location", response_model=ActiveLocationState, summary="Persist selected location")
async def save_active_location(
    payload: SaveLocationRequest,
    store: LocationStore = Depends(get_location_store),
) -> ActiveLocationState:
    return store.save(payload.location, camera=payload.camera)


@router.delete("/location", response_model=ActiveLocationState, summary="Clear active location")
async def clear_active_location(
    store: LocationStore = Depends(get_location_store),
) -> ActiveLocationState:
    return store.clear_active()


@router.post("/area-data", response_model=AreaDataResponse, summary="Load & sync OSM features in bbox")
async def fetch_area_data(
    payload: AreaDataRequest,
    sync_service: GeographySyncService = Depends(get_geography_sync_service),
) -> AreaDataResponse:
    """Fetch normalized buildings and infrastructure for bbox, persisting to PostGIS when available."""
    return await sync_service.sync_area(
        payload.bbox,
        max_features=payload.max_features,
        force_refresh=payload.force_refresh,
        persist_to_db=payload.persist_to_db,
    )


@router.post("/sync", response_model=AreaDataResponse, summary="Synchronize area into PostGIS")
async def sync_area_data(
    payload: AreaDataRequest,
    sync_service: GeographySyncService = Depends(get_geography_sync_service),
) -> AreaDataResponse:
    return await sync_service.sync_area(
        payload.bbox,
        max_features=payload.max_features,
        force_refresh=payload.force_refresh,
        persist_to_db=True,
    )


@router.post("/refresh", response_model=AreaDataResponse, summary="Force refresh area data")
async def refresh_area_data(
    payload: AreaDataRequest,
    sync_service: GeographySyncService = Depends(get_geography_sync_service),
) -> AreaDataResponse:
    return await sync_service.refresh_area(payload.bbox, max_features=payload.max_features)


@router.get("/buildings", response_model=BuildingListResponse, summary="Query persisted buildings")
async def list_buildings(
    south: float | None = Query(default=None, ge=-90.0, le=90.0),
    west: float | None = Query(default=None, ge=-180.0, le=180.0),
    north: float | None = Query(default=None, ge=-90.0, le=90.0),
    east: float | None = Query(default=None, ge=-180.0, le=180.0),
    category: str | None = Query(default=None, max_length=64),
    height_quality: str | None = Query(default=None, pattern="^(real|estimated)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    repo: GeographyRepository = Depends(get_geography_repository),
) -> BuildingListResponse:
    bbox = _optional_bbox(south, west, north, east)
    return repo.list_buildings(
        bbox=bbox,
        category=category,
        height_quality=height_quality,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/buildings/inspect",
    response_model=BuildingIntelligenceRecord,
    summary="Normalize building intelligence & provenance",
)
async def inspect_building(
    payload: BuildingInspectRequest,
) -> BuildingIntelligenceRecord:
    """Normalize metadata from any provider (OpenFreeMap, Re:Earth, Overpass, custom 3D Tiles)."""
    return normalize_building_intelligence(payload)


@router.post(
    "/buildings/search",
    response_model=BuildingSearchResponse,
    summary="Search buildings within loaded area or PostGIS",
)
async def search_building_records(
    payload: BuildingSearchRequest,
    repo: GeographyRepository = Depends(get_geography_repository),
) -> BuildingSearchResponse:
    """Search buildings by name, ID, or classification. Never pretends to search the entire world."""
    if payload.buildings:
        results, total = search_buildings(
            payload.buildings,
            query=payload.query,
            classification=payload.classification,
            provider=payload.provider,
            limit=payload.limit,
        )
        msg = (
            f"Found {total} match(es) within {len(payload.buildings)} loaded buildings."
            if total > 0
            else "No matching buildings in the currently loaded geographical area."
        )
        return BuildingSearchResponse(
            query=payload.query,
            classification=payload.classification,
            scope="loaded_area",
            indexed_count=len(payload.buildings),
            total_matches=total,
            results=results,
            message=msg,
        )

    # Optional PostGIS fallback when DB is configured and no inline loaded-area list was supplied.
    listing = repo.list_buildings(limit=500, offset=0)
    if not listing.database_connected:
        return BuildingSearchResponse(
            query=payload.query,
            classification=payload.classification,
            scope="loaded_area",
            indexed_count=0,
            total_matches=0,
            results=[],
            message="No loaded-area buildings provided and PostgreSQL/PostGIS is not configured.",
        )

    results, total = search_buildings(
        listing.items,
        query=payload.query,
        classification=payload.classification,
        provider="PostGIS",
        limit=payload.limit,
    )
    return BuildingSearchResponse(
        query=payload.query,
        classification=payload.classification,
        scope="postgis",
        indexed_count=len(listing.items),
        total_matches=total,
        results=results,
        message=(
            f"Found {total} match(es) in persisted PostGIS records (first {len(listing.items)} indexed)."
            if total > 0
            else "No matching buildings in persisted PostGIS records."
        ),
    )


@router.post(
    "/buildings/nearby-infrastructure",
    response_model=NearbyInfrastructureResponse,
    summary="Compute nearby & connected infrastructure for a building",
)
async def read_nearby_infrastructure(
    payload: NearbyInfrastructureRequest,
) -> NearbyInfrastructureResponse:
    """Calculate exact distances to real loaded infrastructure geometry with LRU caching."""
    osm_id = None
    if payload.building_id and payload.building_id.startswith("osm:"):
        raw = payload.building_id.removeprefix("osm:")
        if raw.isdigit():
            osm_id = int(raw)
    relations, cached = compute_nearby_infrastructure(
        payload.coordinates[0],
        payload.coordinates[1],
        payload.features,
        building_osm_id=osm_id,
        max_radius_m=payload.max_radius_m,
        limit_per_layer=payload.limit_per_layer,
    )
    return NearbyInfrastructureResponse(
        coordinates=payload.coordinates,
        max_radius_m=payload.max_radius_m,
        total_found=len(relations),
        relations=relations,
        cached=cached,
    )


@router.get(
    "/buildings/{building_id}/intelligence",
    response_model=BuildingIntelligenceRecord,
    summary="Get cached or persisted building intelligence",
)
async def read_building_intelligence(
    building_id: str,
    repo: GeographyRepository = Depends(get_geography_repository),
) -> BuildingIntelligenceRecord:
    cached = get_cached_intelligence(building_id)
    if cached is not None:
        return cached

    raw_osm = building_id.removeprefix("osm:").removeprefix("building:")
    if raw_osm.isdigit():
        db_ok, item, message = repo.get_building_by_osm_id(int(raw_osm))
        if db_ok and item is not None:
            return normalize_building_intelligence(
                BuildingInspectRequest(
                    provider=item.source,
                    attribution=item.attribution,
                    building_id=f"osm:{item.osm_id}",
                    osm_id=item.osm_id,
                    name=item.name,
                    coordinates=item.center,
                    polygon=item.polygon,
                    height_m=item.height_m,
                    height_source=item.height_source,
                    height_quality=item.height_quality,
                    levels=item.levels,
                    levels_quality=item.levels_quality,
                    address=item.address,
                    building_type=item.building_type,
                    roof_info=item.roof_info,
                    raw_tags=item.tags,
                )
            )
        if not db_ok:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Building '{building_id}' is not in the local intelligence cache and PostGIS is unconfigured.")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=message)
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Building '{building_id}' not found in local intelligence cache.")


@router.get(
    "/buildings/{building_id}/provenance",
    response_model=BuildingProvenanceResponse,
    summary="Get building metadata provenance & confidence statuses",
)
async def read_building_provenance(
    building_id: str,
    repo: GeographyRepository = Depends(get_geography_repository),
) -> BuildingProvenanceResponse:
    cached = get_cached_intelligence(building_id)
    if cached is not None:
        return BuildingProvenanceResponse(
            building_id=cached.building_id,
            id_is_stable=cached.id_is_stable,
            provider=cached.provider,
            source_attribution=cached.source_attribution,
            source_identifiers=cached.source_identifiers,
            provenance=cached.provenance,
            raw_tags=cached.raw_tags,
            cached=True,
        )
    rec = await read_building_intelligence(building_id, repo=repo)
    return BuildingProvenanceResponse(
        building_id=rec.building_id,
        id_is_stable=rec.id_is_stable,
        provider=rec.provider,
        source_attribution=rec.source_attribution,
        source_identifiers=rec.source_identifiers,
        provenance=rec.provenance,
        raw_tags=rec.raw_tags,
        cached=False,
    )


@router.get("/buildings/{osm_id}", response_model=BuildingFeature, summary="Get building by OSM ID")
async def read_building_detail(
    osm_id: int,
    repo: GeographyRepository = Depends(get_geography_repository),
) -> BuildingFeature:
    db_ok, item, message = repo.get_building_by_osm_id(osm_id)
    if not db_ok:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=message)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=message)
    return item


@router.get("/infrastructure", response_model=InfrastructureListResponse, summary="Query persisted infrastructure")
async def list_infrastructure(
    south: float | None = Query(default=None, ge=-90.0, le=90.0),
    west: float | None = Query(default=None, ge=-180.0, le=180.0),
    north: float | None = Query(default=None, ge=-90.0, le=90.0),
    east: float | None = Query(default=None, ge=-180.0, le=180.0),
    layer: str | None = Query(default=None, max_length=32),
    category: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    repo: GeographyRepository = Depends(get_geography_repository),
) -> InfrastructureListResponse:
    bbox = _optional_bbox(south, west, north, east)
    return repo.list_infrastructure(
        bbox=bbox,
        layer=layer,
        category=category,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/infrastructure/{osm_id}",
    response_model=VectorFeature,
    summary="Get infrastructure feature by OSM ID",
)
async def read_infrastructure_detail(
    osm_id: int,
    layer: str | None = Query(default=None, max_length=32),
    repo: GeographyRepository = Depends(get_geography_repository),
) -> VectorFeature:
    db_ok, item, message = repo.get_infrastructure_by_osm_id(osm_id, layer=layer)
    if not db_ok:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=message)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=message)
    return item


@router.get("/summary", response_model=GeographySummaryResponse, summary="Category counts and sync freshness")
async def read_geography_summary(
    repo: GeographyRepository = Depends(get_geography_repository),
) -> GeographySummaryResponse:
    return repo.get_summary()


_tile_provider_singleton: OpenFreeMapTileProvider | None = None


def _get_tile_provider(settings: Settings) -> OpenFreeMapTileProvider:
    global _tile_provider_singleton
    if _tile_provider_singleton is None:
        _tile_provider_singleton = OpenFreeMapTileProvider(
            cache_dir=Path(settings.geo_cache_dir),
            ttl_seconds=max(settings.geo_cache_ttl_seconds, 86400 * 7),
        )
    return _tile_provider_singleton


@router.get(
    "/tile/{z}/{x}/{y}",
    response_model=AreaDataResponse,
    summary="Stream global OpenFreeMap 3D building & vector tile",
)
async def fetch_global_vector_tile(
    z: int,
    x: int,
    y: int,
    max_buildings: int = Query(default=1400, ge=100, le=2500),
    settings: Settings = Depends(get_settings),
) -> AreaDataResponse:
    """Decode and cache a global z=12..14 OpenFreeMap vector tile with buildings & infrastructure."""
    if not (12 <= z <= 14):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Tile zoom level 'z' must be between 12 and 14.",
        )
    max_idx = (1 << z) - 1
    if not (0 <= x <= max_idx and 0 <= y <= max_idx):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Tile coordinates (x, y) must be within 0..{max_idx} for z={z}.",
        )
    return await _get_tile_provider(settings).get_tile(z, x, y, max_buildings=max_buildings)
