"""Step 2 backend tests: classification, Overpass retry/mirror/stale-cache, PostGIS repo, APIs."""

from __future__ import annotations

import time

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_geography_repository, get_geography_sync_service
from app.core.config import Settings
from app.database.base import Base
from app.database.session import DatabaseManager
from app.geography.cache import LocalTTLCache
from app.geography.classification import (
    classify_building,
    classify_facility,
    classify_road,
    extract_address,
    extract_roof_info,
)
from app.geography.providers.overpass import OverpassVectorProvider, parse_overpass_elements
from app.geography.repository import GeographyRepository
from app.geography.sync_service import GeographySyncService
from app.schemas.geography import BoundingBox


def _make_sqlite_db_manager(tmp_path) -> DatabaseManager:
    db_file = tmp_path / "test_step2.db"
    settings = Settings(database_url=f"sqlite:///{db_file}")
    manager = DatabaseManager(settings)
    engine = manager.get_engine()
    assert engine is not None
    Base.metadata.create_all(engine)
    return manager


def test_building_classification_uses_evidence_only():
    assert classify_building({"building": "apartments"}) == "residential"
    assert classify_building({"building": "yes", "building:use": "office"}) == "office"
    assert classify_building({"building": "yes", "amenity": "hospital"}) == "healthcare"
    assert classify_building({"building": "yes", "amenity": "school"}) == "educational"
    assert classify_building({"building": "yes", "shop": "supermarket"}) == "retail"
    assert classify_building({"building": "temple"}) == "religious"
    assert classify_building({"building": "warehouse"}) == "warehouse"
    assert classify_building({"building": "parking"}) == "parking"
    # Generic building=yes with no supporting tag MUST remain unknown
    assert classify_building({"building": "yes"}) == "unknown"


def test_address_roof_road_and_facility_classification():
    assert extract_address({"addr:housenumber": "12", "addr:street": "MG Road", "addr:city": "Nashik"}) == "12 MG Road, Nashik"
    assert extract_address({}) is None
    assert extract_roof_info({"roof:shape": "gabled", "roof:material": "tile"}) == {"shape": "gabled", "material": "tile"}
    assert classify_road("motorway") == "motorway"
    assert classify_road("primary_link") == "primary"
    assert classify_road("living_street") == "residential"
    assert classify_road("footway") == "pedestrian"
    assert classify_road("track") == "service"
    assert classify_facility({"aeroway": "aerodrome"}) == "airport"
    assert classify_facility({"railway": "station"}) == "railway_station"
    assert classify_facility({"amenity": "bus_station"}) == "bus_station"
    assert classify_facility({"amenity": "hospital"}) == "hospital"
    assert classify_facility({"power": "substation"}) == "power"
    assert classify_facility({"man_made": "water_tower"}) == "water_infrastructure"
    assert classify_facility({"amenity": "waste_disposal"}) == "waste"
    assert classify_facility({"amenity": "bench"}) is None


def test_overpass_retries_and_mirror_fallback(tmp_path):
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        # First endpoint returns HTTP 502 (Bad Gateway)
        if "primary.overpass" in str(request.url):
            return httpx.Response(502, text="Bad Gateway")
        # Fallback mirror succeeds
        return httpx.Response(
            200,
            json={
                "elements": [
                    {
                        "type": "way",
                        "id": 9001,
                        "tags": {"building": "commercial", "height": "28 m", "name": "Mirror Plaza"},
                        "geometry": [
                            {"lon": 73.78, "lat": 19.99},
                            {"lon": 73.781, "lat": 19.99},
                            {"lon": 73.781, "lat": 19.991},
                            {"lon": 73.78, "lat": 19.99},
                        ],
                    }
                ]
            },
        )

    cache = LocalTTLCache(tmp_path / "cache", ttl_seconds=60)
    provider = OverpassVectorProvider(
        base_url="https://primary.overpass/api/interpreter",
        fallback_urls=["https://mirror.overpass/api/interpreter"],
        max_retries=1,
        retry_backoff_seconds=0.01,
        cache=cache,
        transport=httpx.MockTransport(handler),
    )
    bbox = BoundingBox(south=19.98, west=73.77, north=20.00, east=73.79)
    import asyncio

    result = asyncio.run(provider.fetch_area(bbox))
    assert result.data_origin == "live"
    assert result.provider_endpoint == "https://mirror.overpass/api/interpreter"
    assert len(result.buildings) == 1
    assert result.buildings[0].category == "commercial"
    assert any("primary.overpass" in u for u in calls)
    assert any("mirror.overpass" in u for u in calls)


def test_overpass_stale_cache_fallback_when_all_endpoints_502(tmp_path):
    cache = LocalTTLCache(tmp_path / "cache", ttl_seconds=60)
    bbox = BoundingBox(south=19.98, west=73.77, north=20.00, east=73.79)
    cache_key = f"{bbox.rounded_key(3)}:1800"

    seed = parse_overpass_elements(
        [
            {
                "type": "way",
                "id": 42,
                "tags": {"building": "school", "name": "City School", "building:levels": "3"},
                "geometry": [
                    {"lon": 73.78, "lat": 19.99},
                    {"lon": 73.781, "lat": 19.99},
                    {"lon": 73.781, "lat": 19.991},
                    {"lon": 73.78, "lat": 19.99},
                ],
            }
        ],
        bbox,
    )
    # Write directly as already-expired cache entry.
    cache._ttl_seconds = -1
    cache.set("osm", cache_key, seed.model_dump(mode="json"))
    cache._ttl_seconds = 60
    assert cache.get("osm", cache_key) is None

    async def always_502(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="Bad Gateway")

    provider = OverpassVectorProvider(
        base_url="https://down1.overpass/api/interpreter",
        fallback_urls=["https://down2.overpass/api/interpreter"],
        max_retries=0,
        retry_backoff_seconds=0.01,
        cache=cache,
        transport=httpx.MockTransport(always_502),
    )

    import asyncio

    result = asyncio.run(provider.fetch_area(bbox))
    assert result.data_origin == "stale_cache"
    assert result.cached is True
    assert len(result.buildings) == 1
    assert any("stale cached data" in w.lower() for w in result.warnings)


