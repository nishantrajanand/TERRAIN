"""Approved local AI tool integration for Environmental Intelligence (Ollama optional)."""

from __future__ import annotations

import json
from typing import Any

from app.core.config import Settings
from app.environment.service import EnvironmentService
from app.intelligence.model_manager import is_model_installed
from app.intelligence.ollama_client import OllamaClient, OllamaError
from app.schemas.ai import ChatMessage
from app.schemas.environment import EnvironmentAIQueryResponse, ProvenanceType


async def _dispatch_env_tool(
    service: EnvironmentService,
    prompt: str,
    lat: float,
    lon: float,
    location_name: str | None,
) -> tuple[str, ProvenanceType, dict[str, Any], str]:
    p = prompt.lower()
    place = location_name or f"({lat:.3f}, {lon:.3f})"

    if any(k in p for k in ("physical", "sensor", "calibration", "calibrated monitor", "real station", "ground station")):
        aq = await service.get_air_quality(lat, lon, location_name=location_name)
        phys = [s for s in aq.stations if s.station_type == "air_quality_station"]
        if phys:
            summary = (
                f"{len(phys)} source-reported physical station(s) found near {place} "
                f"(calibration status: unknown / unvalidated unless independently verified). "
                f"Air quality pollutant aggregates remain ESTIMATED from Open-Meteo/CAMS."
            )
            return "get_air_quality", "source_reported", {"physical_stations": len(phys), "model_grid_points": len(aq.stations) - len(phys)}, summary
        summary = (
            f"No — current readings for {place} are NOT physical sensor measurements. "
            f"OpenAQ v3 is unconfigured (API key unset), so TERRAIN shows Open-Meteo / CAMS "
            f"modelled grid estimates (ESTIMATED, ~11–40 km resolution; calibration not applicable)."
        )
        return "get_air_quality", "estimated", {"physical_stations": 0, "model_grid_points": len(aq.stations), "openaq_configured": False}, summary

    if any(k in p for k in ("noise", "decibel", "db", "sound")):
        noise = await service.get_noise(lat, lon, location_name=location_name)
        return "get_noise_status", noise.provenance, noise.model_dump(), noise.note

    if any(k in p for k in ("rain", "precip", "weather", "wind", "humid")):
        w = await service.get_weather(lat, lon, location_name=location_name)
        if not w.available:
            return "get_weather", "unavailable", {"error": w.error}, w.error or "Weather data unavailable."
        cur_map = {o.parameter: o for o in w.current}
        temp_v = cur_map.get("temperature_2m")
        hum_v = cur_map.get("relative_humidity_2m")
        pr_v = cur_map.get("precipitation")
        wind_v = cur_map.get("wind_speed_10m")
        future_rain = sum(pt.precipitation_mm or 0.0 for pt in w.hourly if pt.is_forecast)
        summary = (
            f"Weather for {place} ({w.provenance.upper()}, {w.observation_time or 'recent'}): "
            f"{temp_v.value if temp_v else 'N/A'} °C, humidity {hum_v.value if hum_v else 'N/A'}%, "
            f"current precip {pr_v.value if pr_v else 'N/A'} mm, wind {wind_v.value if wind_v else 'N/A'} km/h. "
            f"Forecast rainfall (next ~48h): {future_rain:.1f} mm."
        )
        return "get_weather", w.provenance, {"current": [o.model_dump() for o in w.current], "forecast_rain_mm": round(future_rain, 1)}, summary

    if any(k in p for k in ("heat", "temp", "soil", "surface", "lst", "satellite")):
        t = await service.get_temperature(lat, lon, location_name=location_name)
        if not t.available:
            return "get_temperature_heat", "unavailable", {"error": t.error}, t.error or "Temperature grid unavailable."
        summary = (
            f"Temperature grid for {place} ({t.provenance.upper()}, ~{t.grid_resolution_km} km spacing, "
            f"obs {t.observation_time or 'latest'}): "
            f"air temperature at 2 m is {t.air_temperature_c.value if t.air_temperature_c else 'N/A'} °C "
            f"(grid range {t.min_air_temp_c}–{t.max_air_temp_c} °C), "
            f"soil temperature at 0 cm is {t.surface_temperature_c.value if t.surface_temperature_c else 'N/A'} °C. "
            f"These are distinct modelled variables — neither is satellite land-surface temperature (LST, UNAVAILABLE)."
        )
        return "get_temperature_heat", t.provenance, t.model_dump(exclude={"grid_cells"}), summary

    if any(k in p for k in ("highest", "station")):
        aq = await service.get_air_quality(lat, lon, location_name=location_name)
        if not aq.available or not aq.stations:
            return "get_highest_pm25_station", "unavailable", {"error": aq.error}, "No PM2.5 station data available."
        ranked = sorted(aq.stations, key=lambda s: s.primary_value or -1.0, reverse=True)
        top = ranked[0]
        summary = (
            f"Highest PM2.5 source near {place}: {top.name} ({top.provenance.upper()}) — "
            f"{top.primary_value if top.primary_value is not None else 'N/A'} {top.primary_unit or 'µg/m³'} "
            f"at {top.observation_time or 'latest'}."
        )
        return "get_highest_pm25_station", top.provenance, top.model_dump(), summary

    aq = await service.get_air_quality(lat, lon, location_name=location_name)
    if not aq.available:
        return "get_air_quality", "unavailable", {"error": aq.error}, aq.error or "Air quality unavailable."
    pm25 = next((x.value for x in aq.pollutants if x.parameter == "pm2_5"), None)
    pm10 = next((x.value for x in aq.pollutants if x.parameter == "pm10"), None)
    us_cat = aq.us_aqi_category or "Unavailable"
    us_label = f"{aq.us_aqi} ({us_cat})" if aq.us_aqi is not None else "N/A (Unavailable)"
    eu_label = f"{aq.european_aqi} (separate EEA scale)" if aq.european_aqi is not None else "N/A"
    summary = (
        f"Air quality for {place} ({aq.provenance.upper()}, Open-Meteo/CAMS model, {aq.observation_time or 'latest'}): "
        f"US AQI={us_label}, European AQI={eu_label}, "
        f"PM2.5={pm25 if pm25 is not None else 'N/A'} µg/m³, PM10={pm10 if pm10 is not None else 'N/A'} µg/m³."
    )
    return (
        "get_air_quality",
        aq.provenance,
        {
            "us_aqi": aq.us_aqi,
            "us_aqi_category": aq.us_aqi_category,
            "european_aqi": aq.european_aqi,
            "european_aqi_note": aq.european_aqi_note,
            "pollutants": [x.model_dump() for x in aq.pollutants],
        },
        summary,
    )


