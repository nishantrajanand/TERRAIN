"""OpenStreetMap Overpass API vector data provider.

Step 2 stabilization & enrichment:
- Multi-endpoint fallback rotation across public Overpass mirrors (mitigates HTTP 502/504).
- Exponential backoff retries for transient failures while respecting usage limits.
- Stale local-cache fallback when all live endpoints fail (explicitly labeled `stale_cache`).
- Evidence-based building & infrastructure classification (never fabricates geometry or tags).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.errors import MirrorError, ServiceUnavailableError
from app.geography.cache import LocalTTLCache
from app.geography.classification import (
    classify_building,
    classify_facility,
    classify_road,
    extract_address,
    extract_roof_info,
    is_truthy_osm_flag,
    parse_lanes,
)
from app.geography.providers.base import VectorDataProvider
from app.schemas.geography import (
    AreaDataResponse,
    BoundingBox,
    BuildingFeature,
    GeographyLayerMeta,
    HeightSource,
    VectorFeature,
)

logger = logging.getLogger("mirror.geography.overpass")

OSM_ATTRIBUTION = "© OpenStreetMap contributors (Overpass API)"
DEFAULT_LEVEL_HEIGHT_M = 3.2
DEFAULT_UNMAPPED_BUILDING_HEIGHT_M = 6.0
TRANSIENT_HTTP_STATUSES = {429, 500, 502, 503, 504}

_KEEP_TAGS = {
    "name",
    "building",
    "building:use",
    "building:levels",
    "height",
    "roof:shape",
    "roof:material",
    "roof:colour",
    "roof:levels",
    "highway",
    "railway",
    "usage",
    "electrified",
    "bridge",
    "tunnel",
    "leisure",
    "landuse",
    "natural",
    "waterway",
    "water",
    "surface",
    "lanes",
    "maxspeed",
    "oneway",
    "amenity",
    "shop",
    "office",
    "aeroway",
    "power",
    "man_made",
    "addr:street",
    "addr:housenumber",
    "addr:suburb",
    "addr:city",
    "addr:postcode",
    "layer",
}

_HEIGHT_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*(m|meter|meters|metre|metres|ft|feet|')?\s*$",
    re.IGNORECASE,
)


def parse_height_meters(raw: Any) -> float | None:
    """Parse OSM height tag safely to meters. Returns None when invalid/missing."""
    if raw is None:
        return None
    match = _HEIGHT_RE.match(str(raw))
    if not match:
        return None
    val = float(match.group(1))
    unit = (match.group(2) or "m").lower()
    if unit in ("ft", "feet", "'"):
        val *= 0.3048
    if not (0.5 <= val <= 1000.0):
        return None
    return round(val, 2)


def parse_levels(raw: Any) -> int | None:
    """Parse OSM building:levels safely to positive int."""
    if raw is None:
        return None
    try:
        val = int(float(str(raw).strip()))
    except ValueError:
        return None
    if not (1 <= val <= 200):
        return None
    return val


def _filter_tags(tags: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in tags.items() if k in _KEEP_TAGS}


def _extract_coords(element: dict[str, Any]) -> list[tuple[float, float]]:
    if element.get("type") == "node":
        try:
            return [(float(element["lon"]), float(element["lat"]))]
        except (KeyError, TypeError, ValueError):
            return []
    geom = element.get("geometry")
    if not isinstance(geom, list):
        return []
    coords: list[tuple[float, float]] = []
    for pt in geom:
        if isinstance(pt, dict) and "lon" in pt and "lat" in pt:
            try:
                coords.append((float(pt["lon"]), float(pt["lat"])))
            except (TypeError, ValueError):
                continue
    return coords


def _is_closed_ring(coords: list[tuple[float, float]]) -> bool:
    return len(coords) >= 4 and coords[0] == coords[-1]


def _ring_centroid(coords: list[tuple[float, float]]) -> tuple[float, float]:
    pts = coords[:-1] if len(coords) > 1 and coords[0] == coords[-1] else coords
    lon_avg = sum(p[0] for p in pts) / len(pts)
    lat_avg = sum(p[1] for p in pts) / len(pts)
    return (round(lon_avg, 6), round(lat_avg, 6))


def _build_overpass_query(bbox: BoundingBox, timeout_s: int) -> str:
    s, w, n, e = bbox.south, bbox.west, bbox.north, bbox.east
    bb = f"{s},{w},{n},{e}"
    q_timeout = max(10, min(timeout_s, 30))
    return (
        f"[out:json][timeout:{q_timeout}][maxsize:67108864];\n"
        f"(\n"
        f'  way["building"]({bb});\n'
        f'  way["highway"]({bb});\n'
        f'  way["railway"]({bb});\n'
        f'  way["leisure"~"^(park|garden|recreation_ground)$"]({bb});\n'
        f'  way["landuse"~"^(forest|grass|meadow)$"]({bb});\n'
        f'  way["natural"="water"]({bb});\n'
        f'  way["waterway"~"^(river|canal|stream)$"]({bb});\n'
        f'  node["aeroway"~"^(aerodrome|terminal|helipad)$"]({bb});\n'
        f'  node["railway"~"^(station|halt|tram_stop)$"]({bb});\n'
        f'  node["amenity"~"^(bus_station|hospital|clinic|school|college|university|waste_disposal|recycling|waste_transfer_station)$"]({bb});\n'
        f'  node["power"~"^(substation|plant|generator)$"]({bb});\n'
        f'  node["man_made"~"^(water_tower|water_works|wastewater_plant|reservoir_covered)$"]({bb});\n'
        f");\n"
        f"out geom qt;"
    )


def parse_overpass_elements(
    elements: list[dict[str, Any]],
    bbox: BoundingBox,
    *,
    max_features: int = 1800,
    cached: bool = False,
    data_origin: str = "live",
    provider_endpoint: str | None = None,
    fetched_at: datetime | None = None,
) -> AreaDataResponse:
    """Convert raw Overpass JSON elements into classified TERRAIN features."""
    ts = fetched_at or datetime.now(timezone.utc)
    buildings: list[BuildingFeature] = []
    roads: list[VectorFeature] = []
    railways: list[VectorFeature] = []
    bridges: list[VectorFeature] = []
    tunnels: list[VectorFeature] = []
    parks: list[VectorFeature] = []
    water: list[VectorFeature] = []
    facilities: list[VectorFeature] = []

    bldg_cat_counts: Counter[str] = Counter()
    infra_cat_counts: Counter[str] = Counter()

    truncated = False
    warnings: list[str] = []
    real_height_count = 0
    estimated_height_count = 0

    max_buildings = int(max_features * 0.60)
    max_roads = int(max_features * 0.25)
    max_other = max(160, int(max_features * 0.15))

    center_lat = (bbox.south + bbox.north) / 2.0
    center_lon = (bbox.west + bbox.east) / 2.0

    def _dist_sq(lat: float, lon: float) -> float:
        return (lat - center_lat) ** 2 + (lon - center_lon) ** 2

    all_buildings: list[BuildingFeature] = []
    all_roads: list[VectorFeature] = []

    seen_buildings: set[int] = set()
    seen_infra: set[tuple[str, int, str]] = set()

    for elem in elements:
        elem_type = elem.get("type")
        if elem_type not in {"way", "node"}:
            continue
        tags = elem.get("tags")
        if not isinstance(tags, dict):
            continue
        osm_id_raw = elem.get("id")
        if not isinstance(osm_id_raw, int):
            continue

        coords = _extract_coords(elem)
        if elem_type == "node" and len(coords) != 1:
            continue
        if elem_type == "way" and len(coords) < 2:
            continue

        kept_tags = _filter_tags(tags)
        name = str(tags["name"]).strip() if tags.get("name") else None

        # Point facilities (airports, stations, hospitals, schools, power, water infra, waste)
        if elem_type == "node":
            fac_cat = classify_facility(tags)
            if fac_cat and len(facilities) < max_other:
                key = ("node", osm_id_raw, "facilities")
                if key in seen_infra:
                    continue
                seen_infra.add(key)
                feature_class = str(
                    tags.get("amenity")
                    or tags.get("railway")
                    or tags.get("aeroway")
                    or tags.get("power")
                    or tags.get("man_made")
                    or fac_cat
                )
                facilities.append(
                    VectorFeature(
                        id=f"facility:node:{osm_id_raw}",
                        osm_id=osm_id_raw,
                        osm_type="node",
                        layer="facilities",
                        category=fac_cat,
                        geometry_type="Point",
                        coordinates=coords,
                        name=name,
                        feature_class=feature_class,
                        last_fetched_at=ts,
                        tags=kept_tags,
                    )
                )
                infra_cat_counts[fac_cat] += 1
            continue

        # Building footprints (deduplicated by osm_id; centered-prioritized after parsing!)
        if "building" in tags and _is_closed_ring(coords):
            if osm_id_raw in seen_buildings:
                continue
            seen_buildings.add(osm_id_raw)

            parsed_h = parse_height_meters(tags.get("height"))
            parsed_lvls = parse_levels(tags.get("building:levels"))
            category = classify_building(tags)

            height_source: HeightSource
            if parsed_h is not None:
                height_m = parsed_h
                height_source = "osm_height"
                height_quality = "real"
            elif parsed_lvls is not None:
                height_m = round(parsed_lvls * DEFAULT_LEVEL_HEIGHT_M, 2)
                height_source = "osm_levels_estimated"
                height_quality = "estimated"
            else:
                height_m = DEFAULT_UNMAPPED_BUILDING_HEIGHT_M
                height_source = "default_estimated"
                height_quality = "estimated"

            btype = str(tags.get("building")) if tags.get("building") != "yes" else "yes"
            all_buildings.append(
                BuildingFeature(
                    id=f"building:{osm_id_raw}",
                    osm_id=osm_id_raw,
                    name=name,
                    category=category,
                    building_type=btype,
                    address=extract_address(tags),
                    polygon=coords,
                    center=_ring_centroid(coords),
                    height_m=height_m,
                    height_source=height_source,
                    height_quality=height_quality,  # type: ignore[arg-type]
                    levels=parsed_lvls,
                    levels_quality="real" if parsed_lvls is not None else None,
                    roof_info=extract_roof_info(tags),
                    last_fetched_at=ts,
                    tags=kept_tags,
                )
            )
            continue

        is_bridge = is_truthy_osm_flag(tags.get("bridge"))
        is_tunnel = is_truthy_osm_flag(tags.get("tunnel"))
        surface = str(tags["surface"]).strip() if tags.get("surface") else None
        lanes = parse_lanes(tags.get("lanes"))
        maxspeed = str(tags["maxspeed"]).strip() if tags.get("maxspeed") else None
        oneway = str(tags["oneway"]).strip() if tags.get("oneway") else None
        railway_usage = str(tags["usage"]).strip() if tags.get("usage") else None
        electrified = str(tags["electrified"]).strip() if tags.get("electrified") else None

        # Explicit mapped bridges (never inferred from river crossings)
        if is_bridge and len(bridges) < max_other:
            key = ("way", osm_id_raw, "bridges")
            if key not in seen_infra:
                seen_infra.add(key)
                b_class = str(tags.get("highway") or tags.get("railway") or "bridge")
                bridges.append(
                    VectorFeature(
                        id=f"bridge:{osm_id_raw}",
                        osm_id=osm_id_raw,
                        osm_type="way",
                        layer="bridges",
                        category="bridge",
                        geometry_type="LineString",
                        coordinates=coords,
                        name=name,
                        feature_class=b_class,
                        surface=surface,
                        lanes=lanes,
                        maxspeed=maxspeed,
                        oneway=oneway,
                        is_bridge=True,
                        is_tunnel=is_tunnel,
                        last_fetched_at=ts,
                        tags=kept_tags,
                    )
                )
                infra_cat_counts["bridge"] += 1

        # Explicit mapped tunnels
        if is_tunnel and len(tunnels) < max_other:
            key = ("way", osm_id_raw, "tunnels")
            if key not in seen_infra:
                seen_infra.add(key)
                t_class = str(tags.get("highway") or tags.get("railway") or "tunnel")
                tunnels.append(
                    VectorFeature(
                        id=f"tunnel:{osm_id_raw}",
                        osm_id=osm_id_raw,
                        osm_type="way",
                        layer="tunnels",
                        category="tunnel",
                        geometry_type="LineString",
                        coordinates=coords,
                        name=name,
                        feature_class=t_class,
                        surface=surface,
                        lanes=lanes,
                        maxspeed=maxspeed,
                        oneway=oneway,
                        is_bridge=is_bridge,
                        is_tunnel=True,
                        last_fetched_at=ts,
                        tags=kept_tags,
                    )
                )
                infra_cat_counts["tunnel"] += 1

        # Roads (center-prioritized after parsing!)
        if "highway" in tags:
            hw_class = str(tags["highway"])
            road_cat = classify_road(hw_class)
            if hw_class in {"corridor"}:
                continue
            key = ("way", osm_id_raw, "roads")
            if key in seen_infra:
                continue
            seen_infra.add(key)
            all_roads.append(
                VectorFeature(
                    id=f"road:{osm_id_raw}",
                    osm_id=osm_id_raw,
                    osm_type="way",
                    layer="roads",
                    category=road_cat,
                    geometry_type="LineString",
                    coordinates=coords,
                    name=name,
                    feature_class=hw_class,
                    surface=surface,
                    lanes=lanes,
                    maxspeed=maxspeed,
                    oneway=oneway,
                    is_bridge=is_bridge,
                    is_tunnel=is_tunnel,
                    last_fetched_at=ts,
                    tags=kept_tags,
                )
            )
            continue

        # Railways
        if "railway" in tags:
            if len(railways) >= max_other:
                truncated = True
                continue
            key = ("way", osm_id_raw, "railways")
            if key in seen_infra:
                continue
            seen_infra.add(key)
            rw_class = str(tags["railway"])
            railways.append(
                VectorFeature(
                    id=f"railway:{osm_id_raw}",
                    osm_id=osm_id_raw,
                    osm_type="way",
                    layer="railways",
                    category=rw_class,
                    geometry_type="LineString",
                    coordinates=coords,
                    name=name,
                    feature_class=rw_class,
                    is_bridge=is_bridge,
                    is_tunnel=is_tunnel,
                    railway_usage=railway_usage,
                    electrified=electrified,
                    last_fetched_at=ts,
                    tags=kept_tags,
                )
            )
            infra_cat_counts["railway"] += 1
            continue

        # Parks / green spaces
        leisure = str(tags.get("leisure", ""))
        landuse = str(tags.get("landuse", ""))
        if leisure in {"park", "garden", "recreation_ground"} or landuse in {
            "forest",
            "grass",
            "meadow",
        }:
            if _is_closed_ring(coords):
                if len(parks) >= max_other:
                    truncated = True
                    continue
                parks.append(
                    VectorFeature(
                        id=f"park:{osm_id_raw}",
                        osm_id=osm_id_raw,
                        osm_type="way",
                        layer="parks",
                        category=leisure or landuse,
                        geometry_type="Polygon",
                        coordinates=coords,
                        name=name,
                        feature_class=leisure or landuse,
                        last_fetched_at=ts,
                        tags=kept_tags,
                    )
                )
                infra_cat_counts["park"] += 1
            continue

        # Water bodies & waterways
        if tags.get("natural") == "water" or "waterway" in tags:
            if len(water) >= max_other:
                truncated = True
                continue
            is_poly = _is_closed_ring(coords) and tags.get("natural") == "water"
            w_class = str(tags.get("water") or tags.get("waterway") or "water")
            water.append(
                VectorFeature(
                    id=f"water:{osm_id_raw}",
                    osm_id=osm_id_raw,
                    osm_type="way",
                    layer="water",
                    category=w_class,
                    geometry_type="Polygon" if is_poly else "LineString",
                    coordinates=coords,
                    name=name,
                    feature_class=w_class,
                    last_fetched_at=ts,
                    tags=kept_tags,
                )
            )
            infra_cat_counts["water"] += 1

    # Prioritize buildings and roads closest to the bbox center (fixes SW-corner truncation
    # caused by Overpass `out geom qt;` quadtree order!).
    if len(all_buildings) > max_buildings:
        truncated = True
    all_buildings.sort(
        key=lambda b: (
            _dist_sq(b.center[1], b.center[0]),
            0 if b.height_quality == "real" else (1 if b.levels is not None else 2),
        )
    )
    buildings = all_buildings[:max_buildings]
    for b in buildings:
        bldg_cat_counts[b.category] += 1
        if b.height_quality == "real":
            real_height_count += 1
        else:
            estimated_height_count += 1

    if len(all_roads) > max_roads:
        truncated = True
    all_roads.sort(
        key=lambda r: _dist_sq(
            r.coordinates[len(r.coordinates) // 2][1],
            r.coordinates[len(r.coordinates) // 2][0],
        )
    )
    roads = all_roads[:max_roads]
    for r in roads:
        infra_cat_counts[r.category or "other"] += 1

    if truncated:
        warnings.append(
            "Feature count reached the local viewport safety limit for 8 GB VRAM / 16 GB RAM. "
            "Zoom in for denser street-level detail."
        )
    if buildings and estimated_height_count > 0:
        warnings.append(
            f"Building heights: {real_height_count} verified from OSM height tags, "
            f"{estimated_height_count} estimated (building:levels × {DEFAULT_LEVEL_HEIGHT_M} m "
            f"or {DEFAULT_UNMAPPED_BUILDING_HEIGHT_M} m fallback)."
        )

    layers = [
        GeographyLayerMeta(
            id="buildings",
            label="Buildings",
            available=len(buildings) > 0,
            feature_count=len(buildings),
            quality="estimated" if buildings and real_height_count == 0 else "real",
            source="OpenStreetMap Overpass API",
            attribution=OSM_ATTRIBUTION,
            note=(
                f"{real_height_count} real height / {estimated_height_count} estimated height"
                if buildings
                else "No mapped building footprints in this bounding box."
            ),
        ),
        GeographyLayerMeta(
            id="roads",
            label="Roads",
            available=len(roads) > 0,
            feature_count=len(roads),
            quality="real",
            source="OpenStreetMap Overpass API",
            attribution=OSM_ATTRIBUTION,
            note=None if roads else "No mapped roads in this bounding box.",
        ),
        GeographyLayerMeta(
            id="railways",
            label="Railways",
            available=len(railways) > 0,
            feature_count=len(railways),
            quality="real",
            source="OpenStreetMap Overpass API",
            attribution=OSM_ATTRIBUTION,
            note=None if railways else "No mapped railways in this bounding box.",
        ),
        GeographyLayerMeta(
            id="bridges",
            label="Bridges",
            available=len(bridges) > 0,
            feature_count=len(bridges),
            quality="real",
            source="OpenStreetMap Overpass API",
            attribution=OSM_ATTRIBUTION,
            note=None if bridges else "No mapped bridges in this bounding box.",
        ),
        GeographyLayerMeta(
            id="tunnels",
            label="Tunnels",
            available=len(tunnels) > 0,
            feature_count=len(tunnels),
            quality="real",
            source="OpenStreetMap Overpass API",
            attribution=OSM_ATTRIBUTION,
            note=None if tunnels else "No mapped tunnels in this bounding box.",
        ),
        GeographyLayerMeta(
            id="parks",
            label="Parks & Green",
            available=len(parks) > 0,
            feature_count=len(parks),
            quality="real",
            source="OpenStreetMap Overpass API",
            attribution=OSM_ATTRIBUTION,
            note=None if parks else "No mapped parks or green spaces in this bounding box.",
        ),
        GeographyLayerMeta(
            id="water",
            label="Water Bodies",
            available=len(water) > 0,
            feature_count=len(water),
            quality="real",
            source="OpenStreetMap Overpass API",
            attribution=OSM_ATTRIBUTION,
            note=None if water else "No mapped water bodies in this bounding box.",
        ),
        GeographyLayerMeta(
            id="facilities",
            label="Facilities",
            available=len(facilities) > 0,
            feature_count=len(facilities),
            quality="real",
            source="OpenStreetMap Overpass API",
            attribution=OSM_ATTRIBUTION,
            note=None if facilities else "No mapped civic/utility facilities in this bounding box.",
        ),
    ]

    return AreaDataResponse(
        bbox=bbox,
        area_km2=bbox.area_km2(),
        provider="overpass",
        provider_endpoint=provider_endpoint,
        data_origin=data_origin,  # type: ignore[arg-type]
        cached=cached,
        truncated=truncated,
        last_fetched_at=ts,
        buildings=buildings,
        roads=roads,
        railways=railways,
        bridges=bridges,
        tunnels=tunnels,
        parks=parks,
        water=water,
        facilities=facilities,
        layers=layers,
        building_category_counts=dict(sorted(bldg_cat_counts.items())),
        infrastructure_category_counts=dict(sorted(infra_cat_counts.items())),
        warnings=warnings,
        attribution=OSM_ATTRIBUTION,
    )


class OverpassVectorProvider(VectorDataProvider):
    """Resilient Overpass client with mirror rotation, backoff retries, and stale-cache fallback."""

    def __init__(
        self,
        *,
        base_url: str = "https://overpass-api.de/api/interpreter",
        fallback_urls: list[str] | None = None,
        user_agent: str = "TERRAIN-DigitalTwin/0.3 (local-development)",
        timeout_seconds: float = 25.0,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.8,
        max_area_km2: float = 16.0,
        cache: LocalTTLCache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        endpoints = [base_url.strip()]
        if fallback_urls:
            for url in fallback_urls:
                cleaned = url.strip()
                if cleaned and cleaned not in endpoints:
                    endpoints.append(cleaned)
        self._endpoints = endpoints
        self._user_agent = user_agent
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._backoff_seconds = retry_backoff_seconds
        self._max_area_km2 = max_area_km2
        self._cache = cache
        self._transport = transport

    @property
    def provider_name(self) -> str:
        return "overpass"

    @property
    def endpoints(self) -> list[str]:
        return list(self._endpoints)

    async def fetch_area(
        self,
        bbox: BoundingBox,
        *,
        max_features: int = 1800,
        force_refresh: bool = False,
    ) -> AreaDataResponse:
        area = bbox.area_km2()
        if area > self._max_area_km2:
            raise MirrorError(
                f"Requested bounding box ({area:.2f} km²) exceeds the progressive loading limit "
                f"of {self._max_area_km2:.1f} km². Zoom in to a smaller area.",
                code="bbox_too_large",
                status_code=400,
                details={"area_km2": area, "max_area_km2": self._max_area_km2},
            )

        cache_key = f"{bbox.rounded_key(3)}:{max_features}"
        if self._cache is not None and not force_refresh:
            cached_payload = self._cache.get("osm", cache_key)
            if isinstance(cached_payload, dict):
                restored = AreaDataResponse.model_validate(cached_payload)
                return restored.model_copy(
                    update={"cached": True, "data_origin": "cache"}
                )

        query = _build_overpass_query(bbox, timeout_s=int(self._timeout))
        headers = {"User-Agent": self._user_agent}
        errors: list[str] = []

        # Attempt each configured Overpass endpoint with bounded exponential backoff retries.
        for endpoint in self._endpoints:
            for attempt in range(self._max_retries + 1):
                try:
                    async with httpx.AsyncClient(
                        timeout=httpx.Timeout(self._timeout + 5.0),
                        headers=headers,
                        transport=self._transport,
                    ) as client:
                        response = await client.post(endpoint, data={"data": query})
                except httpx.TimeoutException:
                    reason = f"{endpoint}: request timed out"
                    errors.append(reason)
                    logger.warning("Overpass timeout (attempt %d): %s", attempt + 1, endpoint)
                    if attempt < self._max_retries:
                        await asyncio.sleep(self._backoff_seconds * (2**attempt))
                        continue
                    break
                except httpx.HTTPError as exc:
                    reason = f"{endpoint}: network error ({exc.__class__.__name__})"
                    errors.append(reason)
                    logger.warning("Overpass transport error (attempt %d): %s", attempt + 1, endpoint)
                    if attempt < self._max_retries:
                        await asyncio.sleep(self._backoff_seconds * (2**attempt))
                        continue
                    break

                if response.status_code in TRANSIENT_HTTP_STATUSES:
                    reason = f"{endpoint}: HTTP {response.status_code}"
                    errors.append(reason)
                    logger.warning(
                        "Overpass transient HTTP %d (attempt %d) from %s",
                        response.status_code,
                        attempt + 1,
                        endpoint,
                    )
                    if attempt < self._max_retries:
                        await asyncio.sleep(self._backoff_seconds * (2**attempt))
                        continue
                    break

                if response.status_code != 200:
                    errors.append(f"{endpoint}: HTTP {response.status_code}")
                    break

                try:
                    payload = response.json()
                except ValueError:
                    err_hint = "non-JSON response"
                    body_text = response.text or ""
                    match = re.search(r"Error</strong>:\s*([^<]+)", body_text, re.IGNORECASE)
                    if match:
                        err_hint = f"OSM3S error: {match.group(1).strip()}"
                    errors.append(f"{endpoint}: {err_hint}")
                    logger.warning("Overpass non-JSON response from %s: %s", endpoint, err_hint)
                    if attempt < self._max_retries and "Unix_Socket" in err_hint:
                        await asyncio.sleep(self._backoff_seconds * (2**attempt))
                        continue
                    break

                elements = payload.get("elements")
                if not isinstance(elements, list):
                    errors.append(f"{endpoint}: missing 'elements' array")
                    break

                parsed = parse_overpass_elements(
                    elements,
                    bbox,
                    max_features=max_features,
                    cached=False,
                    data_origin="live",
                    provider_endpoint=endpoint,
                )
                if self._cache is not None:
                    self._cache.set("osm", cache_key, parsed.model_dump(mode="json"))
                return parsed

        # All live mirrors failed — gracefully fall back to stale local cache if available.
        if self._cache is not None:
            stale_payload = self._cache.get_stale("osm", cache_key)
            if isinstance(stale_payload, dict):
                restored = AreaDataResponse.model_validate(stale_payload)
                summary_err = errors[-1] if errors else "live Overpass endpoints unavailable"
                warnings = [
                    *restored.warnings,
                    f"Serving stale cached data because live Overpass failed ({summary_err}).",
                ]
                return restored.model_copy(
                    update={
                        "cached": True,
                        "data_origin": "stale_cache",
                        "warnings": warnings,
                    }
                )

        detail_summary = "; ".join(dict.fromkeys(errors[-4:])) or "No Overpass endpoint responded."
        raise ServiceUnavailableError(
            f"Overpass API unavailable across {len(self._endpoints)} endpoint(s): {detail_summary}",
            code="overpass_unavailable",
            details={"attempts": errors[-6:], "endpoints": self._endpoints},
        )
