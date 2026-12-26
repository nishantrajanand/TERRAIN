"""Evidence-based OSM building and infrastructure classification helpers.

Strict honesty rules:
- Never guess a building category without supporting OSM tag evidence.
- Generic `building=yes` with no `building:use`/`amenity`/`office`/`shop` tags stays `unknown`.
- Never infer bridges from river crossings; rely strictly on mapped `bridge` tags.
"""

from __future__ import annotations

from typing import Any, Literal

BuildingCategory = Literal[
    "residential",
    "commercial",
    "industrial",
    "office",
    "educational",
    "healthcare",
    "civic",
    "religious",
    "retail",
    "warehouse",
    "parking",
    "other",
    "unknown",
]

RoadCategory = Literal[
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "residential",
    "service",
    "pedestrian",
    "other",
]

InfrastructureFacilityCategory = Literal[
    "airport",
    "railway_station",
    "bus_station",
    "hospital",
    "education",
    "power",
    "water_infrastructure",
    "waste",
]

_BUILDING_TAG_MAP: dict[str, BuildingCategory] = {
    # Residential
    "residential": "residential",
    "apartments": "residential",
    "house": "residential",
    "detached": "residential",
    "semidetached_house": "residential",
    "terrace": "residential",
    "dormitory": "residential",
    "bungalow": "residential",
    "cabin": "residential",
    "static_caravan": "residential",
    # Commercial / Retail / Office
    "commercial": "commercial",
    "hotel": "commercial",
    "retail": "retail",
    "shop": "retail",
    "supermarket": "retail",
    "kiosk": "retail",
    "mall": "retail",
    "office": "office",
    # Industrial / Warehouse
    "industrial": "industrial",
    "manufacture": "industrial",
    "factory": "industrial",
    "warehouse": "warehouse",
    "storage_tank": "warehouse",
    "silo": "warehouse",
    "hangar": "warehouse",
    # Educational
    "school": "educational",
    "university": "educational",
    "college": "educational",
    "kindergarten": "educational",
    # Healthcare
    "hospital": "healthcare",
    "clinic": "healthcare",
    # Civic / Government
    "civic": "civic",
    "government": "civic",
    "public": "civic",
    "courthouse": "civic",
    "fire_station": "civic",
    "police": "civic",
    "townhall": "civic",
    "library": "civic",
    "museum": "civic",
    "train_station": "civic",
    "transportation": "civic",
    # Religious
    "church": "religious",
    "cathedral": "religious",
    "chapel": "religious",
    "mosque": "religious",
    "temple": "religious",
    "shrine": "religious",
    "synagogue": "religious",
    "gurdwara": "religious",
    "monastery": "religious",
    "religious": "religious",
    # Parking
    "parking": "parking",
    "garage": "parking",
    "garages": "parking",
    "carport": "parking",
}

_AMENITY_BUILDING_MAP: dict[str, BuildingCategory] = {
    "school": "educational",
    "college": "educational",
    "university": "educational",
    "kindergarten": "educational",
    "hospital": "healthcare",
    "clinic": "healthcare",
    "doctors": "healthcare",
    "pharmacy": "healthcare",
    "townhall": "civic",
    "courthouse": "civic",
    "police": "civic",
    "fire_station": "civic",
    "library": "civic",
    "post_office": "civic",
    "community_centre": "civic",
    "place_of_worship": "religious",
    "parking": "parking",
    "bank": "commercial",
    "restaurant": "commercial",
    "cafe": "commercial",
    "marketplace": "retail",
}


def classify_building(tags: dict[str, Any]) -> BuildingCategory:
    """Classify a building strictly from explicit OSM tags; default to 'unknown'."""
    use_tag = str(tags.get("building:use", "")).strip().lower()
    if use_tag and use_tag in _BUILDING_TAG_MAP:
        return _BUILDING_TAG_MAP[use_tag]

    bldg_tag = str(tags.get("building", "")).strip().lower()
    if bldg_tag and bldg_tag not in {"yes", "building", "construction", "proposed"}:
        if bldg_tag in _BUILDING_TAG_MAP:
            return _BUILDING_TAG_MAP[bldg_tag]

    amenity = str(tags.get("amenity", "")).strip().lower()
    if amenity and amenity in _AMENITY_BUILDING_MAP:
        return _AMENITY_BUILDING_MAP[amenity]

    if tags.get("office"):
        return "office"
    if tags.get("shop"):
        return "retail"

    if bldg_tag and bldg_tag not in {"yes", "building", ""}:
        return "other"
    return "unknown"


