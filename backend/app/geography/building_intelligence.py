"""Step 3 Building Intelligence normalization, provenance, search, and spatial relation engine.

Strict honesty rules:
- Never fabricate building names, addresses, floors, heights, or IDs.
- Never treat 3D Tiles metadata as VERIFIED simply because a height property exists.
- Never classify generic `building=yes` or untagged OpenFreeMap massing heuristics as verified types.
- Proximity to a road never implies a verified physical road connection.
- Operates local-first without requiring PostgreSQL/PostGIS.
"""

from __future__ import annotations

import hashlib
import math
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

from app.geography.classification import extract_address
from app.schemas.building_intelligence import (
    BuildingClassification,
    BuildingInspectRequest,
    BuildingIntelligenceRecord,
    BuildingSearchResult,
    ConfidenceStatus,
    IdentifierScheme,
    InfrastructureRelation,
    PropertyProvenance,
    SourceIdentifier,
)
from app.schemas.geography import BuildingFeature, VectorFeature

_MAX_CACHE_ENTRIES = 256
_intel_cache: OrderedDict[str, BuildingIntelligenceRecord] = OrderedDict()
_nearby_cache: OrderedDict[str, list[InfrastructureRelation]] = OrderedDict()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _touch_lru(cache: OrderedDict[str, Any], key: str, value: Any) -> None:
    if key in cache:
        cache.move_to_end(key)
    cache[key] = value
    while len(cache) > _MAX_CACHE_ENTRIES:
        cache.popitem(last=False)


def get_cached_intelligence(building_id: str) -> BuildingIntelligenceRecord | None:
    rec = _intel_cache.get(building_id)
    if rec is not None:
        _intel_cache.move_to_end(building_id)
    return rec


def clear_intelligence_caches() -> None:
    _intel_cache.clear()
    _nearby_cache.clear()


def calculate_polygon_area_m2(ring: list[tuple[float, float]] | None) -> float | None:
    """Compute polygon footprint area (m²) using local metric equirectangular projection."""
    if not ring or len(ring) < 3:
        return None
    pts = list(ring)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) < 3:
        return None
    mid_lat = sum(p[1] for p in pts) / len(pts)
    m_per_lon = 111_320.0 * max(0.05, abs(math.cos(math.radians(mid_lat))))
    m_per_lat = 110_540.0
    area = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i][0] * m_per_lon, pts[i][1] * m_per_lat
        x2, y2 = pts[(i + 1) % n][0] * m_per_lon, pts[(i + 1) % n][1] * m_per_lat
        area += x1 * y2 - x2 * y1
    val = abs(area) * 0.5
    return round(val, 1) if math.isfinite(val) and val > 0.1 else None


_TAG_CLASS_MAP: dict[str, BuildingClassification] = {
    # Residential
    "residential": "residential",
    "apartments": "residential",
    "apartment": "residential",
    "house": "residential",
    "detached": "residential",
    "semidetached_house": "residential",
    "terrace": "residential",
    "dormitory": "residential",
    "bungalow": "residential",
    "cabin": "residential",
    "static_caravan": "residential",
    "single_family": "residential",
    "multifamily": "residential",
    # Commercial
    "commercial": "commercial",
    "office": "commercial",
    "retail": "commercial",
    "shop": "commercial",
    "supermarket": "commercial",
    "kiosk": "commercial",
    "mall": "commercial",
    "hotel": "commercial",
    "bank": "commercial",
    "restaurant": "commercial",
    "cafe": "commercial",
    "marketplace": "commercial",
    # Industrial
    "industrial": "industrial",
    "manufacture": "industrial",
    "factory": "industrial",
    "warehouse": "industrial",
    "storage_tank": "industrial",
    "silo": "industrial",
    "hangar": "industrial",
    # Educational
    "school": "educational",
    "college": "educational",
    "university": "educational",
    "kindergarten": "educational",
    "education": "educational",
    # Healthcare
    "hospital": "healthcare",
    "clinic": "healthcare",
    "doctors": "healthcare",
    "pharmacy": "healthcare",
    "medical": "healthcare",
    # Government
    "government": "government",
    "courthouse": "government",
    "police": "government",
    "fire_station": "government",
    "townhall": "government",
    "embassy": "government",
    "post_office": "government",
    # Institutional / Civic / Cultural / Religious
    "institutional": "institutional",
    "civic": "institutional",
    "public": "institutional",
    "library": "institutional",
    "museum": "institutional",
    "community_centre": "institutional",
    "train_station": "institutional",
    "transportation": "institutional",
    "church": "institutional",
    "cathedral": "institutional",
    "chapel": "institutional",
    "mosque": "institutional",
    "temple": "institutional",
    "shrine": "institutional",
    "synagogue": "institutional",
    "gurdwara": "institutional",
    "monastery": "institutional",
    "religious": "institutional",
    "place_of_worship": "institutional",
    # Mixed use
    "mixed_use": "mixed_use",
    "mixed": "mixed_use",
    # Other explicitly typed structures
    "parking": "other",
    "garage": "other",
    "garages": "other",
    "carport": "other",
    "shed": "other",
    "greenhouse": "other",
    "roof": "other",
    "stadium": "other",
}


