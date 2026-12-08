"""Tests for get_geography(), get_geojson(), and locate() spatial operations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jp_postal_polygons import Client


def test_get_geography_and_get_geojson_feature_collection(synthetic_data_dir: Path) -> None:
    client = Client(data_dir=synthetic_data_dir)
    gdf = client.get_geography(
        postal_code="6180000",
        columns=["postal_code", "municipality_code"],
    )
    assert len(gdf) == 2
    assert gdf.crs is not None
    assert "geometry" in gdf.columns

    # get_geojson() does NOT union multi-municipality records
    fc = client.get_geojson("6180000")
    assert fc["type"] == "FeatureCollection"
    assert len(fc["features"]) == 2

    empty_fc = client.get_geojson("9999999")
    assert empty_fc == {"type": "FeatureCollection", "features": []}


def test_locate_keyword_only_and_geometry_edge_cases(synthetic_data_dir: Path) -> None:
    client = Client(data_dir=synthetic_data_dir)

    locate_fn: Any = client.locate
    with pytest.raises(TypeError):
        locate_fn(35.17, 136.88)

    # Inside Nagoya polygon (4500002)
    found = client.locate(lat=35.17, lon=136.885)
    assert found.status == "found"
    assert len(found.matches) == 1
    assert found.matches[0].postal_code == "4500002"

    # Swapped lat/lon (lat > 90) -> ValueError
    with pytest.raises(ValueError):
        client.locate(lat=136.885, lon=35.17)

    # Hole interior of 0600001 -> no_match
    hole_inside = client.locate(lat=43.15, lon=141.15, prefecture="01")
    assert hole_inside.status == "no_match"

    # Hole boundary of 0600001 -> found
    hole_edge = client.locate(lat=43.1, lon=141.15, prefecture="01")
    assert hole_edge.status == "found"
    assert hole_edge.matches[0].postal_code == "0600001"

    # Shared edge between 26303 and 27210 (both 6180000) -> ambiguous
    shared = client.locate(lat=34.85, lon=135.7)
    assert shared.status == "ambiguous"
    assert [m.municipality_code for m in shared.matches] == ["26303", "27210"]

    # STRtree cache populated per scope
    assert None in client._spatial_indexes
    assert "01" in client._spatial_indexes
