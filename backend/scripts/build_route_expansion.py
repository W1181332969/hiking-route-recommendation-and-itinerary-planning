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


def write_pack(output: Path, routes, snapshot: str) -> int:
    points = {}
    rows = []
    for route in routes:
        row = route.model_dump(mode="json", exclude_defaults=True)
        for segment in row["segments"]:
            for node, point in zip(segment["osm_node_ids"], segment.pop("geometry"), strict=True):
                coords = (point["latitude"], point["longitude"])
                if node in points and points[node] != coords:
                    raise ValueError(f"OSM 节点 {node} 的坐标在同一批次中不一致。")
                points[node] = coords
        rows.append(row)
    packed = {
        "osm_snapshot": snapshot,
        "points": [[node, lat, lon] for node, (lat, lon) in sorted(points.items())],
        "routes": rows,
    }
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
    args = parser.parse_args()
    selection = Selection.model_validate_json(args.manifest.read_bytes())
    seeds = BACKEND_DIR / "data" / "seeds"
    paths = sorted(path for path in seeds.glob("*.json*") if not path.name.startswith("expanded_"))
    existing = [route for path in paths for route in load_curated(path)]
    additions = expand(args.extract, selection, existing)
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