def classify_building_with_evidence(
    tags: dict[str, Any],
    provider: str = "",
) -> tuple[BuildingClassification, bool, str | None]:
    """Classify a building strictly from explicit source tag evidence.

    Returns (classification, inferred_from_tags, evidence_label).
    Generic `building=yes` or untagged OpenFreeMap massing heuristics remain `unknown`.
    """
    checks: list[tuple[str, str]] = [
        ("building:use", str(tags.get("building:use", "")).strip().lower()),
        ("building", str(tags.get("building", "")).strip().lower()),
        ("amenity", str(tags.get("amenity", "")).strip().lower()),
        ("class", str(tags.get("class", "")).strip().lower()),
        ("subtype", str(tags.get("subtype", "")).strip().lower()),
    ]
    for key, val in checks:
        if not val or val in {"yes", "building", "construction", "proposed", "unknown"}:
            continue
        if val in _TAG_CLASS_MAP:
            return (_TAG_CLASS_MAP[val], True, f"{key}={val}")

    if tags.get("office"):
        return ("commercial", True, f"office={tags['office']}")
    if tags.get("shop"):
        return ("commercial", True, f"shop={tags['shop']}")

    bldg_tag = str(tags.get("building", "")).strip().lower()
    if bldg_tag and bldg_tag not in {"yes", "building", "construction", "proposed"}:
        return ("other", True, f"building={bldg_tag}")

    # OpenFreeMap vector tiles omit semantic OSM building tags for most footprints.
    if tags.get("source_layer") == "openfreemap_building" or "openfreemap" in provider.lower():
        return ("unknown", False, None)

    return ("unknown", False, None)


def resolve_identifiers(
    *,
    building_id: str | None,
    osm_id: int | None,
    raw_tags: dict[str, Any],
    provider: str,
) -> tuple[str, IdentifierScheme, bool, list[SourceIdentifier]]:
    """Extract genuine stable source IDs; never invent fake external identifiers."""
    ids: list[SourceIdentifier] = []

    gers_id = str(raw_tags.get("gers_id") or "").strip()
    if gers_id:
        ids.append(
            SourceIdentifier(
                scheme="overture_gers",
                value=gers_id,
                label="Overture GERS ID",
                stable=True,
            )
        )

    feature_id = str(raw_tags.get("feature_id") or "").strip()
    if feature_id:
        ids.append(
            SourceIdentifier(
                scheme="provider_feature",
                value=feature_id,
                label="Provider Feature ID",
                stable=True,
            )
        )

    raw_osm_tag = raw_tags.get("osm_id")
    is_openfreemap = (
        raw_tags.get("source_layer") == "openfreemap_building"
        or "openfreemap" in provider.lower()
    )
    if osm_id and not is_openfreemap:
        ids.append(
            SourceIdentifier(
                scheme="osm",
                value=str(osm_id),
                label="OSM ID",
                stable=True,
            )
        )
    elif raw_osm_tag is not None and str(raw_osm_tag).strip():
        ids.append(
            SourceIdentifier(
                scheme="osm",
                value=str(raw_osm_tag).strip(),
                label="OSM ID",
                stable=True,
            )
        )
    elif osm_id and is_openfreemap:
        ids.append(
            SourceIdentifier(
                scheme="openfreemap_tile",
                value=str(osm_id),
                label="OpenFreeMap Tile Feature ID",
                stable=True,
            )
        )

    if ids:
        # Prefer Overture GERS or OSM ID as primary stable identifier.
        primary = next(
            (i for i in ids if i.scheme in {"osm", "overture_gers"}),
            ids[0],
        )
        prefix = {
            "osm": "osm",
            "overture_gers": "overture",
            "provider_feature": "feature",
            "openfreemap_tile": "openfreemap",
            "session_temporary": "session",
        }[primary.scheme]
        return (f"{prefix}:{primary.value}", primary.scheme, True, ids)

    # No genuine source ID exposed — mark explicitly as temporary session ID.
    if building_id and building_id.startswith("session:"):
        sid = building_id
    else:
        raw_seed = f"{provider}:{building_id or 'anon'}:{sorted(raw_tags.keys())[:4]}"
        short = hashlib.blake2b(raw_seed.encode(), digest_size=4).hexdigest()
        sid = f"session:{short}"
    temp = SourceIdentifier(
        scheme="session_temporary",
        value=sid.removeprefix("session:"),
        label="Temporary Session ID (source exposes no stable ID)",
        stable=False,
    )
    return (sid, "session_temporary", False, [temp])


