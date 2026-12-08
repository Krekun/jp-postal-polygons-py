"""Spatial indexing and point-in-polygon search using Shapely 2 STRtree."""

from __future__ import annotations

from typing import Any

import geopandas as gpd
from shapely import Point, STRtree

from .loader import to_opt_float, to_opt_str
from .models import LocationMatch, LocationResult


class SpatialIndex:
    """Cached STRtree index aligned with a tuple of LocationMatch records."""

    def __init__(self, gdf: gpd.GeoDataFrame) -> None:
        geoms = list(gdf.geometry.array)
        records: list[LocationMatch] = []
        for row in gdf.drop(columns=["geometry"]).to_dict(orient="records"):
            records.append(
                LocationMatch(
                    postal_code=str(row["postal_code"]),
                    pref_code=str(row["pref_code"]),
                    municipality_code=str(row["municipality_code"]),
                    ward_name=to_opt_str(row.get("ward_name", "")) or "",
                    postal_town=to_opt_str(row.get("postal_town", "")) or "",
                    is_partial=bool(row.get("is_partial", False)),
                    population_est=to_opt_float(row.get("population_est")),
                    households_est=to_opt_float(row.get("households_est")),
                    confidence_level=to_opt_str(row.get("confidence_level")),
                    quality_flags=to_opt_str(row.get("quality_flags")),
                )
            )
        self._records: tuple[LocationMatch, ...] = tuple(records)
        self._tree: STRtree | None = STRtree(geoms) if geoms else None

    def query_point(
        self,
        *,
        lat: float,
        lon: float,
        dataset_version: str,
        search_scope: str | None,
    ) -> LocationResult:
        """Query polygons covering Point(lon, lat) in OGC:CRS84."""
        if self._tree is None:
            return LocationResult(
                status="no_match",
                matches=(),
                dataset_version=dataset_version,
                search_scope=search_scope,
                warnings=(
                    "No polygons matched; unallocated or deferred areas are not included "
                    "in the primary polygon layer.",
                ),
            )

        point = Point(lon, lat)
        # STRtree.query(point, predicate="covered_by") evaluates point.covered_by(geom),
        # i.e. geom covers point (including boundary).
        indices: Any = self._tree.query(point, predicate="covered_by")
        matched = [self._records[int(idx)] for idx in indices]
        matched.sort(key=lambda m: (m.municipality_code, m.postal_code))

        if not matched:
            return LocationResult(
                status="no_match",
                matches=(),
                dataset_version=dataset_version,
                search_scope=search_scope,
                warnings=(
                    "Point is outside primary postal polygons; this does not guarantee "
                    "no postal code exists (deferred or excluded areas may apply).",
                ),
            )

        status = "found" if len(matched) == 1 else "ambiguous"
        return LocationResult(
            status=status,
            matches=tuple(matched),
            dataset_version=dataset_version,
            search_scope=search_scope,
            warnings=(),
        )
