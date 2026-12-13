"""Recover source OSM node IDs for unchanged, already published walking tracks."""

import argparse
from collections import defaultdict
from itertools import pairwise
import gzip
import json
from pathlib import Path
import re

import osmium

from app.domain.route import Point, Route
from app.importers.curated import load_curated
from app.services.elevation_catalog import geometry_digest


def coordinate(point: Point) -> tuple[int, int]:
    return round(point.latitude * 10_000_000), round(point.longitude * 10_000_000)


def node_chain(options: list[set[tuple[int, int]]]) -> list[int] | None:
    # Keep at most two chains for each last node so ambiguity remains visible.
    paths: dict[int, list[list[int]]] = defaultdict(list)
    for first, last in sorted(options[0]):
        paths[last].append([first, last])
    for edges in options[1:]:
        continuations: dict[int, list[list[int]]] = defaultdict(list)
        for first, last in sorted(edges):
            continuations[last].extend([*path, last] for path in paths.get(first, []))
            del continuations[last][2:]
        paths = continuations
    matches = [path for ending in paths.values() for path in ending]
    return matches[0] if len(matches) == 1 else None


def build_catalog(extract: Path, routes: list[Route]) -> dict:
    route_ways = {
        route.id: {
            int(match[1])
            for url in [route.source_url, *route.source_references]
            if (match := re.fullmatch(r"https://www\.openstreetmap\.org/way/(\d+)", str(url)))
        }
        for route in routes
    }
    way_ids = set().union(*route_ways.values())
    edges = defaultdict(list)

    class SourceWays(osmium.SimpleHandler):
        def way(self, way):
            if way.id not in way_ids:
                return
            for first, last in pairwise(way.nodes):
                if not first.location.valid() or not last.location.valid() or first.ref == last.ref:
                    continue
                a = first.location.y, first.location.x
                b = last.location.y, last.location.x
                edges[a, b].append((way.id, first.ref, last.ref))
                edges[b, a].append((way.id, last.ref, first.ref))

    SourceWays().apply_file(str(extract), locations=True)
    catalog = {}
    for route in routes:
        for index, segment in enumerate(route.segments):
            if len(segment.geometry) < 2:
                continue
            track = [coordinate(point) for point in segment.geometry]
            options = [
                {(first, last) for way, first, last in edges[a, b] if way in route_ways[route.id]}
                for a, b in zip(track, track[1:])
            ]
            nodes = node_chain(options)
            if nodes:
                digest = geometry_digest([point.model_dump() for point in segment.geometry])
                catalog.setdefault(route.id, {})[str(index)] = [digest, nodes]
    return catalog


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("extract", type=Path)
    parser.add_argument("seed_directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--keep-existing", action="store_true", help="保留之前已核对且本次未找到的轨迹索引")
    args = parser.parse_args()
    paths = sorted([*args.seed_directory.glob("*.json"), *args.seed_directory.glob("*.json.gz")])
    routes = [route for path in paths for route in load_curated(path) if route.source_kind == "osm"]
    catalog = build_catalog(args.extract, routes)
    if args.keep_existing and args.output.exists():
        previous = json.loads(gzip.decompress(args.output.read_bytes()))
        for route, sections in previous.items():
            current = catalog.setdefault(route, {})
            for position, entry in sections.items():
                current.setdefault(position, entry)
    content = json.dumps(catalog, separators=(",", ":"), sort_keys=True).encode()
    args.output.write_bytes(gzip.compress(content, mtime=0))
    missing = sorted(route.id for route in routes if len(catalog.get(route.id, {})) != len(route.segments))
    print(f"已完整核对 {len(routes) - len(missing)} / {len(routes)} 条路线。")
    if missing:
        print("未完整匹配的既有轨迹：" + "、".join(missing))


if __name__ == "__main__":
    main()
