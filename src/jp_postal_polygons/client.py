"""Main Client class implementing all jp-postal-polygons APIs."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd

from .cache import CacheManager
from .errors import DatasetUnavailableError, OfflineDataMissingError
from .loader import (
    areas_to_feature_collection,
    load_areas,
    load_crosswalk,
    load_stats,
    load_status,
    to_opt_float,
    to_opt_str,
)
from .models import (
    CacheInfo,
    DatasetInfo,
    DownloadResult,
    LocationResult,
    PostalLookup,
    PostalRecord,
    PostalStatus,
    SourceMode,
)
from .normalize import (
    normalize_filter_values,
    normalize_municipality_code,
    normalize_postal_code,
    normalize_pref_code,
    validate_coordinates,
    validate_version_segment,
)
from .source import (
    DATASET_FILENAMES,
    SourceResolver,
    VersionCatalog,
    inspect_local_data_dir,
)
from .spatial import SpatialIndex

_DEFAULT_ATTRIBUTION = (
    "出典：jp-postal-polygons（Kuretan, CC BY 4.0, https://postal-data.kuretan-lab.com/）"
)


def _map_raw_status(raw: str, *, is_partial_area: bool) -> PostalStatus:
    if raw == "matched":
        return "partial" if is_partial_area else "found"
    if raw == "partial_banchi_split":
        return "partial"
    if raw in ("banchi_split_deferred", "homonym_touri_deferred", "unmatched"):
        return "deferred"
    if raw == "building_floor_excluded":
        return "excluded"
    return "unknown"


class Client:
    """Client for querying Japanese 7-digit postal polygons and statistics."""

    def __init__(
        self,
        *,
        version: str | None = None,
        offline: bool = False,
        cache_dir: str | Path | None = None,
        data_dir: str | Path | None = None,
        _resolver: SourceResolver | None = None,
    ) -> None:
        self._requested_version = validate_version_segment(version) if version is not None else None
        self._offline = bool(offline)
        self._data_dir = Path(data_dir) if data_dir is not None else None
        self._cache = CacheManager(
            Path(cache_dir) if cache_dir is not None else None,
            resolver=_resolver,
        )
        self._catalog: VersionCatalog | None = None
        self._spatial_indexes: dict[str | None, SpatialIndex] = {}

    @property
    def source_mode(self) -> SourceMode:
        if self._data_dir is not None:
            return "data_dir"
        if self._offline:
            return "offline"
        return "remote"

    def _ensure_catalog(self) -> VersionCatalog:
        if self._catalog is not None:
            return self._catalog
        if self._data_dir is not None:
            self._catalog = inspect_local_data_dir(
                self._data_dir,
                expected_version=self._requested_version,
            )
            return self._catalog
        self._catalog = self._cache.get_or_resolve_catalog(
            self._requested_version,
            offline=self._offline,
        )
        return self._catalog

    def _resolve_dataset_path(self, dataset_name: str) -> Path:
        catalog = self._ensure_catalog()
        if self._data_dir is not None:
            filename = DATASET_FILENAMES[dataset_name]
            fpath = self._data_dir / filename
            if not fpath.is_file():
                raise OfflineDataMissingError(
                    f"Required file {filename} not found in data_dir {self._data_dir}."
                )
            return fpath
        return self._cache.ensure_dataset_file(
            catalog,
            dataset_name,
            offline=self._offline,
        )

    def _try_resolve_optional_status_path(self) -> Path | None:
        catalog = self._ensure_catalog()
        if self._data_dir is not None:
            fpath = self._data_dir / DATASET_FILENAMES["status"]
            return fpath if fpath.is_file() else None
        if "status" not in catalog.files:
            return None
        try:
            return self._cache.ensure_dataset_file(
                catalog,
                "status",
                offline=self._offline,
            )
        except (OfflineDataMissingError, DatasetUnavailableError):
            raise

    def stats(
        self,
        *,
        pref: str | Sequence[str] | None = None,
        municipality: str | Sequence[str] | None = None,
        postal: str | Sequence[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> pd.DataFrame:
        """Return non-geometry attribute table as a pandas DataFrame."""
        pref_f = normalize_filter_values(pref, normalize_pref_code, "pref")
        muni_f = normalize_filter_values(municipality, normalize_municipality_code, "municipality")
        postal_f = normalize_filter_values(postal, normalize_postal_code, "postal")
        areas_path = self._resolve_dataset_path("areas")
        return load_stats(
            areas_path,
            pref=pref_f,
            municipality=muni_f,
            postal=postal_f,
            columns=columns,
        )

    def load(
        self,
        *,
        pref: str | Sequence[str] | None = None,
        municipality: str | Sequence[str] | None = None,
        postal: str | Sequence[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> gpd.GeoDataFrame:
        """Return estimated postal polygons as a GeoDataFrame."""
        pref_f = normalize_filter_values(pref, normalize_pref_code, "pref")
        muni_f = normalize_filter_values(municipality, normalize_municipality_code, "municipality")
        postal_f = normalize_filter_values(postal, normalize_postal_code, "postal")
        areas_path = self._resolve_dataset_path("areas")
        return load_areas(
            areas_path,
            pref=pref_f,
            municipality=muni_f,
            postal=postal_f,
            columns=columns,
        )

    def geometry(
        self,
        postal: str,
        municipality: str | None = None,
    ) -> dict[str, Any]:
        """Return GeoJSON FeatureCollection for the given postal code without unioning."""
        postal_norm = normalize_postal_code(postal)
        muni_f = (normalize_municipality_code(municipality),) if municipality is not None else None
        areas_path = self._resolve_dataset_path("areas")
        gdf = load_areas(areas_path, municipality=muni_f, postal=(postal_norm,))
        return areas_to_feature_collection(gdf)

    def locate(
        self,
        *,
        lat: float,
        lon: float,
        pref: str | None = None,
    ) -> LocationResult:
        """Find postal polygons covering (lat, lon) in OGC:CRS84."""
        lat_f, lon_f = validate_coordinates(lat=lat, lon=lon)
        pref_norm = normalize_pref_code(pref) if pref is not None else None
        catalog = self._ensure_catalog()

        index = self._spatial_indexes.get(pref_norm)
        if index is None:
            areas_path = self._resolve_dataset_path("areas")
            gdf = load_areas(
                areas_path,
                pref=(pref_norm,) if pref_norm is not None else None,
            )
            index = SpatialIndex(gdf)
            self._spatial_indexes[pref_norm] = index

        return index.query_point(
            lat=lat_f,
            lon=lon_f,
            dataset_version=catalog.dataset_version,
            search_scope=pref_norm,
        )

    def crosswalk(
        self,
        *,
        pref: str | Sequence[str] | None = None,
        municipality: str | Sequence[str] | None = None,
        postal: str | Sequence[str] | None = None,
        include_unallocated: bool = True,
    ) -> pd.DataFrame:
        """Load postal-to-census small-area crosswalk table."""
        pref_f = normalize_filter_values(pref, normalize_pref_code, "pref")
        muni_f = normalize_filter_values(municipality, normalize_municipality_code, "municipality")
        postal_f = normalize_filter_values(postal, normalize_postal_code, "postal")
        cw_path = self._resolve_dataset_path("crosswalk")
        return load_crosswalk(
            cw_path,
            pref=pref_f,
            municipality=muni_f,
            postal=postal_f,
            include_unallocated=include_unallocated,
        )

    def get(
        self,
        postal: str,
        municipality: str | None = None,
    ) -> PostalLookup:
        """Look up attributes and resolution status for a 7-digit postal code."""
        postal_norm = normalize_postal_code(postal)
        muni_norm = normalize_municipality_code(municipality) if municipality is not None else None
        catalog = self._ensure_catalog()

        areas_path = self._resolve_dataset_path("areas")
        attr_df = load_stats(
            areas_path,
            municipality=(muni_norm,) if muni_norm is not None else None,
            postal=(postal_norm,),
        )

        status_path = self._try_resolve_optional_status_path()
        status_df = (
            load_status(
                status_path,
                postal=(postal_norm,),
                municipality=(muni_norm,) if muni_norm is not None else None,
            )
            if status_path is not None
            else None
        )

        status_by_muni: dict[str, str] = {}
        if status_df is not None and not status_df.empty:
            for row in status_df.to_dict(orient="records"):
                m_code = str(row["municipality"])
                raw_st = str(row["status"])
                status_by_muni[m_code] = raw_st

        records: list[PostalRecord] = []
        flags_set: dict[str, None] = {}
        for row in attr_df.to_dict(orient="records"):
            m_code = str(row["municipality_code"])
            qf = to_opt_str(row.get("quality_flags"))
            if qf:
                for part in qf.split(","):
                    p = part.strip()
                    if p:
                        flags_set[p] = None
            raw_st = status_by_muni.get(m_code)
            records.append(
                PostalRecord(
                    postal_code=str(row["postal_code"]),
                    pref_code=str(row["pref_code"]),
                    municipality_code=m_code,
                    ward_name=to_opt_str(row.get("ward_name", "")) or "",
                    postal_town=to_opt_str(row.get("postal_town", "")) or "",
                    is_partial=bool(row.get("is_partial", False)),
                    population_est=to_opt_float(row.get("population_est")),
                    households_est=to_opt_float(row.get("households_est")),
                    area_m2=to_opt_float(row.get("area_m2")),
                    centroid_lon=to_opt_float(row.get("centroid_lon")),
                    centroid_lat=to_opt_float(row.get("centroid_lat")),
                    repr_lon=to_opt_float(row.get("repr_lon")),
                    repr_lat=to_opt_float(row.get("repr_lat")),
                    confidence_level=to_opt_str(row.get("confidence_level")),
                    quality_flags=qf,
                    status=raw_st,
                )
            )

        records.sort(key=lambda r: (r.municipality_code, r.postal_code))
        warnings: list[str] = []

        if not records:
            if status_df is None:
                overall_status: PostalStatus = "unknown"
                warnings.append(
                    "postal_status.parquet is unavailable; "
                    "cannot distinguish not_found from deferred/excluded."
                )
            elif status_df.empty:
                overall_status = "not_found"
            else:
                mapped = {
                    _map_raw_status(str(s), is_partial_area=False)
                    for s in status_df["status"].tolist()
                }
                if "excluded" in mapped and len(mapped) == 1:
                    overall_status = "excluded"
                elif "deferred" in mapped:
                    overall_status = "deferred"
                else:
                    overall_status = "unknown"

            return PostalLookup(
                postal_code=postal_norm,
                status=overall_status,
                records=(),
                population_est=None,
                households_est=None,
                is_partial=False,
                dataset_version=catalog.dataset_version,
                quality_flags=(),
                population_complete=False,
                households_complete=False,
                search_scope=muni_norm,
                warnings=tuple(warnings),
            )

        any_partial = any(r.is_partial for r in records)
        pop_values = [r.population_est for r in records]
        hh_values = [r.households_est for r in records]
        pop_complete = all(v is not None for v in pop_values)
        hh_complete = all(v is not None for v in hh_values)

        pop_total: float | None = (
            sum(v for v in pop_values if v is not None) if pop_complete else None
        )
        hh_total: float | None = sum(v for v in hh_values if v is not None) if hh_complete else None
        if not pop_complete:
            warnings.append("population_est is missing in one or more records; total is None.")
        if not hh_complete:
            warnings.append("households_est is missing in one or more records; total is None.")

        if any_partial or any(r.status == "partial_banchi_split" for r in records):
            overall_status = "partial"
        else:
            overall_status = "found"

        return PostalLookup(
            postal_code=postal_norm,
            status=overall_status,
            records=tuple(records),
            population_est=pop_total,
            households_est=hh_total,
            is_partial=any_partial,
            dataset_version=catalog.dataset_version,
            quality_flags=tuple(flags_set.keys()),
            population_complete=pop_complete,
            households_complete=hh_complete,
            search_scope=muni_norm,
            warnings=tuple(warnings),
        )

    def info(self) -> DatasetInfo:
        """Return dataset version, provenance, license, and cache status."""
        catalog = self._ensure_catalog()
        meta = catalog.metadata
        sources = meta.get("sources", {}) if isinstance(meta.get("sources"), dict) else {}
        lic = meta.get("license", {}) if isinstance(meta.get("license"), dict) else {}

        if self._data_dir is not None:
            cached = tuple(sorted(catalog.files.keys()))
        else:
            cached = self._cache.cached_datasets_for_version(catalog.dataset_version)

        return DatasetInfo(
            dataset_version=catalog.dataset_version,
            schema_version=catalog.schema_version,
            census_year=sources.get("estat_year"),
            boundary_year=sources.get("estat_year"),
            postal_version=sources.get("postal_version"),
            crs="OGC:CRS84",
            license=str(lic.get("name", "CC BY 4.0")),
            attribution=str(lic.get("attribution", _DEFAULT_ATTRIBUTION)),
            available_datasets=tuple(sorted(catalog.files.keys())),
            cached_datasets=cached,
            source_mode=self.source_mode,
        )

    def download(
        self,
        datasets: Sequence[str] | None = None,
    ) -> DownloadResult:
        """Pre-download dataset files into the local cache."""
        if self._data_dir is not None:
            catalog = self._ensure_catalog()
            return DownloadResult(
                dataset_version=catalog.dataset_version,
                downloaded=(),
                already_cached=tuple(sorted(catalog.files.keys())),
                unavailable=(),
                total_bytes=sum(f.size or 0 for f in catalog.files.values()),
                notes=("data_dir mode is local-only; no files were downloaded.",),
            )
        catalog = self._ensure_catalog()
        target = tuple(datasets) if datasets is not None else ("areas", "status", "crosswalk")
        return self._cache.download_datasets(catalog, target, offline=self._offline)

    def cache_info(self) -> CacheInfo:
        """Return local cache directory and per-version disk usage."""
        return self._cache.cache_info()

    def clear_cache(
        self,
        *,
        version: str | None = None,
        all: bool = False,
    ) -> None:
        """Delete cached files for a specific version or all versions."""
        self._cache.clear_cache(version=version, all=all, data_dir=self._data_dir)
