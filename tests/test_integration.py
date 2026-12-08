"""Live integration tests against Hugging Face / GitHub Releases (v2026.12.1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from jp_postal_polygons import Client


@pytest.mark.integration
def test_live_v2026_12_1_info_and_crosswalk(tmp_path: Path) -> None:
    client = Client(version="v2026.12.1", cache_dir=tmp_path / "live_cache")
    info = client.get_metadata()
    assert info.dataset_version == "v2026.12.1"
    assert "areas" in info.available_datasets

    cw = client.get_census_weights(postal_code="4500002")
    assert not cw.empty
