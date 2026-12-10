"""Immutable data models returned by jp-postal-polygons APIs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

PostalStatus = Literal[
    "found", "partial", "deferred", "excluded", "special", "not_found", "unknown"
]
LocationStatus = Literal["found", "ambiguous", "no_match"]
DatasetName = Literal["areas", "status", "crosswalk", "special"]
SpecialPostcodeKind = Literal["building_floor", "large_office", "po_box"]
SourceMode = Literal["remote", "offline", "data_dir"]


@dataclass(frozen=True)
class PostalRecord:
    """Single municipality-level postal area attribute record."""

    postal_code: str
    pref_code: str
    municipality_code: str
    ward_name: str
    postal_town: str
    is_partial: bool
    population_est: float | None
    households_est: float | None
    area_m2: float | None
    centroid_lon: float | None
    centroid_lat: float | None
    repr_lon: float | None
    repr_lat: float | None
    confidence_level: str | None
    quality_flags: str | None
    status: str | None = None


@dataclass(frozen=True)
class SpecialPostcodeRecord:
    """Single special postcode attribute record (building floor, large office, or PO box)."""

    postal_code: str
    kind: str
    pref_code: str
    municipality_code: str
    pref_raw: str
    city_raw: str
    town_raw: str
    address_detail_raw: str | None
    office_name_raw: str | None
    office_kana_raw: str | None
    is_pobox: bool
    building_id: str | None
    building_name: str | None
    floor_label: str | None
    floor_number: int | None
    parent_postal_code: str | None
    location_precision: str
    geocode_method: str
    geocode_reason: str


@dataclass(frozen=True)
class PostalLookup:
    """Result of ``get_area()`` for a 7-digit postal code.

    If any record lacks an estimate, ``population_est`` / ``households_est`` is
    ``None`` and the corresponding ``*_complete`` flag is ``False``.
    """

    postal_code: str
    status: PostalStatus
    records: tuple[PostalRecord, ...]
    population_est: float | None
    households_est: float | None
    is_partial: bool
    dataset_version: str
    quality_flags: tuple[str, ...]
    population_complete: bool
    households_complete: bool
    search_scope: str | None = None
    warnings: tuple[str, ...] = ()
    special_records: tuple[SpecialPostcodeRecord, ...] = ()


@dataclass(frozen=True)
class LocationMatch:
    """Single candidate polygon matched by Client.locate()."""

    postal_code: str
    pref_code: str
    municipality_code: str
    ward_name: str
    postal_town: str
    is_partial: bool
    population_est: float | None
    households_est: float | None
    confidence_level: str | None
    quality_flags: str | None


@dataclass(frozen=True)
class LocationResult:
    """Result of Client.locate() point-in-polygon search."""

    status: LocationStatus
    matches: tuple[LocationMatch, ...]
    dataset_version: str
    search_scope: str | None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class DatasetInfo:
    """Result of ``get_metadata()``: version, provenance, license, and cache summary."""

    dataset_version: str
    schema_version: str | None
    census_year: int | None
    boundary_year: int | str | None
    postal_version: str | None
    crs: str
    license: str
    attribution: str
    available_datasets: tuple[str, ...]
    cached_datasets: tuple[str, ...]
    source_mode: SourceMode


@dataclass(frozen=True)
class DownloadResult:
    """Result of Client.download()."""

    dataset_version: str
    downloaded: tuple[str, ...]
    already_cached: tuple[str, ...]
    unavailable: tuple[str, ...]
    total_bytes: int
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class CacheVersionInfo:
    """Cache usage summary for a single dataset version."""

    version: str
    datasets: tuple[str, ...]
    total_bytes: int


@dataclass(frozen=True)
class CacheInfo:
    """Overall local cache status."""

    cache_dir: str
    versions: tuple[CacheVersionInfo, ...]
    total_bytes: int
