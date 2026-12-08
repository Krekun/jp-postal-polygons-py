"""Quickstart example for jp-postal-polygons."""

from __future__ import annotations

import jp_postal_polygons as jpp


def main() -> None:
    area = jpp.get_area("450-0002")
    print("Status:", area.status, "Population:", area.population_est)

    pop_df = jpp.get_population(prefecture="23")
    print("Aichi rows:", len(pop_df))

    gdf = jpp.get_geography(postal_code="450-0002")
    print("CRS:", gdf.crs, "Rows:", len(gdf))

    loc = jpp.locate(lat=35.1709, lon=136.8815)
    print("Locate:", loc.status, [m.postal_code for m in loc.matches])


if __name__ == "__main__":
    main()
