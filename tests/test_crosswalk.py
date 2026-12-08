"""Tests for get_census_weights()."""

from __future__ import annotations

from pathlib import Path

from jp_postal_polygons import Client


def test_get_census_weights_retains_and_filters_unallocated_rows(
    synthetic_data_dir: Path,
) -> None:
    client = Client(data_dir=synthetic_data_dir)

    all_df = client.get_census_weights(prefecture="23")
    assert len(all_df) == 2
    assert all_df["postal_code"].isna().sum() == 1

    alloc_df = client.get_census_weights(prefecture="23", include_unallocated=False)
    assert len(alloc_df) == 1
    assert alloc_df.iloc[0]["postal_code"] == "4500002"

    # Explicit postal_code filter never includes NULL rows
    postal_df = client.get_census_weights(postal_code="4500002", include_unallocated=True)
    assert len(postal_df) == 1
    assert postal_df.iloc[0]["postal_code"] == "4500002"
