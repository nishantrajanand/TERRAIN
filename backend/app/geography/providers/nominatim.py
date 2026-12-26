"""OpenStreetMap Nominatim geocoding provider with rate limiting and local caching."""

from __future__ import annotations

import asyncio
import logging
import time
import weakref
from typing import Any

import httpx

from app.core.errors import ServiceUnavailableError
from app.geography.cache import LocalTTLCache
from app.geography.providers.base import GeocodingProvider
from app.schemas.geography import BoundingBox, GeocodeResponse, LocationResult

logger = logging.getLogger("mirror.geography.nominatim")

NOMINATIM_ATTRIBUTION = "© OpenStreetMap contributors (Nominatim)"


def _parse_nominatim_item(item: dict[str, Any]) -> LocationResult | None:
    try:
        lat = float(item["lat"])
        lon = float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None

    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None

    bbox: BoundingBox | None = None
    raw_bb = item.get("boundingbox")
    if isinstance(raw_bb, list) and len(raw_bb) == 4:
        try:
            south, north, west, east = (float(v) for v in raw_bb)
            if north > south and east > west:
                bbox = BoundingBox(south=south, west=west, north=north, east=east)
        except ValueError:
            bbox = None

    address = item.get("address") if isinstance(item.get("address"), dict) else {}
    country = address.get("country")
    country_code = address.get("country_code")
    region = address.get("state") or address.get("county") or address.get("state_district")

    display_name = str(item.get("display_name") or item.get("name") or f"{lat:.4f}, {lon:.4f}")
    name = str(item.get("name") or display_name.split(",")[0].strip())
    place_type = str(item.get("type") or item.get("class") or "place").replace("_", " ")
    place_id = str(item.get("place_id") or item.get("osm_id") or f"{lat:.5f}_{lon:.5f}")
    importance_raw = item.get("importance")
    importance = float(importance_raw) if isinstance(importance_raw, (int, float)) else None

    return LocationResult(
        id=f"nominatim:{place_id}",
        name=name,
        display_name=display_name,
        place_type=place_type,
        region=str(region) if region else None,
        country=str(country) if country else None,
        country_code=str(country_code).upper() if country_code else None,
        lat=lat,
        lon=lon,
        bbox=bbox,
        importance=importance,
        source="OpenStreetMap Nominatim",
        attribution=NOMINATIM_ATTRIBUTION,
    )


