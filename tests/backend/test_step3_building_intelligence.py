"""Automated tests for Step 3 Building Intelligence normalization, provenance, search, and APIs."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.geography.building_intelligence import (
    calculate_polygon_area_m2,
    classify_building_with_evidence,
    clear_intelligence_caches,
    compute_nearby_infrastructure,
    normalize_building_intelligence,
    search_buildings,
)
from app.main import app
from app.schemas.building_intelligence import BuildingInspectRequest
from app.schemas.geography import BuildingFeature, VectorFeature


def _sample_osm_building() -> BuildingFeature:
    return BuildingFeature(
        id="building:4201",
        osm_id=4201,
        name="City General Hospital",
        category="healthcare",
        building_type="hospital",
        address="10 Main St, Pune",
        polygon=[
            (73.8540, 18.5210),
            (73.8542, 18.5210),
            (73.8542, 18.5212),
            (73.8540, 18.5212),
            (73.8540, 18.5210),
        ],
        center=(73.8541, 18.5211),
        height_m=24.0,
        height_source="osm_height",
        height_quality="real",
        levels=6,
        levels_quality="real",
        roof_info={"shape": "flat", "material": "concrete"},
        source="OpenStreetMap Overpass API",
        tags={
            "building": "hospital",
            "building:levels": "6",
            "height": "24",
            "addr:street": "Main St",
            "addr:housenumber": "10",
            "roof:shape": "flat",
            "roof:material": "concrete",
        },
    )


def _sample_infra() -> list[VectorFeature]:
    return [
        VectorFeature(
            id="road:100",
            osm_id=100,
            layer="roads",
            category="primary",
            name="MG Road",
            geometry_type="LineString",
            coordinates=[(73.8540, 18.5213), (73.8544, 18.5213)],
            source="OpenFreeMap (OpenMapTiles)",
        ),
        VectorFeature(
            id="water:200",
            osm_id=200,
            layer="water",
            category="river",
            name="Mutha River",
            geometry_type="LineString",
            coordinates=[(73.8550, 18.5210), (73.8550, 18.5215)],
            source="OpenFreeMap (OpenMapTiles)",
        ),
        VectorFeature(
            id="facility:4201",
            osm_id=4201,
            layer="facilities",
            category="hospital",
            name="City General Hospital",
            geometry_type="Point",
            coordinates=[(73.8541, 18.5211)],
            source="OpenStreetMap Overpass API",
        ),
        VectorFeature(
            id="park:300",
            osm_id=300,
            layer="parks",
            category="park",
            name="Central Park",
            geometry_type="Polygon",
            coordinates=[
                (73.8535, 18.5205),
                (73.8545, 18.5205),
                (73.8545, 18.5215),
                (73.8535, 18.5215),
                (73.8535, 18.5205),
            ],
            source="OpenFreeMap (OpenMapTiles)",
        ),
    ]


def test_osm_height_verified_and_area_derived() -> None:
    clear_intelligence_caches()
    b = _sample_osm_building()
    rec = normalize_building_intelligence(
        BuildingInspectRequest(
            provider=b.source,
            attribution=b.attribution,
            building_id=b.id,
            osm_id=b.osm_id,
            name=b.name,
            coordinates=b.center,
            polygon=b.polygon,
            height_m=b.height_m,
            height_source=b.height_source,
            height_quality=b.height_quality,
            levels=b.levels,
            levels_quality=b.levels_quality,
            address=b.address,
            building_type=b.building_type,
            roof_info=b.roof_info,
            raw_tags=b.tags,
            infrastructure_context=_sample_infra(),
        )
    )
    assert rec.building_id == "osm:4201"
    assert rec.id_scheme == "osm"
    assert rec.id_is_stable is True
    assert rec.classification == "healthcare"
    assert rec.classification_inferred is True
    assert rec.classification_evidence == "building=hospital"
    assert rec.provenance["height_m"].status == "VERIFIED"
    assert rec.provenance["floors"].status == "VERIFIED"
    assert rec.provenance["footprint_area_m2"].status == "DERIVED"
    assert rec.footprint_area_m2 is not None and rec.footprint_area_m2 > 400
    assert rec.provenance["roof"].status == "VERIFIED"


def test_reearth_3d_tiles_height_not_blindly_verified() -> None:
    clear_intelligence_caches()
    rec = normalize_building_intelligence(
        BuildingInspectRequest(
            provider="Re:Earth Buildings",
            attribution="Re:Earth Buildings · Overture Maps",
            coordinates=(-73.98487, 40.75723),
            height_m=152.0,
            height_source="3d_tiles_metadata",
            raw_tags={
                "name": "Millennium Hotel Broadway Times Square",
                "class": "hotel",
                "subtype": "commercial",
                "gers_id": "bf890fb1-0495-41f5-8808-3841b525e57e",
                "feature_id": "16066081001441646966",
                "height": 152,
                "height_method": "explicit",
                "ground_elev": -16.02,
            },
        )
    )
    assert rec.building_id == "overture:bf890fb1-0495-41f5-8808-3841b525e57e"
    assert rec.id_scheme == "overture_gers"
    assert rec.id_is_stable is True
    assert rec.classification == "commercial"
    assert rec.classification_evidence == "class=hotel"
    assert rec.provenance["height_m"].status == "ESTIMATED"
    assert "height_method=explicit" in (rec.provenance["height_m"].note or "")
    assert rec.provenance["floors"].status == "UNAVAILABLE"
    assert rec.provenance["footprint_area_m2"].status == "UNAVAILABLE"
    assert rec.provenance["address"].status == "UNAVAILABLE"
    assert rec.ground_elevation_m == -16.02


def test_missing_metadata_and_generic_building_yes_stay_unknown_and_temp_id() -> None:
    cls, inferred, evidence = classify_building_with_evidence({"building": "yes"})
    assert cls == "unknown"
    assert inferred is False
    assert evidence is None

    cls2, inferred2, evidence2 = classify_building_with_evidence(
        {"source_layer": "openfreemap_building"},
        provider="OpenFreeMap Global 3D",
    )
    assert cls2 == "unknown"
    assert inferred2 is False
    assert evidence2 is None

    rec = normalize_building_intelligence(
        BuildingInspectRequest(
            provider="Custom 3D Tiles",
            coordinates=(0.0, 0.0),
            raw_tags={},
        )
    )
    assert rec.id_scheme == "session_temporary"
    assert rec.id_is_stable is False
    assert rec.building_id.startswith("session:")
    assert rec.provenance["height_m"].status == "UNAVAILABLE"
    assert rec.provenance["name"].status == "UNAVAILABLE"
    assert rec.provenance["classification"].status == "UNAVAILABLE"


def test_nearby_infrastructure_distinguishes_proximity_from_connection() -> None:
    clear_intelligence_caches()
    relations, cached1 = compute_nearby_infrastructure(
        73.8541,
        18.5211,
        _sample_infra(),
        building_osm_id=4201,
        max_radius_m=250.0,
    )
    assert cached1 is False
    by_layer = {r.layer: r for r in relations}
    # Proximity to road must NEVER be marked directly_connected!
    assert by_layer["roads"].relationship == "nearby"
    assert by_layer["roads"].distance_m < 30.0
    assert by_layer["water"].relationship == "nearby"
    # Shared OSM ID and park containment ARE evidenced directly_connected relations.
    assert by_layer["facilities"].relationship == "directly_connected"
    assert by_layer["parks"].relationship == "directly_connected"

    # Second call hits LRU cache.
    relations2, cached2 = compute_nearby_infrastructure(
        73.8541,
        18.5211,
        _sample_infra(),
        building_osm_id=4201,
        max_radius_m=250.0,
    )
    assert cached2 is True
    assert len(relations2) == len(relations)


def test_polygon_area_calculation() -> None:
    area = calculate_polygon_area_m2(
        [(0.0, 0.0), (0.0001, 0.0), (0.0001, 0.0001), (0.0, 0.0001), (0.0, 0.0)]
    )
    assert area is not None
    assert 110.0 < area < 135.0
    assert calculate_polygon_area_m2([(0.0, 0.0), (0.0, 0.0)]) is None


def test_building_search_by_name_id_classification_and_empty() -> None:
    b1 = _sample_osm_building()
    b2 = BuildingFeature(
        id="building:9902",
        osm_id=9902,
        name="Metro Central Office",
        category="office",
        polygon=[(73.85, 18.52), (73.851, 18.52), (73.851, 18.521), (73.85, 18.52)],
        center=(73.8505, 18.5205),
        height_m=42.0,
        height_source="osm_levels_estimated",
        height_quality="estimated",
        tags={"building": "office", "source_layer": "osm"},
    )
    r_name, t_name = search_buildings([b1, b2], query="hospital")
    assert t_name == 1 and r_name[0].building_id == "osm:4201"

    r_id, t_id = search_buildings([b1, b2], query="9902")
    assert t_id == 1 and r_id[0].name == "Metro Central Office"

    r_cls, t_cls = search_buildings([b1, b2], classification="commercial")
    assert t_cls == 1 and r_cls[0].building_id == "osm:9902"

    r_empty, t_empty = search_buildings([b1, b2], query="zzzz-no-match")
    assert t_empty == 0 and r_empty == []


def test_building_intelligence_api_endpoints() -> None:
    clear_intelligence_caches()
    client = TestClient(app)

    b = _sample_osm_building()
    inspect_res = client.post(
        "/api/v1/geography/buildings/inspect",
        json={
            "provider": b.source,
            "attribution": b.attribution,
            "building_id": b.id,
            "osm_id": b.osm_id,
            "name": b.name,
            "coordinates": list(b.center),
            "polygon": [list(p) for p in b.polygon],
            "height_m": b.height_m,
            "height_source": b.height_source,
            "height_quality": b.height_quality,
            "levels": b.levels,
            "levels_quality": b.levels_quality,
            "raw_tags": b.tags,
            "infrastructure_context": [f.model_dump(mode="json") for f in _sample_infra()],
        },
    )
    assert inspect_res.status_code == 200
    body = inspect_res.json()
    assert body["building_id"] == "osm:4201"
    assert body["provenance"]["height_m"]["status"] == "VERIFIED"

    # Cached intelligence & provenance endpoints work without PostgreSQL!
    get_res = client.get("/api/v1/geography/buildings/osm:4201/intelligence")
    assert get_res.status_code == 200
    assert get_res.json()["name"] == "City General Hospital"

    prov_res = client.get("/api/v1/geography/buildings/osm:4201/provenance")
    assert prov_res.status_code == 200
    assert prov_res.json()["cached"] is True

    # Search endpoint works on loaded_area scope without PostgreSQL.
    search_res = client.post(
        "/api/v1/geography/buildings/search",
        json={
            "query": "Hospital",
            "buildings": [b.model_dump(mode="json")],
        },
    )
    assert search_res.status_code == 200
    assert search_res.json()["scope"] == "loaded_area"
    assert search_res.json()["total_matches"] == 1

    # Nearby infrastructure endpoint caches cleanly.
    near_res = client.post(
        "/api/v1/geography/buildings/nearby-infrastructure",
        json={
            "building_id": "osm:4201",
            "coordinates": list(b.center),
            "features": [f.model_dump(mode="json") for f in _sample_infra()],
        },
    )
    assert near_res.status_code == 200
    assert near_res.json()["total_found"] >= 3
