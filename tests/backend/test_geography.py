"""Tests for Step 1 geographical engine: geocoding, Overpass parsing, caching, and location store."""

from __future__ import annotations

import httpx

from app.api.deps import (
    get_geocoding_provider,
    get_location_store,
    get_vector_provider,
)
from app.geography.cache import LocalTTLCache
from app.geography.location_store import LocationStore
from app.geography.providers.nominatim import NominatimGeocodingProvider
from app.geography.providers.overpass import (
    OverpassVectorProvider,
    parse_height_meters,
    parse_levels,
    parse_overpass_elements,
)
from app.schemas.geography import BoundingBox


def test_height_and_levels_parsing():
    assert parse_height_meters("18") == 18.0
    assert parse_height_meters("24.5 m") == 24.5
    assert parse_height_meters("30 ft") == 9.14
    assert parse_height_meters("invalid") is None
    assert parse_height_meters("-5") is None
    assert parse_levels("4") == 4
    assert parse_levels("0") is None
    assert parse_levels("abc") is None


def test_geocoding_search_and_ambiguous_results(app, client, tmp_path):
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert "User-Agent" in request.headers
        return httpx.Response(
            200,
            json=[
                {
                    "place_id": 101,
                    "name": "Nashik",
                    "display_name": "Nashik, Maharashtra, India",
                    "type": "city",
                    "lat": "19.9975",
                    "lon": "73.7898",
                    "boundingbox": ["19.92", "20.08", "73.70", "73.88"],
                    "address": {"state": "Maharashtra", "country": "India", "country_code": "in"},
                    "importance": 0.72,
                },
                {
                    "place_id": 102,
                    "name": "Nashik",
                    "display_name": "Nashik District, Maharashtra, India",
                    "type": "administrative",
                    "lat": "20.00",
                    "lon": "73.80",
                    "address": {"state": "Maharashtra", "country": "India", "country_code": "in"},
                },
            ],
        )

    cache = LocalTTLCache(tmp_path / "cache", ttl_seconds=60)
    provider = NominatimGeocodingProvider(
        min_interval_seconds=0.0,
        cache=cache,
        transport=httpx.MockTransport(handler),
    )
    app.dependency_overrides[get_geocoding_provider] = lambda: provider
    try:
        first = client.get("/api/v1/geography/search?q=Nashik")
        second = client.get("/api/v1/geography/search?q=Nashik")
    finally:
        app.dependency_overrides.clear()

    assert first.status_code == 200
    body = first.json()
    assert body["ambiguous"] is True
    assert len(body["results"]) == 2
    assert body["results"][0]["country"] == "India"
    assert body["results"][0]["bbox"]["north"] == 20.08
    assert body["cached"] is False

    # Second call should be served from cache without hitting HTTP transport again.
    assert second.status_code == 200
    assert second.json()["cached"] is True
    assert calls == 1


def test_geocoding_network_error_returns_503(app, client):
    async def fail_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Offline", request=request)

    provider = NominatimGeocodingProvider(
        min_interval_seconds=0.0,
        transport=httpx.MockTransport(fail_handler),
    )
    app.dependency_overrides[get_geocoding_provider] = lambda: provider
    try:
        response = client.get("/api/v1/geography/search?q=Pune")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "geocoding_unavailable"


def test_geocoding_timeout_rate_limit_and_invalid_json(app, client):
    async def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Timed out", request=request)

    async def rate_limit_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="Too Many Requests")

    async def invalid_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not json</html>")

    cases = [
        (timeout_handler, "geocoding_timeout"),
        (rate_limit_handler, "geocoding_rate_limited"),
        (invalid_json_handler, "geocoding_invalid_response"),
    ]
    for handler, expected_code in cases:
        provider = NominatimGeocodingProvider(
            min_interval_seconds=0.0,
            transport=httpx.MockTransport(handler),
        )
        app.dependency_overrides[get_geocoding_provider] = lambda p=provider: p
        try:
            resp = client.get("/api/v1/geography/search?q=London")
        finally:
            app.dependency_overrides.clear()
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == expected_code


