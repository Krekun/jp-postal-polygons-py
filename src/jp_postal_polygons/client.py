"""Main Client class implementing all jp-postal-polygons APIs."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, overload

import geopandas as gpd
import pandas as pd

from .cache import CacheManager
from .errors import DatasetUnavailableError, OfflineDataMissingError
from .loader import (
    areas_to_feature_collection,
    load_areas,
    load_crosswalk,
    load_special_postcodes,
    load_stats,
    load_status,
    to_opt_float,
    to_opt_int,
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
    SpecialPostcodeKind,
    SpecialPostcodeRecord,
)
from .normalize import (
    normalize_filter_values,
    normalize_municipality_code,
    normalize_postal_code,
    normalize_pref_code,
    normalize_special_kind,
    validate_coordinates,
    validate_version_segment,
)
from .source import (
    CATALOG_FORMAT_VERSION,
    DATASET_FILENAMES,
    SourceResolver,
    VersionCatalog,
    inspect_local_data_dir,
)
from .spatial import SpatialIndex

_DEFAULT_ATTRIBUTION = (
    "出典：jp-postal-polygons（Kuretan, CC BY 4.0, https://postal-data.kuretan-lab.com/）"
)
_ID_QUALITY_COLS = (
    "postal_code",
    "pref_code",
    "municipality_code",
    "ward_name",
    "postal_town",
    "is_partial",
    "confidence_level",
)
_POPULATION_COLS = (*_ID_QUALITY_COLS, "population_est", "population_density_km2")
_HOUSEHOLDS_COLS = (*_ID_QUALITY_COLS, "households_est", "household_density_km2")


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
            spec = catalog.files.get(dataset_name)
            if spec is not None and spec.local_path is not None:
                fpath = Path(spec.local_path)
                if fpath.is_file():
                    return fpath
            filename = DATASET_FILENAMES[dataset_name]
            raise OfflineDataMissingError(
                f"Required file {filename} not found in data_dir {self._data_dir}."
            )
        if (
            dataset_name == "special"
            and catalog.catalog_format_version < CATALOG_FORMAT_VERSION
            and not self._offline
        ):
            catalog = self._cache.refresh_catalog_if_stale(catalog, offline=False)
            self._catalog = catalog
        return self._cache.ensure_dataset_file(
            catalog,
            dataset_name,
            offline=self._offline,
        )

    def _try_resolve_optional_status_path(self) -> Path | None:
        catalog = self._ensure_catalog()
        if self._data_dir is not None:
            spec = catalog.files.get("status")
            if spec is not None and spec.local_path is not None:
                fpath = Path(spec.local_path)
                return fpath if fpath.is_file() else None
            return None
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

    def _try_resolve_optional_special_path(self) -> tuple[Path | None, str | None]:
        catalog = self._ensure_catalog()
        if self._data_dir is not None:
            spec = catalog.files.get("special")
            if spec is not None and spec.local_path is not None:
                fpath = Path(spec.local_path)
                if fpath.is_file():
                    return fpath, None
            return (
                None,
                "special_postcodes.parquet is unavailable in data_dir; "
                "returning primary area result only.",
            )
        if catalog.catalog_format_version < CATALOG_FORMAT_VERSION and not self._offline:
            try:
                catalog = self._cache.refresh_catalog_if_stale(catalog, offline=False)
                self._catalog = catalog
            except DatasetUnavailableError as exc:
                return (
                    None,
                    f"Failed to refresh cached catalog for special postcodes ({exc}); "
                    "returning primary area result only.",
                )
        if "special" not in catalog.files:
            return (
                None,
                f"special_postcodes.parquet is unavailable in dataset version "
                f"{catalog.dataset_version}; returning primary area result only.",
            )
        return (
            self._cache.ensure_dataset_file(
                catalog,
                "special",
                offline=self._offline,
            ),
            None,
        )

    @overload
    def get_statistics(
        self,
        *,
        prefecture: str | Sequence[str] | None = None,
        municipality: str | Sequence[str] | None = None,
        postal_code: str | Sequence[str] | None = None,
        variables: Sequence[str] | None = None,
        geometry: Literal[False] = False,
    ) -> pd.DataFrame: ...

    @overload
    def get_statistics(
        self,
        *,
        prefecture: str | Sequence[str] | None = None,
        municipality: str | Sequence[str] | None = None,
        postal_code: str | Sequence[str] | None = None,
        variables: Sequence[str] | None = None,
        geometry: Literal[True],
    ) -> gpd.GeoDataFrame: ...

    def get_statistics(
        self,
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
            postal_code: 7-digit postal code(s) as strings; hyphens and full-width digits
                are accepted (e.g. ``"450-0002"``, ``"4500002"``).
            variables: Specific column names to return. ``None`` returns all attribute columns.
            geometry: If ``True``, return a ``GeoDataFrame`` with estimated polygons
                (CRS: ``OGC:CRS84``). Defaults to ``False`` (attributes only; geometry
                column is not loaded into memory).

        Returns:
            ``pandas.DataFrame`` when ``geometry=False``, or ``geopandas.GeoDataFrame``
            when ``geometry=True``. Each row is keyed by ``(municipality_code, postal_code)``.

        Notes:
            - Population/household figures are 2020 Census area-weighted estimates.
            - First online call downloads the nationwide Parquet (~273 MB) to local cache.

        Examples:
            >>> df = client.get_statistics(prefecture="23")
            >>> gdf = client.get_statistics(prefecture="23", geometry=True)
        """
        pref_f = normalize_filter_values(prefecture, normalize_pref_code, "prefecture")
        muni_f = normalize_filter_values(municipality, normalize_municipality_code, "municipality")
        postal_f = normalize_filter_values(postal_code, normalize_postal_code, "postal_code")
        areas_path = self._resolve_dataset_path("areas")
        if geometry:
            return load_areas(
                areas_path,
                pref=pref_f,
                municipality=muni_f,
                postal=postal_f,
                columns=variables,
            )
        return load_stats(
            areas_path,
            pref=pref_f,
            municipality=muni_f,
            postal=postal_f,
            columns=variables,
        )

    @overload
    def get_population(
        self,
        *,
        prefecture: str | Sequence[str] | None = None,
        municipality: str | Sequence[str] | None = None,
        postal_code: str | Sequence[str] | None = None,
        geometry: Literal[False] = False,
    ) -> pd.DataFrame: ...

    @overload
    def get_population(
        self,
        *,
        prefecture: str | Sequence[str] | None = None,
        municipality: str | Sequence[str] | None = None,
        postal_code: str | Sequence[str] | None = None,
        geometry: Literal[True],
    ) -> gpd.GeoDataFrame: ...

    def get_population(
        self,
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
            >>> df = client.get_population(prefecture="23")
            >>> gdf = client.get_population(prefecture="23", geometry=True)
        """
        if geometry:
            return self.get_statistics(
                prefecture=prefecture,
                municipality=municipality,
                postal_code=postal_code,
                variables=_POPULATION_COLS,
                geometry=True,
            )
        return self.get_statistics(
            prefecture=prefecture,
            municipality=municipality,
            postal_code=postal_code,
            variables=_POPULATION_COLS,
            geometry=False,
        )

    @overload
    def get_households(
        self,
        *,
        prefecture: str | Sequence[str] | None = None,
        municipality: str | Sequence[str] | None = None,
        postal_code: str | Sequence[str] | None = None,
        geometry: Literal[False] = False,
    ) -> pd.DataFrame: ...

    @overload
    def get_households(
        self,
        *,
        prefecture: str | Sequence[str] | None = None,
        municipality: str | Sequence[str] | None = None,
        postal_code: str | Sequence[str] | None = None,
        geometry: Literal[True],
    ) -> gpd.GeoDataFrame: ...

    def get_households(
        self,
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
            >>> df = client.get_households(prefecture="23")
            >>> gdf = client.get_households(prefecture="23", geometry=True)
        """
        if geometry:
            return self.get_statistics(
                prefecture=prefecture,
                municipality=municipality,
                postal_code=postal_code,
                variables=_HOUSEHOLDS_COLS,
                geometry=True,
            )
        return self.get_statistics(
            prefecture=prefecture,
            municipality=municipality,
            postal_code=postal_code,
            variables=_HOUSEHOLDS_COLS,
            geometry=False,
        )

    def get_geography(
        self,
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
            >>> gdf = client.get_geography(prefecture="23")
        """
        pref_f = normalize_filter_values(prefecture, normalize_pref_code, "prefecture")
        muni_f = normalize_filter_values(municipality, normalize_municipality_code, "municipality")
        postal_f = normalize_filter_values(postal_code, normalize_postal_code, "postal_code")
        areas_path = self._resolve_dataset_path("areas")
        return load_areas(
            areas_path,
            pref=pref_f,
            municipality=muni_f,
            postal=postal_f,
            columns=columns,
        )

    def get_geojson(
        self,
        postal_code: str,
        municipality: str | None = None,
    ) -> dict[str, Any]:
        """Return GeoJSON FeatureCollection for a postal code without unioning.

        Args:
            postal_code: 7-digit postal code string (e.g. ``"450-0002"``).
            municipality: Optional 5-digit municipality code to narrow results.

        Returns:
            GeoJSON ``FeatureCollection`` dict. Multi-municipality postal codes
            preserve separate features rather than unioning them.
        """
        postal_norm = normalize_postal_code(postal_code)
        muni_f = (normalize_municipality_code(municipality),) if municipality is not None else None
        areas_path = self._resolve_dataset_path("areas")
        gdf = load_areas(areas_path, municipality=muni_f, postal=(postal_norm,))
        return areas_to_feature_collection(gdf)

    def locate(
        self,
        *,
        lat: float,
        lon: float,
        prefecture: str | None = None,
    ) -> LocationResult:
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
        """
        lat_f, lon_f = validate_coordinates(lat=lat, lon=lon)
        pref_norm = normalize_pref_code(prefecture) if prefecture is not None else None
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

    def get_census_weights(
        self,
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
        """
        pref_f = normalize_filter_values(prefecture, normalize_pref_code, "prefecture")
        muni_f = normalize_filter_values(municipality, normalize_municipality_code, "municipality")
        postal_f = normalize_filter_values(postal_code, normalize_postal_code, "postal_code")
        cw_path = self._resolve_dataset_path("crosswalk")
        return load_crosswalk(
            cw_path,
            pref=pref_f,
            municipality=muni_f,
            postal=postal_f,
            include_unallocated=include_unallocated,
        )

    @overload
    def get_special_postcodes(
        self,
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
        self,
        *,
        prefecture: str | Sequence[str] | None = None,
        municipality: str | Sequence[str] | None = None,
        postal_code: str | Sequence[str] | None = None,
        kind: SpecialPostcodeKind | Sequence[SpecialPostcodeKind] | None = None,
        variables: Sequence[str] | None = None,
        geometry: Literal[True],
    ) -> gpd.GeoDataFrame: ...

    def get_special_postcodes(
        self,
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
                geometries (CRS: ``OGC:CRS84``). Defaults to ``False`` (geometry column
                is not loaded into memory).

        Returns:
            ``pandas.DataFrame`` when ``geometry=False``, or ``geopandas.GeoDataFrame``
            when ``geometry=True``.

        Notes:
            - Available in dataset version ``v2026.12.3`` and later.
            - Does not contain population, household, or area columns.
            - Point coordinates are representative geocoded locations (block, town,
              parent postal area, or municipality level), not surveyed coordinates.
        """
        pref_f = normalize_filter_values(prefecture, normalize_pref_code, "prefecture")
        muni_f = normalize_filter_values(municipality, normalize_municipality_code, "municipality")
        postal_f = normalize_filter_values(postal_code, normalize_postal_code, "postal_code")
        kind_f = normalize_filter_values(kind, normalize_special_kind, "kind")
        special_path = self._resolve_dataset_path("special")
        return load_special_postcodes(
            special_path,
            pref=pref_f,
            municipality=muni_f,
            postal=postal_f,
            kind=kind_f,
            columns=variables,
            geometry=geometry,
        )

    def get_area(
        self,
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
            - If any record lacks an estimate, the top-level total is ``None`` with
              ``population_complete=False`` / ``households_complete=False``.
        """
        postal_norm = normalize_postal_code(postal_code)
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
        warnings_list: list[str] = []

        special_records: list[SpecialPostcodeRecord] = []
        if include_special:
            special_path, sp_warning = self._try_resolve_optional_special_path()
            if sp_warning is not None:
                warnings_list.append(sp_warning)
            elif special_path is not None:
                sp_df = load_special_postcodes(
                    special_path,
                    postal=(postal_norm,),
                    municipality=(muni_norm,) if muni_norm is not None else None,
                    geometry=False,
                )
                for row in sp_df.to_dict(orient="records"):
                    special_records.append(
                        SpecialPostcodeRecord(
                            postal_code=str(row["postal_code"]),
                            kind=str(row["kind"]),
                            pref_code=str(row["pref_code"]),
                            municipality_code=str(row["municipality_code"]),
                            pref_raw=to_opt_str(row.get("pref_raw", "")) or "",
                            city_raw=to_opt_str(row.get("city_raw", "")) or "",
                            town_raw=to_opt_str(row.get("town_raw", "")) or "",
                            address_detail_raw=to_opt_str(row.get("address_detail_raw")),
                            office_name_raw=to_opt_str(row.get("office_name_raw")),
                            office_kana_raw=to_opt_str(row.get("office_kana_raw")),
                            is_pobox=bool(row.get("is_pobox", False)),
                            building_id=to_opt_str(row.get("building_id")),
                            building_name=to_opt_str(row.get("building_name")),
                            floor_label=to_opt_str(row.get("floor_label")),
                            floor_number=to_opt_int(row.get("floor_number")),
                            parent_postal_code=to_opt_str(row.get("parent_postal_code")),
                            location_precision=to_opt_str(row.get("location_precision", "")) or "",
                            geocode_method=to_opt_str(row.get("geocode_method", "")) or "",
                            geocode_reason=to_opt_str(row.get("geocode_reason", "")) or "",
                        )
                    )
                special_records.sort(
                    key=lambda r: (
                        r.kind,
                        r.municipality_code,
                        r.building_id or "",
                        r.floor_number if r.floor_number is not None else -1,
                        r.office_name_raw or "",
                        r.town_raw,
                        r.address_detail_raw or "",
                    )
                )
                if records:
                    child_df = load_special_postcodes(
                        special_path,
                        parent_postal=(postal_norm,),
                        municipality=(muni_norm,) if muni_norm is not None else None,
                        columns=("postal_code",),
                        geometry=False,
                    )
                    if len(child_df) > 0:
                        warnings_list.append(
                            f"This postal area contains {len(child_df)} building-floor special "
                            "postcode(s); call get_special_postcodes() to inspect them."
                        )

        if not records:
            if status_df is None:
                warnings_list.append(
                    "postal_status.parquet is unavailable; "
                    "cannot distinguish not_found from deferred/excluded."
                )

            if special_records:
                overall_status: PostalStatus = "special"
            elif status_df is None:
                overall_status = "unknown"
            elif status_df.empty:
                overall_status = "not_found"
            else:
                mapped = {
                    _map_raw_status(str(s), is_partial_area=False)
                    for s in status_df["status"].tolist()
                }
                if "excluded" in mapped and len(mapped) == 1:
                    overall_status = "excluded"
                    if not include_special:
                        warnings_list.append(
                            "This postal code is a building-floor special postcode; "
                            "pass include_special=True or call get_special_postcodes() "
                            "to retrieve it."
                        )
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
                warnings=tuple(warnings_list),
                special_records=tuple(special_records),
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
            warnings_list.append("population_est is missing in one or more records; total is None.")
        if not hh_complete:
            warnings_list.append("households_est is missing in one or more records; total is None.")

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
            warnings=tuple(warnings_list),
            special_records=tuple(special_records),
        )

    def get_metadata(self) -> DatasetInfo:
        """Return dataset version, provenance, license, and local cache status."""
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
        target = (
            tuple(datasets) if datasets is not None else ("areas", "status", "crosswalk", "special")
        )
        if (
            "special" in target
            and catalog.catalog_format_version < CATALOG_FORMAT_VERSION
            and not self._offline
        ):
            catalog = self._cache.refresh_catalog_if_stale(catalog, offline=False)
            self._catalog = catalog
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
