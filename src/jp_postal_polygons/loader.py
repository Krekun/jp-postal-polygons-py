"""Parquet / GeoParquet / GeoJSON loaders with column projection and filter pushdown."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .errors import UnsupportedSchemaError

REQUIRED_AREAS_ATTR_COLS = ("postal_code", "pref_code", "municipality_code")
REQUIRED_CROSSWALK_COLS = ("postal_code", "census_key", "municipality_code")
REQUIRED_STATUS_COLS = ("municipality", "postcode", "status")
REQUIRED_SPECIAL_BASE_COLS = ("kind", "municipality_code", "pref_code")


def _build_pa_filter(
    *,
    pref_col: str | None = "pref_code",
    muni_col: str | None = "municipality_code",
    postal_col: str | None = "postal_code",
    pref: tuple[str, ...] | None = None,
    municipality: tuple[str, ...] | None = None,
    postal: tuple[str, ...] | None = None,
    include_unallocated: bool = True,
) -> pc.Expression | None:
    exprs: list[pc.Expression] = []
    if pref is not None and pref_col is not None:
        exprs.append(pc.field(pref_col).isin(list(pref)))
    if municipality is not None and muni_col is not None:
        exprs.append(pc.field(muni_col).isin(list(municipality)))
    if postal is not None and postal_col is not None:
        exprs.append(pc.field(postal_col).isin(list(postal)))
    elif not include_unallocated and postal_col is not None:
        exprs.append(pc.field(postal_col).is_valid())

    if not exprs:
        return None
    combined = exprs[0]
    for e in exprs[1:]:
        combined = combined & e
    return combined


def _validate_columns(
    schema_names: Sequence[str],
    columns: Sequence[str] | None,
    *,
    forbid: set[str] | None = None,
) -> list[str]:
    available = set(schema_names)
    if columns is None:
        return [c for c in schema_names if not (forbid and c in forbid)]
    out: list[str] = []
    seen: set[str] = set()
    for col in columns:
        if forbid and col in forbid:
            raise ValueError(f"Column {col!r} is not allowed in this API.")
        if col not in available:
            raise ValueError(f"Unknown column {col!r}.")
        if col not in seen:
            out.append(col)
            seen.add(col)
    return out


def _check_required_columns(
    schema_names: Sequence[str], required: Sequence[str], name: str
) -> None:
    missing = [c for c in required if c not in schema_names]
    if missing:
        raise UnsupportedSchemaError(f"{name} is missing required columns: {missing}")


def load_stats(
    areas_path: Path,
    *,
    pref: tuple[str, ...] | None = None,
    municipality: tuple[str, ...] | None = None,
    postal: tuple[str, ...] | None = None,
    columns: Sequence[str] | None = None,
) -> pd.DataFrame:
    """Load non-geometry attribute columns from japan_postal_areas.parquet."""
    pf = pq.ParquetFile(areas_path)
    schema_names = pf.schema_arrow.names
    _check_required_columns(schema_names, REQUIRED_AREAS_ATTR_COLS, "japan_postal_areas.parquet")
    out_cols = _validate_columns(schema_names, columns, forbid={"geometry"})

    pa_filter = _build_pa_filter(pref=pref, municipality=municipality, postal=postal)
    # PyArrow reads filter columns automatically even when not in `columns`.
    table = pq.read_table(areas_path, columns=out_cols, filters=pa_filter)
    return table.to_pandas()


def load_status(
    status_path: Path,
    *,
    postal: tuple[str, ...] | None = None,
    municipality: tuple[str, ...] | None = None,
) -> pd.DataFrame:
    """Load postal_status.parquet filtered by postcode and optional municipality."""
    pf = pq.ParquetFile(status_path)
    schema_names = pf.schema_arrow.names
    _check_required_columns(schema_names, REQUIRED_STATUS_COLS, "postal_status.parquet")
    pa_filter = _build_pa_filter(
        pref_col=None,
        muni_col="municipality",
        postal_col="postcode",
        municipality=municipality,
        postal=postal,
    )
    table = pq.read_table(status_path, filters=pa_filter)
    return table.to_pandas()


def load_areas(
    areas_path: Path,
    *,
    pref: tuple[str, ...] | None = None,
    municipality: tuple[str, ...] | None = None,
    postal: tuple[str, ...] | None = None,
    columns: Sequence[str] | None = None,
) -> gpd.GeoDataFrame:
    """Load GeoDataFrame from japan_postal_areas.parquet preserving geometry and CRS."""
    pf = pq.ParquetFile(areas_path)
    schema_names = pf.schema_arrow.names
    _check_required_columns(
        schema_names, (*REQUIRED_AREAS_ATTR_COLS, "geometry"), "japan_postal_areas.parquet"
    )

    read_cols: list[str] | None = None
    if columns is not None:
        validated = _validate_columns(schema_names, columns)
        if "geometry" not in validated:
            validated.append("geometry")
        read_cols = validated

    pa_filter = _build_pa_filter(pref=pref, municipality=municipality, postal=postal)
    gdf = gpd.read_parquet(areas_path, columns=read_cols, filters=pa_filter)
    if gdf.crs is None:
        gdf = gdf.set_crs("OGC:CRS84")
    return gdf


def load_crosswalk(
    crosswalk_path: Path,
    *,
    pref: tuple[str, ...] | None = None,
    municipality: tuple[str, ...] | None = None,
    postal: tuple[str, ...] | None = None,
    include_unallocated: bool = True,
) -> pd.DataFrame:
    """Load postal_census_crosswalk.parquet, retaining unallocated NULL rows by default."""
    pf = pq.ParquetFile(crosswalk_path)
    schema_names = pf.schema_arrow.names
    _check_required_columns(
        schema_names, REQUIRED_CROSSWALK_COLS, "postal_census_crosswalk.parquet"
    )

    effective_include_unallocated = include_unallocated and (postal is None)
    pa_filter = _build_pa_filter(
        pref_col=None,
        muni_col="municipality_code",
        postal_col="postal_code",
        municipality=municipality,
        postal=postal,
        include_unallocated=effective_include_unallocated,
    )
    table = pq.read_table(crosswalk_path, filters=pa_filter)
    df = table.to_pandas()
    if pref is not None:
        pref_set = set(pref)
        mask = df["municipality_code"].astype(str).str.slice(0, 2).isin(pref_set)
        df = df.loc[mask].reset_index(drop=True)
    return df


def load_special_postcodes(
    special_path: Path,
    *,
    pref: tuple[str, ...] | None = None,
    municipality: tuple[str, ...] | None = None,
    postal: tuple[str, ...] | None = None,
    parent_postal: tuple[str, ...] | None = None,
    kind: tuple[str, ...] | None = None,
    columns: Sequence[str] | None = None,
    geometry: bool = False,
) -> pd.DataFrame | gpd.GeoDataFrame:
    """Load special_postcodes.parquet with filter pushdown and column normalization.

    Internally supports both ``postcode``/``parent_postcode`` and unified
    ``postal_code``/``parent_postal_code`` schemas, always returning
    ``postal_code`` / ``parent_postal_code`` columns.
    """
    pf = pq.ParquetFile(special_path)
    schema_names = pf.schema_arrow.names
    raw_postal_col = "postal_code" if "postal_code" in schema_names else "postcode"
    raw_parent_col = (
        "parent_postal_code" if "parent_postal_code" in schema_names else "parent_postcode"
    )

    required: list[str] = [raw_postal_col, *REQUIRED_SPECIAL_BASE_COLS]
    if geometry:
        required.append("geometry")
    _check_required_columns(schema_names, required, "special_postcodes.parquet")

    alias_to_raw: dict[str, str] = {
        "postal_code": raw_postal_col,
        "postcode": raw_postal_col,
        "parent_postal_code": raw_parent_col,
        "parent_postcode": raw_parent_col,
    }
    mapped_cols: list[str] | None = None
    if columns is not None:
        mapped_cols = [alias_to_raw.get(col, col) for col in columns]

    exprs: list[pc.Expression] = []
    base_filter = _build_pa_filter(
        pref_col="pref_code",
        muni_col="municipality_code",
        postal_col=raw_postal_col,
        pref=pref,
        municipality=municipality,
        postal=postal,
    )
    if base_filter is not None:
        exprs.append(base_filter)
    if kind is not None:
        exprs.append(pc.field("kind").isin(list(kind)))
    if parent_postal is not None:
        if raw_parent_col not in schema_names:
            empty_cols = (
                [c for c in schema_names if c != "geometry"]
                if mapped_cols is None
                else _validate_columns(schema_names, mapped_cols, forbid={"geometry"})
            )
            rename_empty = {
                raw_postal_col: "postal_code",
                raw_parent_col: "parent_postal_code",
            }
            return pd.DataFrame(columns=[rename_empty.get(c, c) for c in empty_cols])
        exprs.append(pc.field(raw_parent_col).isin(list(parent_postal)))

    pa_filter: pc.Expression | None = None
    if exprs:
        pa_filter = exprs[0]
        for expr in exprs[1:]:
            pa_filter = pa_filter & expr

    rename_map: dict[str, str] = {}
    if raw_postal_col != "postal_code":
        rename_map[raw_postal_col] = "postal_code"
    if raw_parent_col != "parent_postal_code":
        rename_map[raw_parent_col] = "parent_postal_code"

    if geometry:
        read_cols: list[str] | None = None
        if mapped_cols is not None:
            validated = _validate_columns(schema_names, mapped_cols)
            if "geometry" not in validated:
                validated.append("geometry")
            read_cols = validated
        gdf = gpd.read_parquet(special_path, columns=read_cols, filters=pa_filter)
        if gdf.crs is None:
            gdf = gdf.set_crs("OGC:CRS84")
        if rename_map:
            gdf = gdf.rename(columns={k: v for k, v in rename_map.items() if k in gdf.columns})
        return gdf

    out_cols = _validate_columns(schema_names, mapped_cols, forbid={"geometry"})
    table = pq.read_table(special_path, columns=out_cols, filters=pa_filter)
    df = table.to_pandas()
    if rename_map:
        df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})
    return df


def areas_to_feature_collection(gdf: gpd.GeoDataFrame) -> dict[str, Any]:
    """Convert GeoDataFrame rows to a GeoJSON FeatureCollection without unioning."""
    if gdf.empty:
        return {"type": "FeatureCollection", "features": []}
    return json.loads(gdf.to_json())


def is_na_scalar(value: Any) -> bool:
    """Return True if scalar is None, NaN, or pandas/pyarrow NA."""
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def to_opt_float(value: Any) -> float | None:
    if is_na_scalar(value):
        return None
    return float(value)


def to_opt_int(value: Any) -> int | None:
    if is_na_scalar(value):
        return None
    return int(value)


def to_opt_str(value: Any) -> str | None:
    if is_na_scalar(value):
        return None
    return str(value)