async def answer_environment_query(
    service: EnvironmentService,
    settings: Settings,
    *,
    prompt: str,
    lat: float,
    lon: float,
    location_name: str | None = None,
    use_ollama: bool = True,
) -> EnvironmentAIQueryResponse:
    tool_name, prov, tool_result, deterministic_summary = await _dispatch_env_tool(
        service, prompt, lat, lon, location_name
    )
    used_ollama = False
    final_summary = deterministic_summary

    if use_ollama and settings.ollama_enabled:
        client = OllamaClient(
            base_url=settings.ollama_base_url,
            timeout_seconds=min(settings.ollama_timeout_seconds, 8.0),
            chat_timeout_seconds=min(settings.ollama_chat_timeout_seconds, 35.0),
        )
        try:
            models = await client.list_models()
            if is_model_installed(models, settings.ollama_model):
                resp = await client.chat(
                    model=settings.ollama_model,
                    messages=[
                        ChatMessage(
                            role="system",
                            content=(
                                "You are TERRAIN's local environmental intelligence assistant. "
                                "Summarize ONLY the exact JSON tool result provided below. "
                                "Never invent missing values. Never independently classify numeric AQI values — "
                                "always quote the exact `us_aqi_category` string verbatim from the JSON. "
                                "Distinguish US AQI (US EPA scale) from European AQI (separate EEA scale). "
                                "Explicitly preserve provenance (ESTIMATED, SOURCE_REPORTED, or UNAVAILABLE) and "
                                "distinguish forecasts from observations. Keep reply under 3 sentences."
                            ),
                        ),
                        ChatMessage(
                            role="user",
                            content=(
                                f"Question: {prompt}\nTool: {tool_name}\nProvenance: {prov}\n"
                                f"Exact JSON: {json.dumps(tool_result)[:2500]}"
                            ),
                        ),
                    ],
                    context_length=settings.ollama_context_length,
                    temperature=0.1,
                    keep_alive=settings.ollama_keep_alive,
                )
                content = str(resp.get("message", {}).get("content", "")).strip()
                if content:
                    final_summary = content
                    used_ollama = True
        except OllamaError:
            used_ollama = False

    return EnvironmentAIQueryResponse(
        tool_called=tool_name,
        used_ollama=used_ollama,
        summary=final_summary,
        provenance=prov,
        tool_result=tool_result,
    )
