"""Global OpenFreeMap (OpenMapTiles schema) MVT tile provider.

Streams keyless, global z=14 vector tiles from https://tiles.openfreemap.org/
containing real OpenStreetMap building footprints (with `render_height`,
`render_min_height`, and `colour`), roads/railways/bridges, parks, and water.

Caches decoded JSON tiles locally under `data/cache/mvt/` for instant replay
and offline resilience. Clearly distinguishes mapped OpenMapTiles heights from
footprint-area-based estimates (never fabricates verified measurements).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.core.errors import ServiceUnavailableError
from app.geography.cache import LocalTTLCache
from app.geography.mvt_decoder import decode_mvt
from app.schemas.geography import (
    AreaDataResponse,
    BoundingBox,
    BuildingFeature,
    GeographyLayerMeta,
    VectorFeature,
)

logger = logging.getLogger("mirror.geography.openfreemap")

OPENFREEMAP_ATTRIBUTION = "© OpenStreetMap contributors · OpenFreeMap / OpenMapTiles"
OPENFREEMAP_TILE_TEMPLATE = "https://tiles.openfreemap.org/planet/latest/{z}/{x}/{y}.pbf"
_TARGET_LAYERS = {"building", "transportation", "water", "waterway", "park", "landuse"}
_PARK_LANDUSE = {"grass", "forest", "meadow", "recreation_ground", "cemetery", "village_green", "orchard"}


def tile_to_bbox(z: int, x: int, y: int) -> BoundingBox:
    n = 1 << z
    west = x / n * 360.0 - 180.0
    east = (x + 1) / n * 360.0 - 180.0
    north = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n))))
    south = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * (y + 1) / n))))
    return BoundingBox(
        south=max(-85.05, round(south, 5)),
        west=max(-180.0, round(west, 5)),
        north=min(85.05, round(north, 5)),
        east=min(180.0, round(east, 5)),
    )


def _ring_area_m2(ring: list[tuple[float, float]]) -> float:
    if len(ring) < 4:
        return 0.0
    mid_lat = sum(p[1] for p in ring[:-1]) / (len(ring) - 1)
    m_per_lon = 111_320.0 * max(0.1, math.cos(math.radians(mid_lat)))
    m_per_lat = 110_540.0
    area = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i][0] * m_per_lon, ring[i][1] * m_per_lat
        x2, y2 = ring[i + 1][0] * m_per_lon, ring[i + 1][1] * m_per_lat
        area += x1 * y2 - x2 * y1
    return abs(area) * 0.5


def _ring_centroid(ring: list[tuple[float, float]]) -> tuple[float, float]:
    pts = ring[:-1] if len(ring) > 1 and ring[0] == ring[-1] else ring
    return (
        round(sum(p[0] for p in pts) / len(pts), 6),
        round(sum(p[1] for p in pts) / len(pts), 6),
    )


def _estimate_building_height(area_m2: float, seed: int) -> float:
    """Deterministic footprint-aware height estimate ONLY for unmapped heights."""
    # Deterministic fractional jitter in [-1, 1] without random state.
    h = ((seed * 2654435761) & 0xFFFF) / 65535.0
    if area_m2 < 45:
        return round(3.8 + h * 1.8, 1)  # small single-storey house / outbuilding
    if area_m2 < 120:
        return round(6.2 + h * 4.2, 1)  # 2-3 storey residential / shop
    if area_m2 < 320:
        return round(9.0 + h * 7.8, 1)  # 3-5 storey mid-rise block
    if area_m2 < 900:
        return round(12.0 + h * 12.5, 1)  # 4-8 storey apartment / commercial
    return round(10.5 + h * 8.5, 1)  # wide warehouse / mall / institutional


def _infer_massing_category(height_m: float, area_m2: float) -> str:
    """Neutral architectural massing hint for varied procedural geometry."""
    if height_m >= 38:
        return "office"
    if height_m >= 20 and area_m2 >= 180:
        return "commercial"
    if area_m2 >= 1100 and height_m <= 16:
        return "warehouse"
    if height_m >= 9 and area_m2 >= 120:
        return "residential"
    return "unknown"


def _stable_int_id(z: int, x: int, y: int, fid: int, part_idx: int) -> int:
    digest = hashlib.blake2b(f"{z}/{x}/{y}/{fid}/{part_idx}".encode(), digest_size=6).digest()
    return int.from_bytes(digest, "big")


def parse_openfreemap_tile(
    raw_bytes: bytes,
    z: int,
    x: int,
    y: int,
    *,
    max_buildings: int = 1600,
    data_origin: str = "live",
    cached: bool = False,
) -> AreaDataResponse:
    """Decode and normalize an OpenFreeMap PBF tile into TERRAIN AreaDataResponse."""
    bbox = tile_to_bbox(z, x, y)
    ts = datetime.now(timezone.utc)
    features = decode_mvt(raw_bytes, z, x, y, target_layers=_TARGET_LAYERS)

    all_buildings: list[tuple[float, BuildingFeature]] = []
    roads: list[VectorFeature] = []
    railways: list[VectorFeature] = []
    bridges: list[VectorFeature] = []
    tunnels: list[VectorFeature] = []
    parks: list[VectorFeature] = []
    water: list[VectorFeature] = []

    bldg_cats: Counter[str] = Counter()
    infra_cats: Counter[str] = Counter()

    for feat in features:
        props = feat.properties
        if feat.layer == "building" and feat.geom_type == "Polygon":
            if props.get("hide_3d"):
                continue
            raw_rh = props.get("render_height")
            raw_mh = props.get("render_min_height")
            colour = props.get("colour")
            has_mapped_height = isinstance(raw_rh, (int, float)) and float(raw_rh) > 0 and abs(float(raw_rh) - 5.0) > 0.01
            min_h = float(raw_mh) if isinstance(raw_mh, (int, float)) and float(raw_mh) > 0 else 0.0

            for r_idx, ring in enumerate(feat.rings):
                area_m2 = _ring_area_m2(ring)
                if area_m2 < 12.0:
                    continue
                oid = _stable_int_id(z, x, y, feat.feature_id, r_idx)
                if has_mapped_height:
                    height_m = max(3.0, min(600.0, round(float(raw_rh), 1)))
                    h_source = "osm_levels_estimated"
                    h_note = "OpenMapTiles render_height (derived from OSM height/levels tags)"
                else:
                    height_m = _estimate_building_height(area_m2, oid)
                    h_source = "default_estimated"
                    h_note = f"Estimated from footprint area ({int(area_m2)} m² — unmapped height)"

                # Ensure min_height never meets/exceeds height.
                if min_h >= height_m - 1.5:
                    min_h_safe = 0.0
                else:
                    min_h_safe = round(min_h, 1)

                levels_est = max(1, round((height_m - min_h_safe) / 3.2))
                cat = _infer_massing_category(height_m, area_m2)
                tags: dict[str, Any] = {
                    "source_layer": "openfreemap_building",
                    "footprint_area_m2": round(area_m2, 1),
                    "height_note": h_note,
                }
                if min_h_safe > 0:
                    tags["min_height_m"] = min_h_safe
                if isinstance(colour, str) and colour.strip():
                    tags["building:colour"] = colour.strip()
                if has_mapped_height:
                    tags["render_height"] = height_m

                bf = BuildingFeature(
                    id=f"ofm:{z}:{x}:{y}:{feat.feature_id}:{r_idx}",
                    osm_id=oid,
                    name=None,
                    category=cat,
                    building_type="building_part" if min_h_safe > 0 else "yes",
                    address=None,
                    polygon=ring,
                    center=_ring_centroid(ring),
                    height_m=height_m,
                    height_source=h_source,
                    height_quality="estimated",
                    levels=levels_est,
                    levels_quality="estimated",
                    roof_info={"material": "concrete"} if area_m2 > 900 else {},
                    source="OpenFreeMap (OpenMapTiles)",
                    attribution=OPENFREEMAP_ATTRIBUTION,
                    last_fetched_at=ts,
                    tags=tags,
                )
                # Priority score: tall buildings & larger footprints always survive tile cap.
                priority = (height_m * 10.0 if has_mapped_height else height_m) + min(area_m2, 2000.0) * 0.02
                all_buildings.append((priority, bf))

        elif feat.layer == "transportation" and feat.geom_type == "LineString" and len(roads) + len(railways) < 900:
            cls = str(props.get("class") or "minor")
            if cls in {"ferry", "aerialway", "cable_car"}:
                continue
            subclass = str(props.get("subclass") or "")
            brunnel = str(props.get("brunnel") or "")
            oneway_val = props.get("oneway")
            ramp_val = props.get("ramp")
            surface_val = props.get("surface")
            layer_val = props.get("layer")
            is_bridge = brunnel == "bridge"
            is_tunnel = brunnel == "tunnel"
            is_ramp = str(ramp_val or "") in {"1", "true", "yes"}
            oneway_str = "yes" if str(oneway_val or "") in {"1", "true", "yes"} else ("-1" if str(oneway_val or "") == "-1" else None)

            for r_idx, line in enumerate(feat.rings[:1]):
                if len(line) < 2:
                    continue
                is_roundabout = (
                    len(line) >= 5
                    and abs(line[0][0] - line[-1][0]) < 1e-5
                    and abs(line[0][1] - line[-1][1]) < 1e-5
                    and cls in {"primary", "secondary", "tertiary", "minor", "trunk"}
                )
                oid = _stable_int_id(z, x, y, feat.feature_id, r_idx)
                base_layer = "railways" if cls in ("rail", "transit") else "roads"
                t_meta: dict[str, Any] = {"class": cls}
                if subclass:
                    t_meta["subclass"] = subclass
                if brunnel:
                    t_meta["brunnel"] = brunnel
                if is_ramp:
                    t_meta["ramp"] = "yes"
                if is_roundabout:
                    t_meta["junction"] = "roundabout"
                if layer_val is not None:
                    t_meta["layer"] = layer_val

                vf = VectorFeature(
                    id=f"ofm:{base_layer}:{z}:{x}:{y}:{feat.feature_id}:{r_idx}",
                    osm_id=oid,
                    osm_type="way",
                    layer=base_layer,
                    category="railway" if base_layer == "railways" else (subclass if subclass in {"footway", "cycleway", "steps"} else cls),
                    feature_class=cls,
                    geometry_type="LineString",
                    coordinates=line,
                    name=None,
                    surface=str(surface_val) if surface_val else None,
                    oneway=oneway_str,
                    is_bridge=is_bridge,
                    is_tunnel=is_tunnel,
                    source="OpenFreeMap (OpenMapTiles)",
                    attribution=OPENFREEMAP_ATTRIBUTION,
                    last_fetched_at=ts,
                    tags=t_meta,
                )
                if base_layer == "railways":
                    railways.append(vf)
                    infra_cats["railway"] += 1
                    if is_bridge and len(bridges) < 160:
                        bridges.append(vf.model_copy(update={"id": f"ofm:br:{z}:{x}:{y}:{feat.feature_id}", "layer": "bridges"}))
                        infra_cats["bridge"] += 1
                    elif is_tunnel and len(tunnels) < 80:
                        tunnels.append(vf.model_copy(update={"id": f"ofm:tn:{z}:{x}:{y}:{feat.feature_id}", "layer": "tunnels"}))
                        infra_cats["tunnel"] += 1
                elif is_bridge:
                    # Strictly separate elevated bridges from ground roads (prevents duplicate ground ribbons under bridges).
                    if len(bridges) < 160:
                        bridges.append(vf.model_copy(update={"id": f"ofm:br:{z}:{x}:{y}:{feat.feature_id}", "layer": "bridges"}))
                        infra_cats["bridge"] += 1
                elif is_tunnel:
                    # Strictly separate underground tunnels from surface roads (prevents tunnel roads cutting overground).
                    if len(tunnels) < 80:
                        tunnels.append(vf.model_copy(update={"id": f"ofm:tn:{z}:{x}:{y}:{feat.feature_id}", "layer": "tunnels"}))
                        infra_cats["tunnel"] += 1
                else:
                    roads.append(vf)
                    infra_cats[cls] += 1

        elif feat.layer == "water" and feat.geom_type == "Polygon" and len(water) < 60:
            for r_idx, ring in enumerate(feat.rings[:2]):
                water.append(
                    VectorFeature(
                        id=f"ofm:water:{z}:{x}:{y}:{feat.feature_id}:{r_idx}",
                        osm_id=_stable_int_id(z, x, y, feat.feature_id, r_idx),
                        osm_type="way",
                        layer="water",
                        category="water",
                        geometry_type="Polygon",
                        coordinates=ring,
                        source="OpenFreeMap (OpenMapTiles)",
                        attribution=OPENFREEMAP_ATTRIBUTION,
                        last_fetched_at=ts,
                    )
                )
        elif feat.layer == "waterway" and feat.geom_type == "LineString" and len(water) < 80:
            water.append(
                VectorFeature(
                    id=f"ofm:ww:{z}:{x}:{y}:{feat.feature_id}",
                    osm_id=_stable_int_id(z, x, y, feat.feature_id, 0),
                    osm_type="way",
                    layer="water",
                    category="water",
                    geometry_type="LineString",
                    coordinates=feat.rings[0],
                    source="OpenFreeMap (OpenMapTiles)",
                    attribution=OPENFREEMAP_ATTRIBUTION,
                    last_fetched_at=ts,
                )
            )
        elif (
            feat.layer == "park"
            or (feat.layer == "landuse" and str(props.get("class") or "") in _PARK_LANDUSE)
        ) and feat.geom_type == "Polygon" and len(parks) < 60:
            parks.append(
                VectorFeature(
                    id=f"ofm:park:{z}:{x}:{y}:{feat.feature_id}",
                    osm_id=_stable_int_id(z, x, y, feat.feature_id, 0),
                    osm_type="way",
                    layer="parks",
                    category="park",
                    geometry_type="Polygon",
                    coordinates=feat.rings[0],
                    source="OpenFreeMap (OpenMapTiles)",
                    attribution=OPENFREEMAP_ATTRIBUTION,
                    last_fetched_at=ts,
                )
            )

    all_buildings.sort(key=lambda item: item[0], reverse=True)
    truncated = len(all_buildings) > max_buildings
    selected_buildings = [bf for _, bf in all_buildings[:max_buildings]]
    for bf in selected_buildings:
        bldg_cats[bf.category] += 1

    layers = [
        GeographyLayerMeta(
            id="buildings",
            label="Buildings",
            available=len(selected_buildings) > 0,
            feature_count=len(selected_buildings),
            quality="estimated",
            source="OpenFreeMap (OpenMapTiles)",
            attribution=OPENFREEMAP_ATTRIBUTION,
            note="Global vector tile buildings (estimated heights where unmapped)." if selected_buildings else "No mapped buildings in this tile.",
        ),
        GeographyLayerMeta(
            id="roads", label="Roads", available=len(roads) > 0, feature_count=len(roads),
            quality="real", source="OpenFreeMap (OpenMapTiles)", attribution=OPENFREEMAP_ATTRIBUTION,
        ),
        GeographyLayerMeta(
            id="railways", label="Railways", available=len(railways) > 0, feature_count=len(railways),
            quality="real", source="OpenFreeMap (OpenMapTiles)", attribution=OPENFREEMAP_ATTRIBUTION,
        ),
        GeographyLayerMeta(
            id="bridges", label="Bridges", available=len(bridges) > 0, feature_count=len(bridges),
            quality="real", source="OpenFreeMap (OpenMapTiles)", attribution=OPENFREEMAP_ATTRIBUTION,
        ),
        GeographyLayerMeta(
            id="tunnels", label="Tunnels", available=len(tunnels) > 0, feature_count=len(tunnels),
            quality="real", source="OpenFreeMap (OpenMapTiles)", attribution=OPENFREEMAP_ATTRIBUTION,
        ),
        GeographyLayerMeta(
            id="parks", label="Parks & Green", available=len(parks) > 0, feature_count=len(parks),
            quality="real", source="OpenFreeMap (OpenMapTiles)", attribution=OPENFREEMAP_ATTRIBUTION,
        ),
        GeographyLayerMeta(
            id="water", label="Water Bodies", available=len(water) > 0, feature_count=len(water),
            quality="real", source="OpenFreeMap (OpenMapTiles)", attribution=OPENFREEMAP_ATTRIBUTION,
        ),
    ]

    warnings: list[str] = []
    if truncated:
        warnings.append(
            f"Tile {z}/{x}/{y} contained {len(all_buildings)} buildings; prioritized tallest {max_buildings}."
        )

    return AreaDataResponse(
        bbox=bbox,
        area_km2=bbox.area_km2(),
        provider="openfreemap",
        provider_endpoint=OPENFREEMAP_TILE_TEMPLATE.format(z=z, x=x, y=y),
        data_origin=data_origin,  # type: ignore[arg-type]
        cached=cached,
        truncated=truncated,
        last_fetched_at=ts,
        buildings=selected_buildings,
        roads=roads,
        railways=railways,
        bridges=bridges,
        tunnels=tunnels,
        parks=parks,
        water=water,
        facilities=[],
        layers=layers,
        building_category_counts=dict(bldg_cats),
        infrastructure_category_counts=dict(infra_cats),
        warnings=warnings,
        attribution=OPENFREEMAP_ATTRIBUTION,
    )


class OpenFreeMapTileProvider:
    """Fetches, decodes, and caches global z=12..14 OpenFreeMap vector tiles."""

    def __init__(self, cache_dir: Path, ttl_seconds: int = 86400 * 7) -> None:
        self._cache = LocalTTLCache(cache_dir, ttl_seconds=ttl_seconds)
        self._inflight: dict[str, asyncio.Lock] = {}

    async def get_tile(
        self, z: int, x: int, y: int, *, max_buildings: int = 1400
    ) -> AreaDataResponse:
        key = f"ofm3_{z}_{x}_{y}_{max_buildings}"
        cached_payload = self._cache.get("mvt", key)
        if cached_payload is not None:
            resp = AreaDataResponse.model_validate(cached_payload)
            return resp.model_copy(update={"cached": True, "data_origin": "cache"})

        lock = self._inflight.setdefault(key, asyncio.Lock())
        async with lock:
            # Double-check after acquiring lock so parallel tile callers never duplicate HTTP calls.
            cached_payload = self._cache.get("mvt", key)
            if cached_payload is not None:
                resp = AreaDataResponse.model_validate(cached_payload)
                return resp.model_copy(update={"cached": True, "data_origin": "cache"})

            url = OPENFREEMAP_TILE_TEMPLATE.format(z=z, x=x, y=y)
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(18.0),
                    follow_redirects=True,
                    headers={"User-Agent": "TERRAIN-DigitalTwin/0.3 (global-3d-engine)"},
                ) as client:
                    response = await client.get(url)
            except httpx.HTTPError as exc:
                stale = self._cache.get_stale("mvt", key)
                if stale is not None:
                    resp = AreaDataResponse.model_validate(stale)
                    return resp.model_copy(update={"cached": True, "data_origin": "stale_cache"})
                raise ServiceUnavailableError(
                    f"OpenFreeMap tile request failed for {z}/{x}/{y}: {exc}",
                    code="openfreemap_unavailable",
                ) from exc

            if response.status_code == 204:
                # Empty ocean/desert tile — valid response with 0 features!
                empty = parse_openfreemap_tile(b"", z, x, y, max_buildings=max_buildings)
                self._cache.set("mvt", key, empty.model_dump(mode="json"))
                return empty

            if response.status_code != 200:
                raise ServiceUnavailableError(
                    f"OpenFreeMap returned HTTP {response.status_code} for tile {z}/{x}/{y}.",
                    code="openfreemap_error",
                )

            parsed = await asyncio.to_thread(
                parse_openfreemap_tile,
                response.content,
                z,
                x,
                y,
                max_buildings=max_buildings,
            )
            self._cache.set("mvt", key, parsed.model_dump(mode="json"))
            return parsed