def test_location_persistence_save_load_clear(app, client, tmp_path):
    store = LocationStore(tmp_path / "app_state.json")
    app.dependency_overrides[get_location_store] = lambda: store
    try:
        initial = client.get("/api/v1/geography/location")
        assert initial.status_code == 200
        assert initial.json()["location"] is None

        saved = client.put(
            "/api/v1/geography/location",
            json={
                "location": {
                    "id": "nominatim:101",
                    "name": "Pune",
                    "display_name": "Pune, Maharashtra, India",
                    "place_type": "city",
                    "region": "Maharashtra",
                    "country": "India",
                    "country_code": "IN",
                    "lat": 18.5204,
                    "lon": 73.8567,
                    "source": "OpenStreetMap Nominatim",
                    "attribution": "© OpenStreetMap contributors",
                },
                "camera": {
                    "lat": 18.5204,
                    "lon": 73.8567,
                    "height_m": 2200,
                    "heading_deg": 0,
                    "pitch_deg": -42,
                    "roll_deg": 0,
                },
            },
        )
        assert saved.status_code == 200
        assert saved.json()["location"]["name"] == "Pune"
        assert len(saved.json()["recent_locations"]) == 1

        cleared = client.delete("/api/v1/geography/location")
        assert cleared.status_code == 200
        assert cleared.json()["location"] is None
        assert len(cleared.json()["recent_locations"]) == 1
    finally:
        app.dependency_overrides.clear()


def test_overpass_element_parsing_distinguishes_real_and_estimated_heights():
    bbox = BoundingBox(south=19.99, west=73.78, north=20.01, east=73.80)
    elements = [
        {
            "type": "way",
            "id": 1,
            "tags": {"building": "commercial", "name": "Tower A", "height": "42 m"},
            "geometry": [
                {"lon": 73.785, "lat": 19.995},
                {"lon": 73.786, "lat": 19.995},
                {"lon": 73.786, "lat": 19.996},
                {"lon": 73.785, "lat": 19.995},
            ],
        },
        {
            "type": "way",
            "id": 2,
            "tags": {"building": "residential", "building:levels": "5"},
            "geometry": [
                {"lon": 73.787, "lat": 19.995},
                {"lon": 73.788, "lat": 19.995},
                {"lon": 73.788, "lat": 19.996},
                {"lon": 73.787, "lat": 19.995},
            ],
        },
        {
            "type": "way",
            "id": 3,
            "tags": {"building": "yes"},
            "geometry": [
                {"lon": 73.789, "lat": 19.995},
                {"lon": 73.790, "lat": 19.995},
                {"lon": 73.790, "lat": 19.996},
                {"lon": 73.789, "lat": 19.995},
            ],
        },
        {
            "type": "way",
            "id": 4,
            "tags": {"highway": "primary", "name": "MG Road", "bridge": "yes"},
            "geometry": [
                {"lon": 73.785, "lat": 19.997},
                {"lon": 73.790, "lat": 19.997},
            ],
        },
        {
            "type": "way",
            "id": 5,
            "tags": {"railway": "rail"},
            "geometry": [
                {"lon": 73.785, "lat": 19.998},
                {"lon": 73.790, "lat": 19.998},
            ],
        },
        {
            "type": "way",
            "id": 6,
            "tags": {"leisure": "park", "name": "Central Park"},
            "geometry": [
                {"lon": 73.782, "lat": 19.992},
                {"lon": 73.784, "lat": 19.992},
                {"lon": 73.784, "lat": 19.994},
                {"lon": 73.782, "lat": 19.992},
            ],
        },
        {
            "type": "way",
            "id": 7,
            "tags": {"natural": "water", "name": "City Lake"},
            "geometry": [
                {"lon": 73.791, "lat": 19.992},
                {"lon": 73.793, "lat": 19.992},
                {"lon": 73.793, "lat": 19.994},
                {"lon": 73.791, "lat": 19.992},
            ],
        },
    ]

    parsed = parse_overpass_elements(elements, bbox)
    assert len(parsed.buildings) == 3
    by_id = {b.osm_id: b for b in parsed.buildings}
    assert by_id[1].height_quality == "real"
    assert by_id[1].height_m == 42.0
    assert by_id[2].height_quality == "estimated"
    assert by_id[2].height_source == "osm_levels_estimated"
    assert by_id[2].height_m == 16.0
    assert by_id[3].height_quality == "estimated"
    assert by_id[3].height_source == "default_estimated"

    assert len(parsed.roads) == 1
    assert len(parsed.bridges) == 1
    assert len(parsed.railways) == 1
    assert len(parsed.parks) == 1
    assert len(parsed.water) == 1
    assert any("estimated" in w for w in parsed.warnings)


def test_overpass_rejects_oversized_bbox(app, client):
    provider = OverpassVectorProvider(max_area_km2=16.0)
    app.dependency_overrides[get_vector_provider] = lambda: provider
    try:
        response = client.post(
            "/api/v1/geography/area-data",
            json={"bbox": {"south": 18.0, "west": 72.0, "north": 21.0, "east": 75.0}},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bbox_too_large"


def test_geography_providers_endpoint(client):
    response = client.get("/api/v1/geography/providers")
    assert response.status_code == 200
    data = response.json()
    assert data["geocoding"]["provider"] == "nominatim"
    assert data["vector_data"]["provider"] == "overpass"
    assert data["google_3d_tiles"]["required"] is False
    assert data["default_layer_visibility"]["buildings"] is True
