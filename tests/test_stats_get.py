"""Tests for get_statistics(), get_population(), get_households(), and get_area()."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import geopandas as gpd
import pandas as pd
import pyarrow.parquet as pq
import pytest

from jp_postal_polygons import Client


def test_get_statistics_projects_without_geometry_and_supports_geometry_true(
    synthetic_data_dir: Path,
) -> None:
    client = Client(data_dir=synthetic_data_dir)

    with pytest.raises(ValueError):
        client.get_statistics(variables=["geometry"])
    with pytest.raises(ValueError):
        client.get_statistics(variables=["non_existent_col"])

    observed_columns: list[list[str] | None] = []
    orig_read_table = pq.read_table

    def spy_read_table(source: object, columns: list[str] | None = None, **kwargs: object):
        observed_columns.append(columns)
        return orig_read_table(source, columns=columns, **kwargs)  # type: ignore[arg-type]

    with patch("jp_postal_polygons.loader.pq.read_table", side_effect=spy_read_table):
        df = client.get_statistics(prefecture="23", variables=["postal_code", "population_est"])

    assert isinstance(df, pd.DataFrame)
    assert not isinstance(df, gpd.GeoDataFrame)
    assert observed_columns == [["postal_code", "population_est"]]
    assert list(df.columns) == ["postal_code", "population_est"]
    assert len(df) == 1
    assert df.iloc[0]["postal_code"] == "4500002"

    # Empty result preserves columns
    empty_df = client.get_statistics(prefecture="47", variables=["postal_code", "population_est"])
    assert empty_df.empty
    assert list(empty_df.columns) == ["postal_code", "population_est"]

    # geometry=True returns GeoDataFrame with CRS
    gdf = client.get_statistics(
        prefecture="23",
        variables=["postal_code", "population_est"],
        geometry=True,
    )
    assert isinstance(gdf, gpd.GeoDataFrame)
    assert gdf.crs is not None
    assert "geometry" in gdf.columns


def test_get_population_and_households_wrappers(synthetic_data_dir: Path) -> None:
    client = Client(data_dir=synthetic_data_dir)

    pop_df = client.get_population(prefecture="23")
    assert isinstance(pop_df, pd.DataFrame)
    assert not isinstance(pop_df, gpd.GeoDataFrame)
    assert "population_est" in pop_df.columns
    assert "population_density_km2" in pop_df.columns
    assert "geometry" not in pop_df.columns

    pop_gdf = client.get_population(prefecture="23", geometry=True)
    assert isinstance(pop_gdf, gpd.GeoDataFrame)
    assert "geometry" in pop_gdf.columns

    hh_df = client.get_households(postal_code="450-0002")
    assert isinstance(hh_df, pd.DataFrame)
    assert "households_est" in hh_df.columns
    assert "household_density_km2" in hh_df.columns

    hh_gdf = client.get_households(postal_code="450-0002", geometry=True)
    assert isinstance(hh_gdf, gpd.GeoDataFrame)
    assert "geometry" in hh_gdf.columns


def test_get_statistics_matches_get_geography_attributes(synthetic_data_dir: Path) -> None:
    client = Client(data_dir=synthetic_data_dir)
    s_df = client.get_statistics(postal_code="4500002")
    l_gdf = client.get_geography(postal_code="4500002")
    assert s_df["population_est"].tolist() == l_gdf["population_est"].tolist()
    assert s_df["municipality_code"].tolist() == l_gdf["municipality_code"].tolist()


def test_get_area_multi_municipality_missing_population_and_statuses(
    synthetic_data_dir: Path,
) -> None:
    client = Client(data_dir=synthetic_data_dir)

    # Multi-municipality 6180000: 26303 has pop=100, hh=40; 27210 has pop=None, hh=60
    res = client.get_area("6180000")
    assert res.status == "partial"
    assert len(res.records) == 2
    assert res.population_est is None
    assert res.population_complete is False
    assert res.households_est == 100.0
    assert res.households_complete is True
    assert res.is_partial is True

    # Municipality filter with 0 matches -> None & False completeness
    empty = client.get_area("6180000", municipality="01101")
    assert empty.records == ()
    assert empty.population_est is None
    assert empty.households_est is None
    assert empty.population_complete is False
    assert empty.households_complete is False
    assert empty.search_scope == "01101"

    # Excluded / deferred / not_found
    assert client.get_area("100-6090").status == "excluded"
    assert client.get_area("100-0099").status == "deferred"
    assert client.get_area("999-9999").status == "not_found"


def test_get_area_without_status_file_returns_unknown(synthetic_data_dir: Path) -> None:
    (synthetic_data_dir / "postal_status.parquet").unlink()
    client = Client(data_dir=synthetic_data_dir)
    res = client.get_area("9999999")
    assert res.status == "unknown"
