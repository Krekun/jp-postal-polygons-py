"""jp-postal-polygons: Lightweight Python client for Japanese postal polygons."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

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
)

_default_client: Client | None = None


def _get_default_client() -> Client:
    global _default_client
    if _default_client is None:
        _default_client = Client()
    return _default_client


def get(postal: str, municipality: str | None = None) -> PostalLookup:
    return _get_default_client().get(postal, municipality=municipality)


def stats(
    *,
    pref: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal: str | Sequence[str] | None = None,
    columns: Sequence[str] | None = None,
) -> pd.DataFrame:
    return _get_default_client().stats(
        pref=pref, municipality=municipality, postal=postal, columns=columns
    )


def load(
    *,
    pref: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal: str | Sequence[str] | None = None,
    columns: Sequence[str] | None = None,
) -> gpd.GeoDataFrame:
    return _get_default_client().load(
        pref=pref, municipality=municipality, postal=postal, columns=columns
    )


def geometry(postal: str, municipality: str | None = None) -> dict[str, Any]:
    return _get_default_client().geometry(postal, municipality=municipality)


def locate(*, lat: float, lon: float, pref: str | None = None) -> LocationResult:
    return _get_default_client().locate(lat=lat, lon=lon, pref=pref)


def crosswalk(
    *,
    pref: str | Sequence[str] | None = None,
    municipality: str | Sequence[str] | None = None,
    postal: str | Sequence[str] | None = None,
    include_unallocated: bool = True,
) -> pd.DataFrame:
    return _get_default_client().crosswalk(
        pref=pref,
        municipality=municipality,
        postal=postal,
        include_unallocated=include_unallocated,
    )


def info() -> DatasetInfo:
    return _get_default_client().info()


def download(datasets: Sequence[str] | None = None) -> DownloadResult:
    return _get_default_client().download(datasets=datasets)


def cache_info() -> CacheInfo:
    return _get_default_client().cache_info()


def clear_cache(*, version: str | None = None, all: bool = False) -> None:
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
    "PostalLookup",
    "LocationMatch",
    "LocationResult",
    "DatasetInfo",
    "DownloadResult",
    "CacheVersionInfo",
    "CacheInfo",
    "get",
    "stats",
    "load",
    "geometry",
    "locate",
    "crosswalk",
    "info",
    "download",
    "cache_info",
    "clear_cache",
]
