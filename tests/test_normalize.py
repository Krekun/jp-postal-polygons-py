"""Tests for input normalization and validation."""

from __future__ import annotations

import math
from typing import Any, cast

import pytest

from jp_postal_polygons.normalize import (
    normalize_filter_values,
    normalize_municipality_code,
    normalize_postal_code,
    normalize_pref_code,
    validate_coordinates,
    validate_version_segment,
)


def test_normalize_postal_code() -> None:
    assert normalize_postal_code("0600001") == "0600001"
    assert normalize_postal_code("450-0002") == "4500002"
    assert normalize_postal_code("４５０ー０００２") == "4500002"
    assert normalize_postal_code(" 060−0001 ") == "0600001"

    with pytest.raises(ValueError):
        normalize_postal_code(cast(Any, 600001))
    with pytest.raises(ValueError):
        normalize_postal_code("123456")
    with pytest.raises(ValueError):
        normalize_postal_code("abcdefg")


def test_normalize_pref_and_municipality() -> None:
    assert normalize_pref_code("01") == "01"
    assert normalize_pref_code("２３") == "23"
    with pytest.raises(ValueError):
        normalize_pref_code(cast(Any, 23))
    with pytest.raises(ValueError):
        normalize_pref_code("48")
    with pytest.raises(ValueError):
        normalize_pref_code("00")

    assert normalize_municipality_code("01101") == "01101"
    assert normalize_municipality_code("２３１０５") == "23105"
    with pytest.raises(ValueError):
        normalize_municipality_code(cast(Any, 1101))


def test_normalize_filter_values() -> None:
    assert normalize_filter_values(None, normalize_pref_code, "pref") is None
    assert normalize_filter_values("23", normalize_pref_code, "pref") == ("23",)
    assert normalize_filter_values(["23", "01", "23"], normalize_pref_code, "pref") == ("23", "01")
    with pytest.raises(ValueError):
        normalize_filter_values([], normalize_pref_code, "pref")


def test_validate_coordinates() -> None:
    assert validate_coordinates(lat=35.17, lon=136.88) == (35.17, 136.88)
    with pytest.raises(ValueError):
        validate_coordinates(lat=cast(Any, True), lon=136.88)
    with pytest.raises(ValueError):
        validate_coordinates(lat=math.nan, lon=136.88)
    with pytest.raises(ValueError):
        validate_coordinates(lat=math.inf, lon=136.88)
    with pytest.raises(ValueError):
        validate_coordinates(lat=91.0, lon=136.88)
    with pytest.raises(ValueError):
        validate_coordinates(lat=35.0, lon=181.0)


def test_validate_version_segment() -> None:
    assert validate_version_segment("v2026.12.1") == "v2026.12.1"
    with pytest.raises(ValueError):
        validate_version_segment("../evil")
    with pytest.raises(ValueError):
        validate_version_segment("a/b")
