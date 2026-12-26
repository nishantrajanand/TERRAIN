"""Unit tests for global OpenFreeMap MVT tile math, footprint estimation, and API bounds."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.geography.providers.openfreemap import (
    _estimate_building_height,
    _infer_massing_category,
    _ring_area_m2,
    tile_to_bbox,
)
from app.main import app


def test_tile_to_bbox_valid_wgs84():
    bbox = tile_to_bbox(14, 11553, 7334)  # Pune region
    assert bbox.south < bbox.north
    assert bbox.west < bbox.east
    assert 18.4 < bbox.south < 18.6
    assert 73.7 < bbox.west < 74.0


def test_footprint_height_estimation_varies_by_area():
    shed = _estimate_building_height(25.0, 11)
    house = _estimate_building_height(80.0, 11)
    midrise = _estimate_building_height(220.0, 11)
    block = _estimate_building_height(550.0, 11)
    assert shed < house < midrise <= block


def test_ring_area_m2_and_massing_category():
    # ~100m x 100m square near equator
    sq = [(0.0, 0.0), (0.0009, 0.0), (0.0009, 0.0009), (0.0, 0.0009), (0.0, 0.0)]
    area = _ring_area_m2(sq)
    assert 8_000 < area < 12_000
    assert _infer_massing_category(120.0, 400.0) == "office"
    assert _infer_massing_category(28.0, 300.0) == "commercial"
    assert _infer_massing_category(11.0, 1500.0) == "warehouse"
    assert _infer_massing_category(12.0, 180.0) == "residential"


def test_global_tile_endpoint_rejects_out_of_range_zoom():
    client = TestClient(app)
    r = client.get("/api/v1/geography/tile/5/10/10")
    assert r.status_code == 422
    r2 = client.get("/api/v1/geography/tile/14/99999/0")
    assert r2.status_code == 422
