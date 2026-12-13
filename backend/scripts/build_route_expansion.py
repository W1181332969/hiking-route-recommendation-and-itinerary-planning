"""Expand a regional OSM manifest and write a compact, importable route pack."""

import argparse
import gzip
import json
from pathlib import Path

import osmium

from app.config import BACKEND_DIR
from app.importers.curated import load_curated
from app.importers.expanded_routes import expand
from app.importers.osm_alternatives import Selection


def write_pack(output: Path, routes, snapshot: str, *, share_tracks: bool = False) -> int:
    points = {}
    rows = []
    tracks = []
    references = {}
    for route in routes:
        row = route.model_dump(mode="json", exclude_defaults=True)
        for segment in row["segments"]:
            coords = [(point["latitude"], point["longitude"]) for point in segment["geometry"]]
            pairs = tuple(zip(segment["osm_node_ids"], coords, strict=True))
            if share_tracks:
                reference = references.get(pairs)
                if reference is None:
                    reference = references[pairs] = len(tracks)
                    tracks.append(pairs)
                segment["track_ref"] = reference
                segment.pop("geometry")
                segment.pop("osm_node_ids")
                continue
            # A historical track can place a node slightly differently from the latest snapshot.
            # Keep that segment's own geometry rather than altering previously sourced coordinates.
            if any(node in points and points[node] != point for node, point in pairs):
                continue
            points.update(pairs)
            segment.pop("geometry")
        rows.append(row)
    packed = {
        "osm_snapshot": snapshot,
        "points": [[node, lat, lon] for node, (lat, lon) in sorted(points.items())],
        "routes": rows,
    }
    if tracks:
        packed["tracks"] = tracks
    output.write_bytes(gzip.compress(json.dumps(packed, separators=(",", ":"),
                                                    ensure_ascii=False).encode(), mtime=0))
    return len(points)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("extract", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dem", type=Path, help="Copernicus DEM GeoTIFF covering the manifest bounds")
    parser.add_argument("--pack-size", type=int, help="Maximum routes per numbered output file")
    parser.add_argument("--fill-sparse", action="store_true",
                        help="Reuse existing packs and deepen the search for pairs with fewer than three routes")
    args = parser.parse_args()
    selection = Selection.model_validate_json(args.manifest.read_bytes())
    seeds = BACKEND_DIR / "data" / "seeds"
    paths = sorted(path for path in seeds.glob("*.json*") if (
        not path.name.startswith("expanded_") or
        args.fill_sparse and not path.name.startswith(("expanded_sparse_", "expanded_multiday_"))
    ))
    existing = [route for path in paths for route in load_curated(path)]
    additions = expand(args.extract, selection, existing, fill_sparse=args.fill_sparse)
    if args.dem:
        from app.importers.elevation import with_elevation

        additions = with_elevation(additions, args.dem, "https://registry.opendata.aws/copernicus-dem/")
    with osmium.io.Reader(str(args.extract)) as reader:
        snapshot = reader.header().get("osmosis_replication_timestamp")
    if args.pack_size is not None:
        if args.pack_size <= 0 or not args.output.name.endswith(".json.gz"):
            parser.error("--pack-size must be positive and the output name must end in .json.gz")
        for part, first in enumerate(range(0, len(additions), args.pack_size), 1):
            output = args.output.with_name(f"{args.output.name[:-8]}_{part:02}.json.gz")
            write_pack(output, additions[first:first + args.pack_size], snapshot)
    else:
        write_pack(args.output, additions, snapshot)
    print(f"{selection.region}: {len(additions)} new routes; {snapshot}")


if __name__ == "__main__":
    main()