def _parse_float(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        text = str(raw).strip().split()[0].replace(",", "")
        val = float(text)
    except (ValueError, IndexError):
        return None
    return val if math.isfinite(val) else None


def _parse_int(raw: Any) -> int | None:
    val = _parse_float(raw)
    if val is None or val <= 0 or val > 250:
        return None
    return int(round(val))


def _point_to_segment_distance_m(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> float:
    dx = bx - ax
    dy = by - ay
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len_sq))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def _point_in_ring(px: float, py: float, ring_xy: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(ring_xy)
    j = n - 1
    for i in range(n):
        xi, yi = ring_xy[i]
        xj, yj = ring_xy[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _distance_to_feature_m(
    origin_lon: float,
    origin_lat: float,
    feat: VectorFeature,
) -> tuple[float, bool]:
    """Return (distance_m, strictly_contains_point) using local metric projection."""
    coords = feat.coordinates
    if not coords:
        return (float("inf"), False)
    m_per_lon = 111_320.0 * max(0.05, abs(math.cos(math.radians(origin_lat))))
    m_per_lat = 110_540.0
    pts_xy = [((c[0] - origin_lon) * m_per_lon, (c[1] - origin_lat) * m_per_lat) for c in coords]

    if feat.geometry_type == "Point":
        return (math.hypot(pts_xy[0][0], pts_xy[0][1]), False)

    if feat.geometry_type == "Polygon" and len(pts_xy) >= 3:
        if _point_in_ring(0.0, 0.0, pts_xy):
            return (0.0, True)

    best = float("inf")
    n = len(pts_xy)
    for i in range(n - 1):
        d = _point_to_segment_distance_m(0.0, 0.0, pts_xy[i][0], pts_xy[i][1], pts_xy[i + 1][0], pts_xy[i + 1][1])
        if d < best:
            best = d
    if feat.geometry_type == "Polygon" and n >= 3 and pts_xy[0] != pts_xy[-1]:
        d = _point_to_segment_distance_m(0.0, 0.0, pts_xy[-1][0], pts_xy[-1][1], pts_xy[0][0], pts_xy[0][1])
        if d < best:
            best = d
    return (best, False)


def compute_nearby_infrastructure(
    origin_lon: float,
    origin_lat: float,
    features: list[VectorFeature],
    *,
    building_osm_id: int | None = None,
    max_radius_m: float = 250.0,
    limit_per_layer: int = 4,
) -> tuple[list[InfrastructureRelation], bool]:
    """Compute real distances to nearby infrastructure and cache the result.

    Strictly distinguishes `directly_connected` (matching source OSM ID or polygon containment
    for mapped facilities) from `nearby` (spatial proximity only).
    """
    if not features:
        return ([], False)

    sig_seed = f"{round(origin_lat,5)},{round(origin_lon,5)}:{building_osm_id}:{int(max_radius_m)}:{limit_per_layer}:{len(features)}:{features[0].id}:{features[-1].id}"
    cache_key = hashlib.blake2b(sig_seed.encode(), digest_size=12).hexdigest()
    cached = _nearby_cache.get(cache_key)
    if cached is not None:
        _nearby_cache.move_to_end(cache_key)
        return (cached, True)

    grouped: dict[str, list[InfrastructureRelation]] = {}
    for feat in features:
        if feat.layer not in {"roads", "railways", "bridges", "tunnels", "water", "facilities", "parks"}:
            continue
        dist_m, contains = _distance_to_feature_m(origin_lon, origin_lat, feat)
        if not math.isfinite(dist_m) or dist_m > max_radius_m:
            continue

        same_osm = building_osm_id is not None and feat.osm_id == building_osm_id and feat.osm_id > 0
        if same_osm:
            rel = "directly_connected"
            reason = "Shared source OSM identifier."
        elif contains and feat.layer in {"facilities", "parks"}:
            rel = "directly_connected"
            reason = f"Building center lies within mapped {feat.layer} polygon."
        else:
            rel = "nearby"
            if feat.layer == "roads":
                reason = "Proximity only — physical road/driveway access not verified in source data."
            elif feat.layer == "bridges":
                reason = "Proximity to mapped bridge structure."
            elif feat.layer == "water":
                reason = "Proximity to mapped water body/waterway."
            else:
                reason = f"Spatial proximity within {int(max_radius_m)} m."

        mid = feat.coordinates[len(feat.coordinates) // 2]
        grouped.setdefault(feat.layer, []).append(
            InfrastructureRelation(
                id=feat.id,
                osm_id=feat.osm_id if feat.osm_id > 0 else None,
                layer=feat.layer,
                category=feat.category,
                name=feat.name,
                distance_m=round(dist_m, 1),
                relationship=rel,
                relationship_reason=reason,
                source=feat.source,
                center=(mid[0], mid[1]),
            )
        )

    relations: list[InfrastructureRelation] = []
    for layer in ("roads", "railways", "bridges", "water", "facilities", "parks", "tunnels"):
        bucket = grouped.get(layer)
        if not bucket:
            continue
        bucket.sort(key=lambda r: (0 if r.relationship == "directly_connected" else 1, r.distance_m))
        relations.extend(bucket[:limit_per_layer])

    _touch_lru(_nearby_cache, cache_key, relations)
    return (relations, False)


def normalize_building_intelligence(req: BuildingInspectRequest) -> BuildingIntelligenceRecord:
    """Build a normalized BuildingIntelligenceRecord with strict provenance and honesty."""
    tags = dict(req.raw_tags or {})
    provider = req.provider or "Unknown Provider"
    is_reearth = "re:earth" in provider.lower() or "overture" in provider.lower()
    is_openfreemap = (
        tags.get("source_layer") == "openfreemap_building"
        or "openfreemap" in provider.lower()
    )

    bid, id_scheme, id_stable, source_ids = resolve_identifiers(
        building_id=req.building_id,
        osm_id=req.osm_id,
        raw_tags=tags,
        provider=provider,
    )

    # Name
    name_raw = req.name or tags.get("name")
    name = str(name_raw).strip() if name_raw else None
    name_prov = (
        PropertyProvenance(value=name, source=provider, status="VERIFIED")
        if name
        else PropertyProvenance(value=None, source="Unavailable", status="UNAVAILABLE")
    )

    # Address
    addr = req.address or extract_address(tags)
    addr_prov = (
        PropertyProvenance(value=addr, source=provider, status="VERIFIED")
        if addr
        else PropertyProvenance(value=None, source="Unavailable", status="UNAVAILABLE")
    )

    # Classification (strictly tag-evidenced!)
    classification, inferred, evidence = classify_building_with_evidence(tags, provider)
    class_prov = (
        PropertyProvenance(
            value=classification,
            source=provider,
            status="DERIVED",
            note=f"Inferred from tag: {evidence}" if evidence else "Inferred from source metadata.",
        )
        if classification != "unknown"
        else PropertyProvenance(
            value="unknown",
            source="Unavailable",
            status="UNAVAILABLE",
            note="No semantic building classification tag in source metadata.",
        )
    )

    # Height (strict honesty: never mark 3D Tiles or derived heights as VERIFIED!)
    h_val = req.height_m
    if h_val is None:
        h_val = _parse_float(tags.get("height") or tags.get("source_height") or tags.get("render_height"))
    if h_val is not None and h_val > 0:
        height_m = round(float(h_val), 1)
        if req.height_source == "osm_height" or (
            not is_reearth and not is_openfreemap and tags.get("height") is not None
        ):
            h_status: ConfidenceStatus = "VERIFIED"
            h_note = "Explicitly tagged OSM height."
            h_src = "OpenStreetMap"
        elif is_reearth:
            method = str(tags.get("height_method") or "").strip()
            h_status = "ESTIMATED"
            h_src = "Re:Earth 3D Tiles / Overture Maps"
            h_note = (
                f"3D Tiles metadata (height_method={method}) — not independently surveyed."
                if method
                else "3D Tiles metadata height — source survey accuracy unverified."
            )
        elif req.height_source == "osm_levels_estimated" or is_openfreemap:
            h_status = "ESTIMATED"
            h_src = provider
            h_note = str(tags.get("height_note") or "Estimated from mapped height/levels tags.")
        else:
            h_status = "ESTIMATED"
            h_src = provider
            h_note = "Estimated height (no verified survey measurement)."
        height_prov = PropertyProvenance(value=height_m, unit="m", source=h_src, status=h_status, note=h_note)
    else:
        height_m = None
        height_prov = PropertyProvenance(value=None, unit="m", source="Unavailable", status="UNAVAILABLE")

    # Floors
    explicit_levels = _parse_int(tags.get("building:levels") or tags.get("num_floors"))
    if explicit_levels is not None:
        floors: int | None = explicit_levels
        floors_prov = PropertyProvenance(
            value=floors,
            unit="floors",
            source="OpenStreetMap" if tags.get("building:levels") is not None else provider,
            status="VERIFIED",
            note="Directly tagged floor count.",
        )
    elif req.levels is not None and req.levels > 0 and req.levels_quality == "real":
        floors = req.levels
        floors_prov = PropertyProvenance(
            value=floors,
            unit="floors",
            source=provider,
            status="VERIFIED",
            note="Directly tagged floor count.",
        )
    elif req.levels is not None and req.levels > 0:
        floors = req.levels
        floors_prov = PropertyProvenance(
            value=floors,
            unit="floors",
            source="Derived from estimated height",
            status="ESTIMATED",
            note="Estimated via height ÷ 3.2 m (not a mapped floor count).",
        )
    else:
        floors = None
        floors_prov = PropertyProvenance(value=None, unit="floors", source="Unavailable", status="UNAVAILABLE")

    # Min height
    min_h_raw = _parse_float(tags.get("min_height") or tags.get("min_height_m") or tags.get("render_min_height"))
    min_height_m = round(min_h_raw, 1) if min_h_raw is not None and min_h_raw >= 0 else None
    min_h_prov = (
        PropertyProvenance(
            value=min_height_m,
            unit="m",
            source=provider,
            status="ESTIMATED" if is_reearth or is_openfreemap else "VERIFIED",
        )
        if min_height_m is not None
        else PropertyProvenance(value=None, unit="m", source="Unavailable", status="UNAVAILABLE")
    )

    # Ground elevation
    elev_raw = _parse_float(tags.get("ground_elev"))
    ground_elev_m = round(elev_raw, 2) if elev_raw is not None else None
    elev_prov = (
        PropertyProvenance(
            value=ground_elev_m,
            unit="m",
            source=provider,
            status="ESTIMATED",
            note="EGM2008 geoid elevation reported by 3D Tiles." if is_reearth else "Source-reported ground elevation.",
        )
        if ground_elev_m is not None
        else PropertyProvenance(value=None, unit="m", source="Unavailable", status="UNAVAILABLE")
    )

    # Footprint area (derived from polygon geometry or provider-supplied footprint_area_m2)
    area_m2 = calculate_polygon_area_m2(req.polygon)
    if area_m2 is None:
        tag_area = _parse_float(tags.get("footprint_area_m2"))
        if tag_area is not None and tag_area > 0:
            area_m2 = round(tag_area, 1)
    area_prov = (
        PropertyProvenance(
            value=area_m2,
            unit="m²",
            source="Derived from polygon geometry",
            status="DERIVED",
            note="Planar shoelace area using local equirectangular projection.",
        )
        if area_m2 is not None
        else PropertyProvenance(
            value=None,
            unit="m²",
            source="Unavailable",
            status="UNAVAILABLE",
            note="Footprint polygon geometry not exposed by active provider.",
        )
    )

    # Roof info
    roof_shape = str(req.roof_info.get("shape") or tags.get("roof:shape") or "").strip() or None
    roof_material = str(req.roof_info.get("material") or tags.get("roof:material") or "").strip() or None
    roof_colour = str(req.roof_info.get("colour") or tags.get("roof:colour") or "").strip() or None
    roof_prov = (
        PropertyProvenance(
            value={"shape": roof_shape, "material": roof_material, "colour": roof_colour},
            source=provider,
            status="VERIFIED",
        )
        if any((roof_shape, roof_material, roof_colour))
        else PropertyProvenance(value=None, source="Unavailable", status="UNAVAILABLE")
    )

    # Nearby infrastructure
    nearby: list[InfrastructureRelation] = []
    if req.infrastructure_context:
        nearby, _ = compute_nearby_infrastructure(
            req.coordinates[0],
            req.coordinates[1],
            req.infrastructure_context,
            building_osm_id=req.osm_id if not is_openfreemap else None,
            max_radius_m=req.max_radius_m,
            limit_per_layer=req.limit_per_layer,
        )

    provenance = {
        "name": name_prov,
        "address": addr_prov,
        "classification": class_prov,
        "height_m": height_prov,
        "floors": floors_prov,
        "min_height_m": min_h_prov,
        "ground_elevation_m": elev_prov,
        "footprint_area_m2": area_prov,
        "roof": roof_prov,
    }

    available_count = sum(1 for p in provenance.values() if p.status != "UNAVAILABLE")
    total_props = len(provenance)
    availability_summary = f"{available_count} of {total_props} key attributes available"

    raw_type = tags.get("building") or tags.get("class") or req.building_type
    raw_subtype = tags.get("building:use") or tags.get("subtype")

    record = BuildingIntelligenceRecord(
        building_id=bid,
        id_scheme=id_scheme,
        id_is_stable=id_stable,
        name=name,
        address=addr,
        coordinates=req.coordinates,
        building_type=str(raw_type).strip() if raw_type else None,
        building_subtype=str(raw_subtype).strip() if raw_subtype else None,
        classification=classification,
        classification_inferred=inferred,
        classification_evidence=evidence,
        height_m=height_m,
        floors=floors,
        min_height_m=min_height_m,
        ground_elevation_m=ground_elev_m,
        footprint_area_m2=area_m2,
        roof_shape=roof_shape,
        roof_material=roof_material,
        roof_colour=roof_colour,
        provider=provider,
        source_attribution=req.attribution,
        source_identifiers=source_ids,
        provenance=provenance,
        raw_tags=tags,
        nearby_infrastructure=nearby,
        data_availability_summary=availability_summary,
        last_updated_at=_utcnow(),
    )
    _touch_lru(_intel_cache, bid, record)
    return record


def search_buildings(
    buildings: list[BuildingFeature],
    *,
    query: str = "",
    classification: BuildingClassification | None = None,
    provider: str = "OpenFreeMap Global 3D",
    limit: int = 25,
) -> tuple[list[BuildingSearchResult], int]:
    """Search buildings strictly within the provided loaded-area list."""
    q = query.strip().lower()
    matches: list[tuple[int, BuildingSearchResult]] = []

    for b in buildings:
        tags = dict(b.tags or {})
        eff_provider = b.source or provider
        bid, scheme, is_stable, source_ids = resolve_identifiers(
            building_id=b.id,
            osm_id=b.osm_id,
            raw_tags=tags,
            provider=eff_provider,
        )
        cls, _inferred, _evidence = classify_building_with_evidence(tags, eff_provider)

        if classification and cls != classification:
            continue

        reason = ""
        score = 100
        if q:
            name_l = (b.name or "").lower()
            id_candidates = [bid.lower(), b.id.lower(), str(b.osm_id)] + [
                si.value.lower() for si in source_ids
            ]
            if name_l and q == name_l:
                reason = "Exact name match"
                score = 0
            elif name_l and name_l.startswith(q):
                reason = "Name prefix match"
                score = 1
            elif name_l and q in name_l:
                reason = "Name match"
                score = 2
            elif any(q in cid for cid in id_candidates):
                reason = "Building ID match"
                score = 3
            elif q in cls.lower():
                reason = f"Classification match ({cls})"
                score = 4
            else:
                continue
        else:
            reason = f"Classification filter ({cls})" if classification else "Loaded building"
            score = 0 if b.name else 1

        h_status: ConfidenceStatus = (
            "VERIFIED"
            if b.height_source == "osm_height"
            else "ESTIMATED"
            if b.height_m > 0
            else "UNAVAILABLE"
        )
        matches.append(
            (
                score,
                BuildingSearchResult(
                    building_id=bid,
                    id_is_stable=is_stable,
                    id_scheme=scheme,
                    name=b.name,
                    classification=cls,
                    coordinates=b.center,
                    height_m=b.height_m if b.height_m > 0 else None,
                    height_status=h_status,
                    match_reason=reason,
                    provider=b.source,
                ),
            )
        )

    matches.sort(key=lambda item: (item[0], -(item[1].height_m or 0), item[1].name or item[1].building_id))
    total = len(matches)
    return ([m[1] for m in matches[:limit]], total)
