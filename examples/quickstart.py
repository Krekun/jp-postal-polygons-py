"""Quickstart example for jp-postal-polygons."""

from __future__ import annotations

import jp_postal_polygons as jpp


def main() -> None:
    area = jpp.get("450-0002")
    print("Status:", area.status, "Population:", area.population_est)

    gdf = jpp.load(postal="450-0002")
    print("CRS:", gdf.crs, "Rows:", len(gdf))

    loc = jpp.locate(lat=35.1709, lon=136.8815)
    print("Locate:", loc.status, [m.postal_code for m in loc.matches])


if __name__ == "__main__":
    main()
