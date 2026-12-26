"""Open-Meteo keyless global weather, air-quality, and heat-grid providers.

Licensing & attribution: CC BY 4.0 (https://open-meteo.com/en/license).
Provenance note: Open-Meteo returns gridded numerical weather/CAMS atmospheric
model outputs — NEVER mislabelled as physical ground-station VERIFIED readings.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any

import httpx

from app.geography.cache import LocalTTLCache
from app.schemas.environment import (
    AirQualityResponse,
    AirQualitySeriesPoint,
    EnvironmentalObservation,
    EnvironmentalStation,
    FreshnessType,
    HeatGridCell,
    TemperatureHeatResponse,
    WeatherHourlyPoint,
    WeatherResponse,
)

logger = logging.getLogger("mirror.environment.open_meteo")

OPEN_METEO_ATTRIBUTION = (
    "Weather & AQ data by Open-Meteo.com (CC BY 4.0; free tier is non-commercial use only; "
    "commercial use requires a paid plan)"
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _safe_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and math.isfinite(float(val)):
        return round(float(val), 2)
    return None


def classify_us_aqi(value: float | None) -> str | None:
    """Deterministic US EPA AQI category mapping (0-500 scale).

    Returns None when value is missing, non-finite, or negative.
    Do NOT apply this mapping to EEA European AQI.
    """
    if value is None or not math.isfinite(float(value)):
        return None
    aqi = int(round(float(value)))
    if aqi < 0:
        return None
    if aqi <= 50:
        return "Good"
    if aqi <= 100:
        return "Moderate"
    if aqi <= 150:
        return "Unhealthy for Sensitive Groups"
    if aqi <= 200:
        return "Unhealthy"
    if aqi <= 300:
        return "Very Unhealthy"
    if aqi <= 500:
        return "Hazardous"
    return "Hazardous (Above 500 Scale)"


def _match_hour_value(times: list[Any], values: list[Any], target_ts: str | None) -> float | None:
    """Return value at the hour matching target_ts (YYYY-MM-DDTHH), never blindly picking index 0."""
    if not values:
        return None
    if target_ts and times:
        target_hour = target_ts[:13]
        for i, ts in enumerate(times):
            if str(ts)[:13] == target_hour and i < len(values):
                return _safe_float(values[i])
    return None


def _is_future_iso(ts_str: str, current_ts: str | None) -> bool:
    if not current_ts:
        return False
    return ts_str > current_ts


def _coord_cache_key(prefix: str, lat: float, lon: float) -> str:
    # 0.02° ≈ 2.2 km quantization avoids redundant upstream calls during tiny camera pans.
    return f"{prefix}:{lat:.2f}:{lon:.2f}"


class OpenMeteoClient:
    """Shared async Open-Meteo fetcher with local TTL caching and stale fallback."""

    def __init__(
        self,
        *,
        weather_url: str = "https://api.open-meteo.com/v1/forecast",
        aq_url: str = "https://air-quality-api.open-meteo.com/v1/air-quality",
        timeout_seconds: float = 12.0,
        weather_cache: LocalTTLCache | None = None,
        aq_cache: LocalTTLCache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._weather_url = weather_url
        self._aq_url = aq_url
        self._timeout = timeout_seconds
        self._weather_cache = weather_cache
        self._aq_cache = aq_cache
        self._transport = transport

    async def _fetch_json(
        self,
        url: str,
        params: dict[str, Any],
        cache: LocalTTLCache | None,
        namespace: str,
        key: str,
    ) -> tuple[Any | None, bool, FreshnessType, str | None, str]:
        """Return (payload, cached, freshness, error_message, retrieved_at)."""
        now_iso = _now_iso()

        def _unwrap(raw: Any) -> tuple[Any, str]:
            if isinstance(raw, dict) and "_mirror_payload" in raw:
                return raw["_mirror_payload"], str(raw.get("_mirror_retrieved_at") or now_iso)
            return raw, now_iso

        if cache is not None:
            cached_val, is_stale = cache.get_with_meta(namespace, key, allow_stale=False)
            if cached_val is not None and not is_stale:
                unwrapped, orig_ret = _unwrap(cached_val)
                return unwrapped, True, "fresh", None, orig_ret

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout),
                headers={"User-Agent": "TERRAIN-DigitalTwin/0.5"},
                follow_redirects=True,
                transport=self._transport,
            ) as client:
                resp = await client.get(url, params=params)
        except httpx.TimeoutException as exc:
            logger.warning("Open-Meteo timeout for %s (%s): %s", key, url, exc)
            if cache is not None:
                stale = cache.get_stale(namespace, key)
                if stale is not None:
                    unwrapped, orig_ret = _unwrap(stale)
                    return unwrapped, True, "stale", "Provider timed out — showing stale cached data.", orig_ret
            return None, False, "unavailable", "Open-Meteo request timed out.", now_iso
        except httpx.HTTPError as exc:
            logger.warning("Open-Meteo HTTP error for %s (%s): %s", key, url, exc)
            if cache is not None:
                stale = cache.get_stale(namespace, key)
                if stale is not None:
                    unwrapped, orig_ret = _unwrap(stale)
                    return unwrapped, True, "stale", "Provider unreachable — showing stale cached data.", orig_ret
            return None, False, "unavailable", "Unable to reach Open-Meteo API.", now_iso

        if resp.status_code == 429:
            logger.warning("Open-Meteo rate limit (HTTP 429) for %s", key)
            if cache is not None:
                stale = cache.get_stale(namespace, key)
                if stale is not None:
                    unwrapped, orig_ret = _unwrap(stale)
                    return unwrapped, True, "stale", "Rate limit hit — showing stale cached data.", orig_ret
            return None, False, "unavailable", "Open-Meteo rate limit reached. Retry shortly.", now_iso

        if resp.status_code != 200:
            logger.warning("Open-Meteo returned HTTP %s for %s", resp.status_code, key)
            return None, False, "unavailable", f"Open-Meteo returned HTTP {resp.status_code}.", now_iso

        try:
            payload = resp.json()
        except ValueError:
            return None, False, "unavailable", "Open-Meteo returned invalid JSON.", now_iso

        if cache is not None:
            cache.set(
                namespace,
                key,
                {
                    "_mirror_payload": payload,
                    "_mirror_retrieved_at": now_iso,
                    "_mirror_source": url,
                    "_mirror_provenance": "estimated",
                },
            )
        return payload, False, "fresh", None, now_iso

    async def fetch_weather(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> WeatherResponse:
        key = _coord_cache_key("weather", lat, lon)
        params = {
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
            "current": (
                "temperature_2m,relative_humidity_2m,precipitation,"
                "wind_speed_10m,wind_direction_10m,surface_pressure,cloud_cover"
            ),
            "hourly": (
                "temperature_2m,relative_humidity_2m,precipitation,"
                "wind_speed_10m,wind_direction_10m,cloud_cover,soil_temperature_0cm"
            ),
            "past_days": 2,
            "forecast_days": 2,
            "timezone": "auto",
        }
        payload, cached, freshness, err, retrieved_at = await self._fetch_json(
            self._weather_url, params, self._weather_cache, "env_weather", key
        )
        if not isinstance(payload, dict):
            return WeatherResponse(
                available=False,
                location_name=location_name,
                lat=lat,
                lon=lon,
                provider="Open-Meteo Weather",
                attribution=OPEN_METEO_ATTRIBUTION,
                provenance="unavailable",
                freshness="unavailable",
                retrieved_at=retrieved_at,
                cached=cached,
                error=err or "Weather data unavailable.",
            )

        cur = payload.get("current") if isinstance(payload.get("current"), dict) else {}
        cur_time = str(cur.get("time")) if cur.get("time") else None
        obs_defs = [
            ("temperature_2m", "Air Temperature (2m)", "°C"),
            ("relative_humidity_2m", "Relative Humidity", "%"),
            ("precipitation", "Precipitation", "mm"),
            ("wind_speed_10m", "Wind Speed (10m)", "km/h"),
            ("wind_direction_10m", "Wind Direction (10m)", "°"),
            ("surface_pressure", "Surface Pressure", "hPa"),
            ("cloud_cover", "Cloud Cover", "%"),
        ]
        current_obs: list[EnvironmentalObservation] = []
        for field, label, unit in obs_defs:
            val = _safe_float(cur.get(field))
            current_obs.append(
                EnvironmentalObservation(
                    parameter=field,
                    label=label,
                    value=val,
                    unit=unit,
                    lat=round(float(payload.get("latitude", lat)), 4),
                    lon=round(float(payload.get("longitude", lon)), 4),
                    observation_time=cur_time,
                    retrieved_at=retrieved_at,
                    provider="Open-Meteo Weather",
                    source_id="open-meteo-forecast",
                    provenance="estimated" if val is not None else "unavailable",
                    freshness=freshness if val is not None else "unavailable",
                    is_forecast=False,
                    quality_note="Numerical weather model output (not a physical weather-station reading).",
                    resolution_km=9.0,
                    quality_status="modelled" if val is not None else "unavailable",
                    calibration_status="not_applicable_model" if val is not None else "unavailable",
                    source_fields={"api_field": field, "grid_latitude": payload.get("latitude"), "grid_longitude": payload.get("longitude")},
                )
            )

        hourly_raw = payload.get("hourly") if isinstance(payload.get("hourly"), dict) else {}
        times = hourly_raw.get("time") if isinstance(hourly_raw.get("time"), list) else []
        t2m = hourly_raw.get("temperature_2m") or []
        s0 = hourly_raw.get("soil_temperature_0cm") or []
        rh = hourly_raw.get("relative_humidity_2m") or []
        pr = hourly_raw.get("precipitation") or []
        ws = hourly_raw.get("wind_speed_10m") or []
        wd = hourly_raw.get("wind_direction_10m") or []
        cc = hourly_raw.get("cloud_cover") or []

        hourly: list[WeatherHourlyPoint] = []
        for i, ts in enumerate(times[:96]):
            ts_str = str(ts)
            hourly.append(
                WeatherHourlyPoint(
                    timestamp=ts_str,
                    is_forecast=_is_future_iso(ts_str, cur_time),
                    temperature_2m_c=_safe_float(t2m[i]) if i < len(t2m) else None,
                    surface_temperature_0cm_c=_safe_float(s0[i]) if i < len(s0) else None,
                    relative_humidity_pct=_safe_float(rh[i]) if i < len(rh) else None,
                    precipitation_mm=_safe_float(pr[i]) if i < len(pr) else None,
                    wind_speed_kph=_safe_float(ws[i]) if i < len(ws) else None,
                    wind_direction_deg=_safe_float(wd[i]) if i < len(wd) else None,
                    cloud_cover_pct=_safe_float(cc[i]) if i < len(cc) else None,
                )
            )

        warnings: list[str] = []
        if err:
            warnings.append(err)
        warnings.append("Open-Meteo provides ~9 km NWP model output (ESTIMATED), not physical weather-station sensors.")

        return WeatherResponse(
            available=True,
            location_name=location_name,
            lat=lat,
            lon=lon,
            timezone=str(payload.get("timezone")) if payload.get("timezone") else None,
            provider="Open-Meteo Weather",
            attribution=OPEN_METEO_ATTRIBUTION,
            provenance="estimated",
            freshness=freshness,
            observation_time=cur_time,
            retrieved_at=retrieved_at,
            cached=cached,
            current=current_obs,
            hourly=hourly,
            warnings=warnings,
        )

    async def fetch_air_quality(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> AirQualityResponse:
        key = _coord_cache_key("aq", lat, lon)
        params = {
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
            "current": "pm2_5,pm10,nitrogen_dioxide,sulphur_dioxide,carbon_monoxide,ozone,us_aqi,european_aqi",
            "hourly": "pm2_5,pm10,nitrogen_dioxide,sulphur_dioxide,carbon_monoxide,ozone",
            "past_days": 2,
            "forecast_days": 1,
            "timezone": "auto",
        }
        payload, cached, freshness, err, retrieved_at = await self._fetch_json(
            self._aq_url, params, self._aq_cache, "env_aq", key
        )
        if not isinstance(payload, dict):
            return AirQualityResponse(
                available=False,
                location_name=location_name,
                lat=lat,
                lon=lon,
                provider="Open-Meteo Air Quality (CAMS)",
                attribution=OPEN_METEO_ATTRIBUTION,
                provenance="unavailable",
                freshness="unavailable",
                retrieved_at=retrieved_at,
                cached=cached,
                error=err or "Air quality data unavailable.",
            )

        cur = payload.get("current") if isinstance(payload.get("current"), dict) else {}
        cur_time = str(cur.get("time")) if cur.get("time") else None
        g_lat = round(float(payload.get("latitude", lat)), 4)
        g_lon = round(float(payload.get("longitude", lon)), 4)

        pollutant_defs = [
            ("pm2_5", "PM2.5", "µg/m³"),
            ("pm10", "PM10", "µg/m³"),
            ("nitrogen_dioxide", "NO₂", "µg/m³"),
            ("sulphur_dioxide", "SO₂", "µg/m³"),
            ("carbon_monoxide", "CO", "µg/m³"),
            ("ozone", "O₃", "µg/m³"),
        ]
        pollutants: list[EnvironmentalObservation] = []
        for field, label, unit in pollutant_defs:
            val = _safe_float(cur.get(field))
            pollutants.append(
                EnvironmentalObservation(
                    parameter=field,
                    label=label,
                    value=val,
                    unit=unit,
                    lat=g_lat,
                    lon=g_lon,
                    observation_time=cur_time,
                    retrieved_at=retrieved_at,
                    provider="Open-Meteo Air Quality (CAMS)",
                    source_id="open-meteo-cams",
                    provenance="estimated" if val is not None else "unavailable",
                    freshness=freshness if val is not None else "unavailable",
                    is_forecast=False,
                    quality_note="CAMS regional atmospheric model estimate (~11–40 km resolution, not a physical ground monitor).",
                    resolution_km=11.0,
                    quality_status="modelled" if val is not None else "unavailable",
                    calibration_status="not_applicable_model" if val is not None else "unavailable",
                    source_fields={"api_field": field, "grid_latitude": payload.get("latitude"), "grid_longitude": payload.get("longitude")},
                )
            )

        pm25 = _safe_float(cur.get("pm2_5"))
        station = EnvironmentalStation(
            id=f"openmeteo-cams:{g_lat:.2f}:{g_lon:.2f}",
            name=f"{location_name or 'Area'} — CAMS Model Grid Point",
            station_type="air_quality_model",
            lat=g_lat,
            lon=g_lon,
            provider="Open-Meteo Air Quality (CAMS)",
            provenance="estimated",
            freshness=freshness,
            observation_time=cur_time,
            retrieved_at=retrieved_at,
            primary_parameter="pm2_5",
            primary_value=pm25,
            primary_unit="µg/m³",
            quality_status="modelled" if pm25 is not None else "unavailable",
            calibration_status="not_applicable_model",
            measurements=pollutants,
            attribution=OPEN_METEO_ATTRIBUTION,
            source_fields={"is_physical_station": False, "model": "CAMS", "grid_latitude": payload.get("latitude"), "grid_longitude": payload.get("longitude")},
        )

        hourly_raw = payload.get("hourly") if isinstance(payload.get("hourly"), dict) else {}
        times = hourly_raw.get("time") if isinstance(hourly_raw.get("time"), list) else []
        pm25_h = hourly_raw.get("pm2_5") or []
        pm10_h = hourly_raw.get("pm10") or []
        no2_h = hourly_raw.get("nitrogen_dioxide") or []
        so2_h = hourly_raw.get("sulphur_dioxide") or []
        co_h = hourly_raw.get("carbon_monoxide") or []
        o3_h = hourly_raw.get("ozone") or []

        history: list[AirQualitySeriesPoint] = []
        for i, ts in enumerate(times[:72]):
            ts_str = str(ts)
            history.append(
                AirQualitySeriesPoint(
                    timestamp=ts_str,
                    is_forecast=_is_future_iso(ts_str, cur_time),
                    pm2_5=_safe_float(pm25_h[i]) if i < len(pm25_h) else None,
                    pm10=_safe_float(pm10_h[i]) if i < len(pm10_h) else None,
                    nitrogen_dioxide=_safe_float(no2_h[i]) if i < len(no2_h) else None,
                    sulphur_dioxide=_safe_float(so2_h[i]) if i < len(so2_h) else None,
                    carbon_monoxide=_safe_float(co_h[i]) if i < len(co_h) else None,
                    ozone=_safe_float(o3_h[i]) if i < len(o3_h) else None,
                )
            )

        warnings: list[str] = []
        if err:
            warnings.append(err)
        warnings.append(
            "OpenAQ v3 ground-station monitors require an optional OPENAQ_API_KEY; showing Open-Meteo CAMS model estimates."
        )

        return AirQualityResponse(
            available=True,
            location_name=location_name,
            lat=lat,
            lon=lon,
            provider="Open-Meteo Air Quality (CAMS)",
            attribution=OPEN_METEO_ATTRIBUTION,
            provenance="estimated",
            freshness=freshness,
            observation_time=cur_time,
            retrieved_at=retrieved_at,
            cached=cached,
            us_aqi=_safe_float(cur.get("us_aqi")),
            us_aqi_category=classify_us_aqi(_safe_float(cur.get("us_aqi"))),
            european_aqi=_safe_float(cur.get("european_aqi")),
            pollutants=pollutants,
            stations=[station],
            history=history,
            warnings=warnings,
        )

    async def fetch_temperature_heat(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> TemperatureHeatResponse:
        # 3x3 regional comparison grid spaced by 0.04° (~4.4 km latitude spacing).
        step_deg = 0.04
        lats: list[float] = []
        lons: list[float] = []
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                lats.append(round(lat + dy * step_deg, 4))
                lons.append(round(lon + dx * step_deg, 4))

        key = _coord_cache_key("heatgrid", lat, lon)
        params = {
            "latitude": ",".join(str(x) for x in lats),
            "longitude": ",".join(str(x) for x in lons),
            "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,wind_direction_10m",
            "hourly": "soil_temperature_0cm",
            "forecast_days": 1,
            "timezone": "auto",
        }
        payload, cached, freshness, err, retrieved_at = await self._fetch_json(
            self._weather_url, params, self._weather_cache, "env_heat", key
        )
        items = payload if isinstance(payload, list) else ([payload] if isinstance(payload, dict) else [])
        if not items:
            return TemperatureHeatResponse(
                available=False,
                location_name=location_name,
                lat=lat,
                lon=lon,
                provider="Open-Meteo Grid (NWP)",
                attribution=OPEN_METEO_ATTRIBUTION,
                provenance="unavailable",
                freshness="unavailable",
                retrieved_at=retrieved_at,
                cached=cached,
                error=err or "Temperature grid unavailable.",
            )

        res_km = round(step_deg * 111.0, 1)
        cells: list[HeatGridCell] = []
        air_temps: list[float] = []
        cur_time: str | None = None
        center_air: EnvironmentalObservation | None = None
        center_surf: EnvironmentalObservation | None = None

        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            cur = item.get("current") if isinstance(item.get("current"), dict) else {}
            if cur_time is None and cur.get("time"):
                cur_time = str(cur.get("time"))
            air_t = _safe_float(cur.get("temperature_2m"))
            if air_t is not None:
                air_temps.append(air_t)
            h_raw = item.get("hourly") if isinstance(item.get("hourly"), dict) else {}
            h_times = h_raw.get("time") if isinstance(h_raw.get("time"), list) else []
            s_arr = h_raw.get("soil_temperature_0cm") if isinstance(h_raw.get("soil_temperature_0cm"), list) else []
            surf_t = _match_hour_value(h_times, s_arr, cur.get("time") or cur_time)
            c_lat = lats[idx] if idx < len(lats) else lat
            c_lon = lons[idx] if idx < len(lons) else lon
            cell = HeatGridCell(
                id=f"heat:{c_lat:.3f}:{c_lon:.3f}",
                lat=c_lat,
                lon=c_lon,
                half_size_deg=step_deg * 0.44,
                air_temp_c=air_t,
                surface_temp_0cm_c=surf_t,
                wind_speed_kph=_safe_float(cur.get("wind_speed_10m")),
                wind_direction_deg=_safe_float(cur.get("wind_direction_10m")),
                precipitation_mm=_safe_float(cur.get("precipitation")),
                relative_humidity_pct=_safe_float(cur.get("relative_humidity_2m")),
                resolution_km=res_km,
                provenance="estimated" if air_t is not None else "unavailable",
                freshness=freshness if air_t is not None else "unavailable",
            )
            cells.append(cell)
            if idx == len(items) // 2:
                center_air = EnvironmentalObservation(
                    parameter="temperature_2m",
                    label="Air temperature at 2 m",
                    value=air_t,
                    unit="°C",
                    lat=c_lat,
                    lon=c_lon,
                    observation_time=cur_time,
                    retrieved_at=retrieved_at,
                    provider="Open-Meteo Grid (NWP)",
                    source_id="open-meteo-air-2m",
                    provenance="estimated" if air_t is not None else "unavailable",
                    freshness=freshness if air_t is not None else "unavailable",
                    resolution_km=res_km,
                    quality_status="modelled" if air_t is not None else "unavailable",
                    calibration_status="not_applicable_model" if air_t is not None else "unavailable",
                    quality_note="Modelled near-surface air temperature at 2 m (not a physical thermometer reading).",
                    source_fields={"api_field": "temperature_2m"},
                )
                center_surf = EnvironmentalObservation(
                    parameter="soil_temperature_0cm",
                    label="Soil temperature at 0 cm",
                    value=surf_t,
                    unit="°C",
                    lat=c_lat,
                    lon=c_lon,
                    observation_time=cur_time,
                    retrieved_at=retrieved_at,
                    provider="Open-Meteo Grid (NWP)",
                    source_id="open-meteo-soil-0cm",
                    provenance="estimated" if surf_t is not None else "unavailable",
                    freshness=freshness if surf_t is not None else "unavailable",
                    resolution_km=res_km,
                    quality_status="modelled" if surf_t is not None else "unavailable",
                    calibration_status="not_applicable_model" if surf_t is not None else "unavailable",
                    quality_note="Modelled soil temperature at 0 cm depth — NOT satellite land-surface temperature (LST) and NOT air temperature at 2 m.",
                    source_fields={"api_field": "soil_temperature_0cm"},
                )

        warnings: list[str] = []
        if err:
            warnings.append(err)
        warnings.append(
            f"Grid spacing is ~{res_km} km (NWP model resolution). Building-level temperatures are intentionally not invented."
        )

        return TemperatureHeatResponse(
            available=len(cells) > 0,
            location_name=location_name,
            lat=lat,
            lon=lon,
            provider="Open-Meteo Grid (NWP)",
            attribution=OPEN_METEO_ATTRIBUTION,
            provenance="estimated",
            freshness=freshness,
            observation_time=cur_time,
            retrieved_at=retrieved_at,
            cached=cached,
            air_temperature_c=center_air,
            surface_temperature_c=center_surf,
            grid_resolution_km=res_km,
            grid_cells=cells,
            min_air_temp_c=min(air_temps) if air_temps else None,
            max_air_temp_c=max(air_temps) if air_temps else None,
            warnings=warnings,
        )