def test_overpass_parsing_tunnels_facilities_and_deduplication():
    bbox = BoundingBox(south=19.98, west=73.77, north=20.00, east=73.79)
    elements = [
        {
            "type": "way",
            "id": 10,
            "tags": {"building": "yes", "addr:street": "Main St"},
            "geometry": [
                {"lon": 73.78, "lat": 19.99},
                {"lon": 73.781, "lat": 19.99},
                {"lon": 73.781, "lat": 19.991},
                {"lon": 73.78, "lat": 19.99},
            ],
        },
        # Duplicate OSM building ID
        {
            "type": "way",
            "id": 10,
            "tags": {"building": "yes"},
            "geometry": [
                {"lon": 73.78, "lat": 19.99},
                {"lon": 73.781, "lat": 19.99},
                {"lon": 73.781, "lat": 19.991},
                {"lon": 73.78, "lat": 19.99},
            ],
        },
        {
            "type": "way",
            "id": 20,
            "tags": {
                "highway": "secondary",
                "tunnel": "yes",
                "lanes": "4",
                "surface": "asphalt",
                "maxspeed": "50",
            },
            "geometry": [{"lon": 73.78, "lat": 19.992}, {"lon": 73.782, "lat": 19.992}],
        },
        {
            "type": "way",
            "id": 21,
            "tags": {"railway": "rail", "usage": "main", "electrified": "contact_line"},
            "geometry": [{"lon": 73.78, "lat": 19.993}, {"lon": 73.785, "lat": 19.993}],
        },
        {
            "type": "node",
            "id": 30,
            "lon": 73.783,
            "lat": 19.994,
            "tags": {"amenity": "hospital", "name": "District Hospital"},
        },
    ]

    parsed = parse_overpass_elements(elements, bbox)
    assert len(parsed.buildings) == 1
    assert parsed.buildings[0].category == "unknown"
    assert parsed.buildings[0].address == "Main St"
    assert len(parsed.tunnels) == 1
    assert parsed.roads[0].lanes == 4
    assert parsed.roads[0].maxspeed == "50"
    assert parsed.roads[0].is_tunnel is True
    assert parsed.railways[0].electrified == "contact_line"
    assert len(parsed.facilities) == 1
    assert parsed.facilities[0].category == "hospital"
    assert parsed.building_category_counts == {"unknown": 1}


def test_repository_upsert_dedup_spatial_query_and_refresh(app, client, tmp_path):
    manager = _make_sqlite_db_manager(tmp_path)
    repo = GeographyRepository(manager)
    bbox = BoundingBox(south=19.98, west=73.77, north=20.00, east=73.79)
    sample = parse_overpass_elements(
        [
            {
                "type": "way",
                "id": 500,
                "tags": {"building": "hospital", "name": "General Hospital", "height": "22"},
                "geometry": [
                    {"lon": 73.78, "lat": 19.99},
                    {"lon": 73.781, "lat": 19.99},
                    {"lon": 73.781, "lat": 19.991},
                    {"lon": 73.78, "lat": 19.99},
                ],
            },
            {
                "type": "way",
                "id": 600,
                "tags": {"highway": "primary", "name": "Ring Road", "surface": "asphalt"},
                "geometry": [{"lon": 73.78, "lat": 19.991}, {"lon": 73.782, "lat": 19.991}],
            },
        ],
        bbox,
    )

    first_sync = repo.upsert_area_data(sample)
    assert first_sync.persisted is True
    assert first_sync.buildings_inserted == 1
    assert first_sync.infrastructure_inserted == 1

    # Re-syncing identical OSM IDs updates instead of duplicating.
    second_sync = repo.upsert_area_data(sample)
    assert second_sync.buildings_inserted == 0
    assert second_sync.buildings_updated == 1
    assert second_sync.infrastructure_inserted == 0
    assert second_sync.infrastructure_updated == 1

    app.dependency_overrides[get_geography_repository] = lambda: repo
    try:
        b_list = client.get("/api/v1/geography/buildings?category=healthcare&south=19.98&west=73.77&north=20.00&east=73.79")
        assert b_list.status_code == 200
        assert b_list.json()["total"] == 1
        assert b_list.json()["items"][0]["name"] == "General Hospital"

        b_detail = client.get("/api/v1/geography/buildings/500")
        assert b_detail.status_code == 200
        assert b_detail.json()["height_quality"] == "real"

        infra_list = client.get("/api/v1/geography/infrastructure?layer=roads&category=primary")
        assert infra_list.status_code == 200
        assert infra_list.json()["total"] == 1

        summary = client.get("/api/v1/geography/summary")
        assert summary.status_code == 200
        s_data = summary.json()
        assert s_data["total_buildings"] == 1
        assert s_data["real_height_buildings"] == 1
        assert s_data["building_categories"] == {"healthcare": 1}
        assert s_data["synced_regions_count"] == 2

        invalid_bbox = client.get("/api/v1/geography/buildings?south=20.0")
        assert invalid_bbox.status_code == 422
    finally:
        app.dependency_overrides.clear()

    deleted_ok, b_del, i_del, _ = repo.delete_area(bbox)
    assert deleted_ok is True
    assert b_del == 1
    assert i_del == 1
    manager.dispose()
