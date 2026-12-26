"""Optional OpenAQ v3 ground-station air-quality provider.

OpenAQ v3 requires an API key (`X-API-Key`). OpenAQ v2 is retired (HTTP 410).
When OPENAQ_API_KEY is unset, this provider reports honestly as unavailable/key_unset
and never fabricates ground-station measurements.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx

from app.schemas.environment import EnvironmentalObservation, EnvironmentalStation

logger = logging.getLogger("mirror.environment.openaq")

OPENAQ_ATTRIBUTION = "OpenAQ v3 ground monitoring stations (contributor licenses vary)"


class OpenAQv3Provider:
    def __init__(
        self,
        *,
        api_key: str = "",
        base_url: str = "https://api.openaq.org/v3",
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    async def fetch_stations(
        self, lat: float, lon: float, *, radius_m: int = 15000, limit: int = 10
    ) -> list[EnvironmentalStation]:
        if not self._api_key:
            return []
        retrieved_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=httpx.Timeout(self._timeout),
                headers={"X-API-Key": self._api_key, "User-Agent": "TERRAIN-DigitalTwin/0.5"},
                transport=self._transport,
            ) as client:
                resp = await client.get(
                    "/locations",
                    params={
                        "coordinates": f"{lat:.4f},{lon:.4f}",
                        "radius": min(25000, max(1000, radius_m)),
                        "limit": min(20, max(1, limit)),
                    },
                )
        except httpx.HTTPError as exc:
            logger.warning("OpenAQ v3 request failed: %s", exc)
            return []

        if resp.status_code != 200:
            logger.warning("OpenAQ v3 returned HTTP %s", resp.status_code)
            return []

        try:
            results = resp.json().get("results", [])
        except ValueError:
            return []

        stations: list[EnvironmentalStation] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            coords = item.get("coordinates") or {}
            s_lat = coords.get("latitude")
            s_lon = coords.get("longitude")
            if not isinstance(s_lat, (int, float)) or not isinstance(s_lon, (int, float)):
                continue
            sid = str(item.get("id") or f"{s_lat:.4f}:{s_lon:.4f}")
            name = str(item.get("name") or f"OpenAQ Station {sid}")
            dt_last = (item.get("datetimeLast") or {}).get("utc")
            sensors = item.get("sensors") or []
            meas: list[EnvironmentalObservation] = []
            for sen in sensors[:6]:
                if not isinstance(sen, dict):
                    continue
                param = sen.get("parameter") or {}
                pname = str(param.get("name") or "unknown")
                punit = str(param.get("units") or "")
                meas.append(
                    EnvironmentalObservation(
                        parameter=pname,
                        label=str(param.get("displayName") or pname.upper()),
                        value=None,
                        unit=punit,
                        lat=float(s_lat),
                        lon=float(s_lon),
                        observation_time=str(dt_last) if dt_last else None,
                        retrieved_at=retrieved_at,
                        provider="OpenAQ v3",
                        source_id=f"openaq:{sid}:{sen.get('id')}",
                        provenance="source_reported",
                        freshness="fresh" if dt_last else "unavailable",
                        quality_status="unvalidated",
                        calibration_status="unknown",
                        quality_note="Source-reported station metadata from OpenAQ v3; calibration/independent validation status is unknown.",
                        source_fields={"openaq_location_id": sid, "openaq_sensor_id": sen.get("id")},
                    )
                )
            stations.append(
                EnvironmentalStation(
                    id=f"openaq:{sid}",
                    name=name,
                    station_type="air_quality_station",
                    lat=float(s_lat),
                    lon=float(s_lon),
                    provider="OpenAQ v3",
                    provenance="source_reported",
                    freshness="fresh" if dt_last else "unavailable",
                    observation_time=str(dt_last) if dt_last else None,
                    retrieved_at=retrieved_at,
                    quality_status="unvalidated",
                    calibration_status="unknown",
                    measurements=meas,
                    attribution=OPENAQ_ATTRIBUTION,
                    source_fields={"is_physical_station": True, "openaq_location_id": sid},
                )
            )
        return stations