def extract_address(tags: dict[str, Any]) -> str | None:
    """Build a human-readable address string only from present addr:* tags."""
    street_parts = [
        str(tags["addr:housenumber"]).strip() if tags.get("addr:housenumber") else "",
        str(tags["addr:street"]).strip() if tags.get("addr:street") else "",
    ]
    street = " ".join(p for p in street_parts if p)
    parts = [
        street,
        str(tags["addr:suburb"]).strip() if tags.get("addr:suburb") else "",
        str(tags["addr:city"]).strip() if tags.get("addr:city") else "",
        str(tags["addr:postcode"]).strip() if tags.get("addr:postcode") else "",
    ]
    joined = ", ".join(p for p in parts if p)
    return joined or None


def extract_roof_info(tags: dict[str, Any]) -> dict[str, Any]:
    """Return available roof attributes without inventing missing values."""
    info: dict[str, Any] = {}
    if tags.get("roof:shape"):
        info["shape"] = str(tags["roof:shape"]).strip()
    if tags.get("roof:material"):
        info["material"] = str(tags["roof:material"]).strip()
    if tags.get("roof:colour"):
        info["colour"] = str(tags["roof:colour"]).strip()
    if tags.get("roof:levels"):
        info["levels"] = str(tags["roof:levels"]).strip()
    return info


def classify_road(highway_tag: Any) -> RoadCategory:
    """Normalize OSM highway tag into TERRAIN's road category taxonomy."""
    val = str(highway_tag or "").strip().lower()
    if val in {"motorway", "motorway_link"}:
        return "motorway"
    if val in {"trunk", "trunk_link"}:
        return "trunk"
    if val in {"primary", "primary_link"}:
        return "primary"
    if val in {"secondary", "secondary_link"}:
        return "secondary"
    if val in {"tertiary", "tertiary_link"}:
        return "tertiary"
    if val in {"residential", "living_street", "unclassified"}:
        return "residential"
    if val in {"service", "track", "road"}:
        return "service"
    if val in {"pedestrian", "footway", "path", "steps", "cycleway"}:
        return "pedestrian"
    return "other"


def classify_facility(tags: dict[str, Any]) -> InfrastructureFacilityCategory | None:
    """Identify mapped civic/utility/transit facilities from OSM tags."""
    aeroway = str(tags.get("aeroway", "")).strip().lower()
    if aeroway in {"aerodrome", "terminal", "helipad"}:
        return "airport"

    railway = str(tags.get("railway", "")).strip().lower()
    if railway in {"station", "halt", "tram_stop"}:
        return "railway_station"

    amenity = str(tags.get("amenity", "")).strip().lower()
    if amenity == "bus_station":
        return "bus_station"
    if amenity in {"hospital", "clinic"}:
        return "hospital"
    if amenity in {"school", "college", "university"}:
        return "education"
    if amenity in {"waste_disposal", "recycling", "waste_transfer_station"}:
        return "waste"

    if tags.get("power") in {"substation", "plant", "generator", "tower", "line"}:
        return "power"

    man_made = str(tags.get("man_made", "")).strip().lower()
    if man_made in {"water_tower", "water_works", "wastewater_plant", "reservoir_covered"}:
        return "water_infrastructure"

    return None


def parse_lanes(raw: Any) -> int | None:
    if raw is None:
        return None
    try:
        val = int(float(str(raw).strip().split(";")[0]))
    except ValueError:
        return None
    return val if 1 <= val <= 20 else None


def is_truthy_osm_flag(raw: Any) -> bool:
    val = str(raw or "").strip().lower()
    return bool(val) and val not in {"no", "false", "0"}
