"""jp-postal-polygons: Lightweight Python client for Japanese postal polygons."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal, overload

import geopandas as gpd
import pandas as pd

from ._version import __version__
from .client import Client
from .errors import (
    DatasetUnavailableError,
    IntegrityError,
    OfflineDataMissingError,
    PostalPolygonsError,
    UnsupportedSchemaError,
)
from .models import (
    CacheInfo,
    CacheVersionInfo,
    DatasetInfo,
    DownloadResult,
    LocationMatch,
    LocationResult,
    PostalLookup,
    PostalRecord,
    SpecialPostcodeKind,
    SpecialPostcodeRecord,
)

_default_client: Client | None = None


def _get_default_client() -> Client:
    global _default_client
    if _default_client is None:
        _default_client = Client()
    return _default_client


def get_area(
    postal_code: str,
    municipality: str | None = None,
    *,
    include_special: bool = False,
) -> PostalLookup:
    """Look up attributes and resolution status for a single 7-digit postal code.

    Args:
        postal_code: 7-digit postal code string (e.g. ``"450-0002"``).
            Integers are rejected to preserve leading zeros.
        municipality: Optional 5-digit municipality code to narrow results.
        include_special: If ``True``, also query ``special_postcodes.parquet``
            (building floors, large offices, PO boxes) and populate
            ``special_records``. Defaults to ``False``.

    Returns:
        ``PostalLookup`` containing ``status`` (``"found"``, ``"partial"``,
        ``"deferred"``, ``"excluded"``, ``"special"``, ``"not_found"``, or
        ``"unknown"``), municipality-level ``records``, optional
        ``special_records``, and aggregated estimates.

    Notes:
        - Does not load geometry into memory.
        - First online call downloads the nationwide Parquet (~273 MB) to local cache.

    Examples:
        >>> area = jpp.get_area("450-0002")
        >>> area.status, area.population_est
    """
    return _get_default_client().get_area(
        postal_code,
        municipality=municipality,
        include_special=include_special,
    )


@overload
def get_special_postcodes(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    kind: SpecialPostcodeKind | Sequence[SpecialPostcodeKind] | None = None,
    variables: Sequence[str] | None = None,
    geometry: Literal[False] = False,
) -> pd.DataFrame: ...


@overload
def get_special_postcodes(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    kind: SpecialPostcodeKind | Sequence[SpecialPostcodeKind] | None = None,
    variables: Sequence[str] | None = None,
    geometry: Literal[True],
) -> gpd.GeoDataFrame: ...


def get_special_postcodes(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    kind: SpecialPostcodeKind | Sequence[SpecialPostcodeKind] | None = None,
    variables: Sequence[str] | None = None,
    geometry: bool = False,
) -> pd.DataFrame | gpd.GeoDataFrame:
    """Return special postcodes (building floors, large offices, PO boxes).

    Args:
        prefecture: 2-digit prefecture code(s) as strings (e.g. ``"13"``).
        municipality: 5-digit municipality code(s) as strings (e.g. ``"13101"``).
        postal_code: 7-digit postal code(s) as strings (e.g. ``"980-6001"``).
        kind: Special postcode kind(s): ``"building_floor"``, ``"large_office"``,
            or ``"po_box"``.
        variables: Specific column names to return. ``None`` returns all columns.
        geometry: If ``True``, return a ``GeoDataFrame`` of representative ``Point``
            geometries (CRS: ``OGC:CRS84``). Defaults to ``False``.

    Returns:
        ``pandas.DataFrame`` when ``geometry=False``, or ``geopandas.GeoDataFrame``
        when ``geometry=True``.
    """
    if geometry:
        return _get_default_client().get_special_postcodes(
            prefecture=prefecture,
            municipality=municipality,
            postal_code=postal_code,
            kind=kind,
            variables=variables,
            geometry=True,
        )
    return _get_default_client().get_special_postcodes(
        prefecture=prefecture,
        municipality=municipality,
        postal_code=postal_code,
        kind=kind,
        variables=variables,
        geometry=False,
    )


@overload
def get_statistics(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    variables: Sequence[str] | None = None,
    geometry: Literal[False] = False,
) -> pd.DataFrame: ...


@overload
def get_statistics(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    variables: Sequence[str] | None = None,
    geometry: Literal[True],
) -> gpd.GeoDataFrame: ...


def get_statistics(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    variables: Sequence[str] | None = None,
    geometry: bool = False,
) -> pd.DataFrame | gpd.GeoDataFrame:
    """Return postal-area attributes/statistics, optionally with estimated polygons.

    Args:
        prefecture: 2-digit prefecture code(s) as strings (e.g. ``"23"``, ``["13", "23"]``).
            Integers are rejected to preserve leading zeros.
        municipality: 5-digit municipality code(s) as strings (e.g. ``"23105"``).
        postal_code: 7-digit postal code(s) as strings (e.g. ``"450-0002"``).
        variables: Specific column names to return. ``None`` returns all attribute columns.
        geometry: If ``True``, return a ``GeoDataFrame`` with estimated polygons
            (CRS: ``OGC:CRS84``). Defaults to ``False`` (geometry is not loaded).

    Returns:
        ``pandas.DataFrame`` when ``geometry=False``, or ``geopandas.GeoDataFrame``
        when ``geometry=True``. Each row is keyed by ``(municipality_code, postal_code)``.

    Notes:
        - Population/household figures are 2020 Census area-weighted estimates.
        - First online call downloads the nationwide Parquet (~273 MB) to local cache.

    Examples:
        >>> df = jpp.get_statistics(prefecture="23")
        >>> gdf = jpp.get_statistics(prefecture="23", geometry=True)
    """
    if geometry:
        return _get_default_client().get_statistics(
            prefecture=prefecture,
            municipality=municipality,
            postal_code=postal_code,
            variables=variables,
            geometry=True,
        )
    return _get_default_client().get_statistics(
        prefecture=prefecture,
        municipality=municipality,
        postal_code=postal_code,
        variables=variables,
        geometry=False,
    )


@overload
def get_population(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    geometry: Literal[False] = False,
) -> pd.DataFrame: ...


@overload
def get_population(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    geometry: Literal[True],
) -> gpd.GeoDataFrame: ...


def get_population(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    geometry: bool = False,
) -> pd.DataFrame | gpd.GeoDataFrame:
    """Return estimated population and density per postal area (2020 Census).

    Args:
        prefecture: 2-digit prefecture code(s) as strings (e.g. ``"23"``).
        municipality: 5-digit municipality code(s) as strings (e.g. ``"23105"``).
        postal_code: 7-digit postal code(s) as strings (e.g. ``"450-0002"``).
        geometry: If ``True``, return a ``GeoDataFrame`` with polygons (``OGC:CRS84``).
            Defaults to ``False`` (geometry column is not loaded).

    Returns:
        ``pandas.DataFrame`` or ``geopandas.GeoDataFrame`` with identifier, quality,
        ``population_est``, and ``population_density_km2`` columns.

    Notes:
        - ``population_est`` is an area-weighted estimate from the 2020 Census,
          not current population.
        - A postal code spanning multiple municipalities produces multiple rows.

    Examples:
        >>> df = jpp.get_population(prefecture="23")
        >>> gdf = jpp.get_population(prefecture="23", geometry=True)
    """
    if geometry:
        return _get_default_client().get_population(
            prefecture=prefecture,
            municipality=municipality,
            postal_code=postal_code,
            geometry=True,
        )
    return _get_default_client().get_population(
        prefecture=prefecture,
        municipality=municipality,
        postal_code=postal_code,
        geometry=False,
    )


@overload
def get_households(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    geometry: Literal[False] = False,
) -> pd.DataFrame: ...


@overload
def get_households(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    geometry: Literal[True],
) -> gpd.GeoDataFrame: ...


def get_households(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    geometry: bool = False,
) -> pd.DataFrame | gpd.GeoDataFrame:
    """Return estimated households and density per postal area (2020 Census).

    Args:
        prefecture: 2-digit prefecture code(s) as strings (e.g. ``"23"``).
        municipality: 5-digit municipality code(s) as strings (e.g. ``"23105"``).
        postal_code: 7-digit postal code(s) as strings (e.g. ``"450-0002"``).
        geometry: If ``True``, return a ``GeoDataFrame`` with polygons (``OGC:CRS84``).
            Defaults to ``False`` (geometry column is not loaded).

    Returns:
        ``pandas.DataFrame`` or ``geopandas.GeoDataFrame`` with identifier, quality,
        ``households_est``, and ``household_density_km2`` columns.

    Notes:
        - ``households_est`` is an area-weighted estimate from the 2020 Census.
        - A postal code spanning multiple municipalities produces multiple rows.

    Examples:
        >>> df = jpp.get_households(prefecture="23")
        >>> gdf = jpp.get_households(prefecture="23", geometry=True)
    """
    if geometry:
        return _get_default_client().get_households(
            prefecture=prefecture,
            municipality=municipality,
            postal_code=postal_code,
            geometry=True,
        )
    return _get_default_client().get_households(
        prefecture=prefecture,
        municipality=municipality,
        postal_code=postal_code,
        geometry=False,
    )


def get_geography(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    columns: Sequence[str] | None = None,
) -> gpd.GeoDataFrame:
    """Return estimated postal polygons as a GeoDataFrame (CRS: OGC:CRS84).

    Args:
        prefecture: 2-digit prefecture code(s) as strings (e.g. ``"23"``).
        municipality: 5-digit municipality code(s) as strings (e.g. ``"23105"``).
        postal_code: 7-digit postal code(s) as strings (e.g. ``"450-0002"``).
        columns: Optional columns to include (``geometry`` is auto-included).

    Returns:
        ``geopandas.GeoDataFrame`` with ``OGC:CRS84`` CRS.

    Examples:
        >>> gdf = jpp.get_geography(prefecture="23")
    """
    return _get_default_client().get_geography(
        prefecture=prefecture,
        municipality=municipality,
        postal_code=postal_code,
        columns=columns,
    )


def get_geojson(postal_code: str, municipality: str | None = None) -> dict[str, Any]:
    """Return GeoJSON FeatureCollection for a postal code without unioning.

    Args:
        postal_code: 7-digit postal code string (e.g. ``"450-0002"``).
        municipality: Optional 5-digit municipality code to narrow results.

    Returns:
        GeoJSON ``FeatureCollection`` dict. Multi-municipality postal codes
        preserve separate features rather than unioning them.
    """
    return _get_default_client().get_geojson(postal_code, municipality=municipality)


def locate(*, lat: float, lon: float, prefecture: str | None = None) -> LocationResult:
    """Find estimated postal polygons covering ``(lat, lon)`` in ``OGC:CRS84``.

    Args:
        lat: Latitude in decimal degrees (keyword-only, e.g. ``35.1709``).
        lon: Longitude in decimal degrees (keyword-only, e.g. ``136.8815``).
        prefecture: Optional 2-digit prefecture code to restrict the spatial index.

    Returns:
        ``LocationResult`` with ``status`` (``"found"``, ``"ambiguous"``, or
        ``"no_match"``) and matched ``LocationMatch`` records.

    Notes:
        - Uses estimated boundaries; does not guarantee official delivery postcodes.
        - Points on shared boundaries return ``status="ambiguous"`` with multiple matches.

    Examples:
        >>> res = jpp.locate(lat=35.1709, lon=136.8815)
    """
    return _get_default_client().locate(lat=lat, lon=lon, prefecture=prefecture)


def get_census_weights(
    *,
    prefecture: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal_code: str | Sequence[str] | None = None,
    include_unallocated: bool = True,
) -> pd.DataFrame:
    """Load the area-weighted apportionment table between Census small areas and postal codes.

    Args:
        prefecture: 2-digit prefecture code(s) as strings (e.g. ``"23"``).
        municipality: 5-digit municipality code(s) as strings (e.g. ``"23105"``).
        postal_code: 7-digit postal code(s) as strings (e.g. ``"450-0002"``).
        include_unallocated: If ``True`` (default), retain unallocated Census rows
            where ``postal_code`` is ``NULL`` so municipality totals remain consistent.
            Ignored when ``postal_code`` is explicitly specified.

    Returns:
        ``pandas.DataFrame`` with ``census_key``, ``postal_code``, and ``area_weight``
        columns for apportioning 2020 Census small-area statistics to postal codes.

    Examples:
        >>> weights = jpp.get_census_weights(prefecture="23")
    """
    return _get_default_client().get_census_weights(
        prefecture=prefecture,
        municipality=municipality,
        postal_code=postal_code,
        include_unallocated=include_unallocated,
    )


def get_metadata() -> DatasetInfo:
    """Return dataset version, provenance, license, and local cache status."""
    return _get_default_client().get_metadata()


def download(datasets: Sequence[str] | None = None) -> DownloadResult:
    """Pre-download dataset files (areas, status, crosswalk, special) into local cache."""
    return _get_default_client().download(datasets=datasets)


def cache_info() -> CacheInfo:
    """Return local cache directory path and per-version disk usage."""
    return _get_default_client().cache_info()


def clear_cache(*, version: str | None = None, all: bool = False) -> None:
    """Delete cached dataset files for a specific version or all versions."""
    _get_default_client().clear_cache(version=version, all=all)


__all__ = [
    "__version__",
    "Client",
    "PostalPolygonsError",
    "OfflineDataMissingError",
    "DatasetUnavailableError",
    "IntegrityError",
    "UnsupportedSchemaError",
    "PostalRecord",
    "SpecialPostcodeRecord",
    "PostalLookup",
    "LocationMatch",
    "LocationResult",
    "DatasetInfo",
    "DownloadResult",
    "CacheVersionInfo",
    "CacheInfo",
    "get_area",
    "get_special_postcodes",
    "get_statistics",
    "get_population",
    "get_households",
    "get_geography",
    "get_geojson",
    "locate",
    "get_census_weights",
    "get_metadata",
    "download",
    "cache_info",
    "clear_cache",
]
