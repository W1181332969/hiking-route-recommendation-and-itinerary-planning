"""Generate the built-in elevation supplement from the original tracks and a local DEM."""

import argparse
import json
from pathlib import Path

from app.config import BACKEND_DIR
from app.importers.curated import load_curated
from app.importers.elevation import with_elevation
from app.services.elevation_catalog import geometry_digest

SOURCE = "https://registry.opendata.aws/copernicus-dem/"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dem", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    seeds = BACKEND_DIR / "data" / "seeds"
    names = ("east_lake_osm_catalog.json", "east_lake_endpoint_routes.json.gz")
    routes = [route for name in names for route in load_curated(seeds / name)]
    elevations = {}
    for original, enriched in zip(routes, with_elevation(routes, args.dem, SOURCE), strict=True):
        for index, (segment, calculated) in enumerate(zip(original.segments, enriched.segments, strict=True)):
            if segment.ascent_meters is None and calculated.ascent_meters is not None:
                elevations.setdefault(original.id, {})[str(index)] = {
                    "geometry_sha256": geometry_digest([point.model_dump() for point in segment.geometry]),
                    "ascent_meters": calculated.ascent_meters,
                }
    args.output.write_text(
        json.dumps({"source": SOURCE, "routes": elevations}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