class NominatimGeocodingProvider(GeocodingProvider):
    """Rate-limited, cached geocoding adapter respecting OSM Nominatim usage policy."""

    _rate_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
        weakref.WeakKeyDictionary()
    )
    _last_request_monotonic: float = 0.0

    def __init__(
        self,
        *,
        base_url: str = "https://nominatim.openstreetmap.org",
        user_agent: str = "TERRAIN-DigitalTwin/0.2 (local-development)",
        min_interval_seconds: float = 1.0,
        timeout_seconds: float = 15.0,
        cache: LocalTTLCache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._user_agent = user_agent
        self._min_interval = min_interval_seconds
        self._timeout = timeout_seconds
        self._cache = cache
        self._transport = transport

    @property
    def provider_name(self) -> str:
        return "nominatim"

    async def _respect_rate_limit(self) -> None:
        loop = asyncio.get_running_loop()
        lock = NominatimGeocodingProvider._rate_locks.get(loop)
        if lock is None:
            lock = asyncio.Lock()
            NominatimGeocodingProvider._rate_locks[loop] = lock
        async with lock:
            now = time.monotonic()
            elapsed = now - NominatimGeocodingProvider._last_request_monotonic
            wait_s = self._min_interval - elapsed
            if wait_s > 0:
                await asyncio.sleep(wait_s)
            NominatimGeocodingProvider._last_request_monotonic = time.monotonic()

    def _load_stale_results(self, cache_key: str) -> list[LocationResult] | None:
        if self._cache is None:
            return None
        stale_raw = self._cache.get_stale("geocode", cache_key)
        if isinstance(stale_raw, list) and stale_raw:
            return [LocationResult.model_validate(item) for item in stale_raw]
        return None

    async def search(self, query: str, *, limit: int = 6) -> GeocodeResponse:
        normalized = " ".join(query.strip().split())
        clamped_limit = max(1, min(10, limit))
        if len(normalized) < 2:
            return GeocodeResponse(
                query=normalized,
                provider=self.provider_name,
                cached=False,
                ambiguous=False,
                results=[],
                message="Enter at least 2 characters to search for a location.",
                attribution=NOMINATIM_ATTRIBUTION,
            )

        cache_key = f"{normalized.lower()}:{clamped_limit}"
        if self._cache is not None:
            cached_raw = self._cache.get("geocode", cache_key)
            if isinstance(cached_raw, list):
                results = [LocationResult.model_validate(item) for item in cached_raw]
                return GeocodeResponse(
                    query=normalized,
                    provider=self.provider_name,
                    cached=True,
                    ambiguous=len(results) > 1,
                    results=results,
                    message=(
                        f"Loaded {len(results)} cached result(s)."
                        if results
                        else f"No matching locations found for '{normalized}' (cached)."
                    ),
                    attribution=NOMINATIM_ATTRIBUTION,
                )

        await self._respect_rate_limit()

        params = {
            "q": normalized,
            "format": "jsonv2",
            "addressdetails": 1,
            "limit": clamped_limit,
        }
        headers = {
            "User-Agent": self._user_agent,
            "Accept-Language": "en",
        }

        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=httpx.Timeout(self._timeout),
                headers=headers,
                follow_redirects=True,
                transport=self._transport,
            ) as client:
                response = await client.get("/search", params=params)
        except httpx.TimeoutException as exc:
            logger.warning("Nominatim search timed out for query=%r after %.1fs: %s", normalized, self._timeout, exc)
            stale = self._load_stale_results(cache_key)
            if stale is not None:
                return GeocodeResponse(
                    query=normalized,
                    provider=self.provider_name,
                    cached=True,
                    ambiguous=len(stale) > 1,
                    results=stale,
                    message=f"Nominatim timed out — showing {len(stale)} cached result(s).",
                    attribution=NOMINATIM_ATTRIBUTION,
                )
            raise ServiceUnavailableError(
                "Geocoding request timed out. Check your internet connection and retry.",
                code="geocoding_timeout",
            ) from exc
        except httpx.HTTPError as exc:
            logger.warning("Nominatim search failed for query=%r (%s): %s", normalized, type(exc).__name__, exc)
            stale = self._load_stale_results(cache_key)
            if stale is not None:
                return GeocodeResponse(
                    query=normalized,
                    provider=self.provider_name,
                    cached=True,
                    ambiguous=len(stale) > 1,
                    results=stale,
                    message=f"Nominatim unreachable — showing {len(stale)} cached result(s).",
                    attribution=NOMINATIM_ATTRIBUTION,
                )
            raise ServiceUnavailableError(
                "Unable to reach the OpenStreetMap Nominatim geocoding service.",
                code="geocoding_unavailable",
            ) from exc

        if response.status_code == 429:
            logger.warning("Nominatim rate limit hit (HTTP 429) for query=%r", normalized)
            raise ServiceUnavailableError(
                "Nominatim rate limit reached. Please wait a moment before searching again.",
                code="geocoding_rate_limited",
            )
        if response.status_code != 200:
            logger.warning("Nominatim returned HTTP %s for query=%r", response.status_code, normalized)
            raise ServiceUnavailableError(
                f"Geocoding service returned HTTP {response.status_code}.",
                code="geocoding_error",
            )

        try:
            payload = response.json()
        except ValueError as exc:
            logger.warning("Nominatim returned invalid JSON for query=%r: %s", normalized, exc)
            raise ServiceUnavailableError(
                "Geocoding service returned invalid JSON.",
                code="geocoding_invalid_response",
            ) from exc

        if not isinstance(payload, list):
            logger.warning("Nominatim returned unexpected payload type %s for query=%r", type(payload).__name__, normalized)
            raise ServiceUnavailableError(
                "Unexpected response format from geocoding service.",
                code="geocoding_invalid_response",
            )

        results: list[LocationResult] = []
        for entry in payload:
            if isinstance(entry, dict):
                parsed = _parse_nominatim_item(entry)
                if parsed is not None:
                    results.append(parsed)

        if self._cache is not None:
            self._cache.set("geocode", cache_key, [r.model_dump() for r in results])

        if not results:
            msg = f"No matching locations found for '{normalized}'."
        elif len(results) > 1:
            msg = f"Found {len(results)} matching locations. Select the intended place."
        else:
            msg = f"Resolved '{results[0].display_name}'."

        return GeocodeResponse(
            query=normalized,
            provider=self.provider_name,
            cached=False,
            ambiguous=len(results) > 1,
            results=results,
            message=msg,
            attribution=NOMINATIM_ATTRIBUTION,
        )
