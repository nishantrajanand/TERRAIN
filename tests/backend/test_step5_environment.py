"""Automated tests for Step 5: Environmental Intelligence & Monitoring."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.environment.ai_tools import answer_environment_query
from app.environment.providers.noise import DefaultNoiseProvider
from app.environment.providers.open_meteo import OpenMeteoClient, classify_us_aqi
from app.environment.providers.openaq import OpenAQv3Provider
from app.environment.service import EnvironmentService
from app.geography.cache import LocalTTLCache
from app.main import app


SAMPLE_WEATHER_PAYLOAD = {
    "latitude": 18.52,
    "longitude": 73.85,
    "timezone": "Asia/Kolkata",
    "current": {
        "time": "2026-12-23T12:00",
        "temperature_2m": 28.4,
        "relative_humidity_2m": 46,
        "precipitation": 0.0,
        "wind_speed_10m": 11.2,
        "wind_direction_10m": 270,
        "surface_pressure": 1013.5,
        "cloud_cover": 22,
    },
    "hourly": {
        "time": [
            "2026-12-23T11:00",
            "2026-12-23T12:00",
            "2026-12-23T13:00",
        ],
        "temperature_2m": [27.0, 28.4, 29.8],
        "soil_temperature_0cm": [31.5, 34.2, 35.9],
        "relative_humidity_2m": [50, 46, 42],
        "precipitation": [0.0, 0.0, 1.4],
        "wind_speed_10m": [9.5, 11.2, 13.0],
        "wind_direction_10m": [265, 270, 275],
        "cloud_cover": [20, 22, 35],
    },
}

SAMPLE_AQ_PAYLOAD = {
    "latitude": 18.52,
    "longitude": 73.85,
    "current": {
        "time": "2026-12-23T12:00",
        "pm2_5": 38.2,
        "pm10": 72.5,
        "nitrogen_dioxide": 24.1,
        "sulphur_dioxide": 9.8,
        "carbon_monoxide": 410.0,
        "ozone": 61.3,
        "us_aqi": 108,
        "european_aqi": 56,
    },
    "hourly": {
        "time": [
            "2026-12-23T11:00",
            "2026-12-23T12:00",
            "2026-12-23T13:00",
        ],
        "pm2_5": [35.0, 38.2, 40.1],
        "pm10": [68.0, 72.5, 75.0],
        "nitrogen_dioxide": [22.0, 24.1, 25.0],
        "sulphur_dioxide": [9.0, 9.8, 10.1],
        "carbon_monoxide": [390.0, 410.0, 420.0],
        "ozone": [55.0, 61.3, 64.0],
    },
}


def _make_heat_grid_payload() -> list[dict]:
    items = []
    for i in range(9):
        items.append(
            {
                "current": {
                    "time": "2026-12-23T12:00",
                    "temperature_2m": 27.0 + i * 0.4,
                    "relative_humidity_2m": 45,
                    "precipitation": 0.0,
                    "wind_speed_10m": 10.0 + i * 0.2,
                    "wind_direction_10m": 260 + i,
                },
                "hourly": {
                    "time": ["2026-12-23T00:00", "2026-12-23T12:00"],
                    "soil_temperature_0cm": [18.0 + i * 0.1, 31.0 + i * 0.5],
                },
            }
        )
    return items


def _mock_transport(*, fail_aq: bool = False, fail_weather: bool = False) -> tuple[httpx.MockTransport, dict[str, int]]:
    calls = {"weather": 0, "aq": 0, "heat": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "air-quality-api" in url:
            calls["aq"] += 1
            if fail_aq:
                return httpx.Response(503, json={"error": "upstream down"})
            return httpx.Response(200, json=SAMPLE_AQ_PAYLOAD)
        if "," in request.url.params.get("latitude", ""):
            calls["heat"] += 1
            if fail_weather:
                raise httpx.ConnectTimeout("timeout")
            return httpx.Response(200, json=_make_heat_grid_payload())
        calls["weather"] += 1
        if fail_weather:
            raise httpx.ConnectTimeout("timeout")
        return httpx.Response(200, json=SAMPLE_WEATHER_PAYLOAD)

    return httpx.MockTransport(handler), calls


def test_open_meteo_weather_aq_heat_provenance_and_forecast_flag(tmp_path: Path):
    transport, calls = _mock_transport()
    w_cache = LocalTTLCache(tmp_path / "env", ttl_seconds=600)
    aq_cache = LocalTTLCache(tmp_path / "env", ttl_seconds=600)
    client = OpenMeteoClient(weather_cache=w_cache, aq_cache=aq_cache, transport=transport)

    async def run():
        weather = await client.fetch_weather(18.52, 73.85, location_name="Pune")
        aq = await client.fetch_air_quality(18.52, 73.85, location_name="Pune")
        heat = await client.fetch_temperature_heat(18.52, 73.85, location_name="Pune")
        return weather, aq, heat

    weather, aq, heat = asyncio.run(run())

    assert weather.available is True
    assert weather.provenance == "estimated"
    assert weather.freshness == "fresh"
    assert weather.cached is False
    assert weather.hourly[0].is_forecast is False
    assert weather.hourly[1].is_forecast is False
    assert weather.hourly[2].is_forecast is True

    assert aq.available is True
    assert aq.provenance == "estimated"
    assert aq.us_aqi == 108
    assert aq.us_aqi_category == "Unhealthy for Sensitive Groups"
    assert aq.european_aqi == 56
    assert "separate scale" in aq.european_aqi_note
    assert len(aq.stations) == 1
    assert aq.stations[0].provenance == "estimated"
    pm25 = next(p for p in aq.pollutants if p.parameter == "pm2_5")
    assert pm25.value == 38.2
    assert pm25.unit == "µg/m³"

    assert heat.available is True
    assert heat.provenance == "estimated"
    assert len(heat.grid_cells) == 9
    assert heat.air_temperature_c is not None
    assert heat.surface_temperature_c is not None
    assert heat.air_temperature_c.parameter == "temperature_2m"
    assert heat.surface_temperature_c.parameter == "soil_temperature_0cm"
    assert heat.surface_temperature_c.label == "Soil temperature at 0 cm"
    # Must align with cur_time hour (12:00 -> center idx 4: 33.0), NOT index 0 (00:00 -> 18.4)!
    assert heat.surface_temperature_c.value == pytest.approx(33.0)
    assert "NOT satellite land-surface temperature" in (heat.surface_temperature_c.quality_note or "")
    assert heat.min_air_temp_c == pytest.approx(27.0)
    assert heat.max_air_temp_c == pytest.approx(30.2)
    assert calls == {"weather": 1, "aq": 1, "heat": 1}


def test_open_meteo_cache_hit_and_stale_fallback_on_timeout(tmp_path: Path):
    transport_ok, calls_ok = _mock_transport()
    w_cache = LocalTTLCache(tmp_path / "env", ttl_seconds=600)
    aq_cache = LocalTTLCache(tmp_path / "env", ttl_seconds=600)
    client_ok = OpenMeteoClient(weather_cache=w_cache, aq_cache=aq_cache, transport=transport_ok)

    # First call populates cache; second call hits fresh cache without upstream call.
    async def run_cache():
        first = await client_ok.fetch_weather(18.52, 73.85, location_name="Pune")
        second = await client_ok.fetch_weather(18.52, 73.85, location_name="Pune")
        return first, second

    first, second = asyncio.run(run_cache())
    assert first.cached is False
    assert second.cached is True
    assert second.freshness == "fresh"
    assert calls_ok["weather"] == 1

    # Manually expire the disk cache entry and verify timeout falls back to stale data.
    cache_files = list((tmp_path / "env" / "env_weather").glob("*.json"))
    assert len(cache_files) == 1
    envelope = json.loads(cache_files[0].read_text(encoding="utf-8"))
    envelope["expires_at"] = time.time() - 60
    cache_files[0].write_text(json.dumps(envelope), encoding="utf-8")

    # Fresh LocalTTLCache pointing at expired disk entry + failing transport -> stale fallback.
    expired_cache = LocalTTLCache(tmp_path / "env", ttl_seconds=600)
    transport_fail, _ = _mock_transport(fail_weather=True)
    client_fail = OpenMeteoClient(weather_cache=expired_cache, aq_cache=aq_cache, transport=transport_fail)

    stale_res = asyncio.run(client_fail.fetch_weather(18.52, 73.85, location_name="Pune"))
    assert stale_res.available is True
    assert stale_res.cached is True
    assert stale_res.freshness == "stale"
    assert stale_res.provenance == "estimated"
    assert stale_res.retrieved_at == first.retrieved_at


def test_provider_failure_isolation_aq_down_weather_still_available(tmp_path: Path):
    transport, _ = _mock_transport(fail_aq=True, fail_weather=False)
    settings = Settings(geo_cache_dir=str(tmp_path))
    om = OpenMeteoClient(
        weather_cache=LocalTTLCache(tmp_path / "env", ttl_seconds=600),
        aq_cache=LocalTTLCache(tmp_path / "env", ttl_seconds=600),
        transport=transport,
    )
    service = EnvironmentService(settings=settings, open_meteo=om)

    analytics = asyncio.run(service.get_analytics(18.52, 73.85, location_name="Pune"))
    assert analytics.air_quality.available is False
    assert analytics.air_quality.provenance == "unavailable"
    assert analytics.weather.available is True
    assert analytics.temperature.available is True
    assert analytics.noise.available is False
    assert "air_quality" in analytics.unavailable_domains
    assert "noise" in analytics.unavailable_domains
    assert "weather" not in analytics.unavailable_domains


def test_openaq_unset_and_noise_honest_unavailable():
    openaq = OpenAQv3Provider(api_key="")
    assert openaq.configured is False
    assert asyncio.run(openaq.fetch_stations(18.52, 73.85)) == []

    noise = asyncio.run(DefaultNoiseProvider().fetch_noise(40.71, -74.00, location_name="New York"))
    assert noise.available is False
    assert noise.provenance == "unavailable"
    assert noise.freshness == "unavailable"
    assert noise.stations == []
    assert "311" in noise.note

    # Source-reported OpenAQ v3 station must NOT be upgraded to verified/calibrated automatically.
    def _openaq_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": 999,
                        "name": "Test Station",
                        "coordinates": {"latitude": 18.52, "longitude": 73.85},
                        "datetimeLast": {"utc": "2026-12-23T11:00:00Z"},
                        "sensors": [
                            {"id": 12, "parameter": {"name": "pm25", "displayName": "PM2.5", "units": "µg/m³"}}
                        ],
                    }
                ]
            },
        )

    openaq_keyed = OpenAQv3Provider(api_key="test-key", transport=httpx.MockTransport(_openaq_handler))
    stations = asyncio.run(openaq_keyed.fetch_stations(18.52, 73.85))
    assert len(stations) == 1
    assert stations[0].provenance == "source_reported"
    assert stations[0].quality_status == "unvalidated"
    assert stations[0].calibration_status == "unknown"


def test_environment_ai_tools_deterministic_grounding(tmp_path: Path):
    transport, _ = _mock_transport()
    settings = Settings(geo_cache_dir=str(tmp_path), ollama_enabled=False)
    om = OpenMeteoClient(
        weather_cache=LocalTTLCache(tmp_path / "env", ttl_seconds=600),
        aq_cache=LocalTTLCache(tmp_path / "env", ttl_seconds=600),
        transport=transport,
    )
    service = EnvironmentService(settings=settings, open_meteo=om)

    aq_q = asyncio.run(
        answer_environment_query(service, settings, prompt="What is the air quality?", lat=18.52, lon=73.85, location_name="Pune", use_ollama=False)
    )
    assert aq_q.tool_called == "get_air_quality"
    assert aq_q.provenance == "estimated"
    assert "38.2" in aq_q.summary
    assert "Unhealthy for Sensitive Groups" in aq_q.summary
    assert aq_q.tool_result["us_aqi_category"] == "Unhealthy for Sensitive Groups"

    w_q = asyncio.run(
        answer_environment_query(service, settings, prompt="Is it going to rain or be windy?", lat=18.52, lon=73.85, location_name="Pune", use_ollama=False)
    )
    assert w_q.tool_called == "get_weather"
    assert "28.4" in w_q.summary

    n_q = asyncio.run(
        answer_environment_query(service, settings, prompt="What are the noise decibel levels?", lat=18.52, lon=73.85, location_name="Pune", use_ollama=False)
    )
    assert n_q.tool_called == "get_noise_status"
    assert n_q.provenance == "unavailable"
    assert "UNAVAILABLE" in n_q.summary

    s_q = asyncio.run(
        answer_environment_query(service, settings, prompt="Which station has the highest PM2.5?", lat=18.52, lon=73.85, location_name="Pune", use_ollama=False)
    )
    assert s_q.tool_called == "get_highest_pm25_station"
    assert "38.2" in s_q.summary

    p_q = asyncio.run(
        answer_environment_query(service, settings, prompt="Are these readings physical sensor measurements?", lat=18.52, lon=73.85, location_name="Pune", use_ollama=False)
    )
    assert p_q.provenance == "estimated"
    assert "NOT physical sensor" in p_q.summary

    t_q = asyncio.run(
        answer_environment_query(service, settings, prompt="What is the difference between the air temperature and soil temperature?", lat=18.52, lon=73.85, location_name="Pune", use_ollama=False)
    )
    assert t_q.tool_called == "get_temperature_heat"
    assert "air temperature at 2 m" in t_q.summary
    assert "soil temperature at 0 cm" in t_q.summary
    assert "LST, UNAVAILABLE" in t_q.summary


@pytest.mark.parametrize(
    "aqi,expected",
    [
        (None, None),
        (-5, None),
        (0, "Good"),
        (50, "Good"),
        (51, "Moderate"),
        (100, "Moderate"),
        (101, "Unhealthy for Sensitive Groups"),
        (150, "Unhealthy for Sensitive Groups"),
        (151, "Unhealthy"),
        (200, "Unhealthy"),
        (201, "Very Unhealthy"),
        (300, "Very Unhealthy"),
        (301, "Hazardous"),
        (500, "Hazardous"),
        (float("nan"), None),
    ],
)
def test_us_aqi_category_boundaries(aqi, expected):
    assert classify_us_aqi(aqi) == expected


def test_environment_api_endpoints_and_validation_and_regressions():
    client = TestClient(app)

    status = client.get("/api/v1/environment/status")
    assert status.status_code == 200
    body = status.json()
    assert body["module"] == "environment"
    provider_ids = {p["id"]: p for p in body["providers"]}
    assert provider_ids["open_meteo_weather"]["status"] == "available"
    assert provider_ids["open_meteo_aq"]["status"] == "available"
    assert provider_ids["openaq_v3"]["status"] in ("key_unset", "available")
    assert provider_ids["noise_monitoring"]["status"] == "unavailable"

    # Coordinate validation returns 422
    bad = client.get("/api/v1/environment/weather?lat=120&lon=73.85")
    assert bad.status_code == 422

    # Noise endpoint always returns honest UNAVAILABLE state
    noise = client.get("/api/v1/environment/noise?lat=18.52&lon=73.85&location_name=Pune")
    assert noise.status_code == 200
    assert noise.json()["available"] is False
    assert noise.json()["provenance"] == "unavailable"

    # Step 3 & Step 4 regressions stay intact
    traffic = client.get("/api/v1/traffic/status")
    assert traffic.status_code == 200
    inspect = client.post(
        "/api/v1/geography/buildings/inspect",
        json={
            "provider": "OpenFreeMap",
            "attribution": "© OSM",
            "building_id": "test-b1",
            "coordinates": [73.85, 18.52],
            "height_m": 12.0,
            "height_source": "osm_height",
            "raw_tags": {"building": "office"},
        },
    )
    assert inspect.status_code == 200
