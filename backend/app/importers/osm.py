"""Turn a reviewed list of OSM way IDs into canonical route records."""

from dataclasses import dataclass
from itertools import pairwise
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

import osmium
from pydantic import Field, TypeAdapter

from app.domain.route import Point, Route, RouteData, RouteId, RouteNode, RouteSegment, Text

ROUGH_SURFACES = {"gravel", "fine_gravel", "ground", "dirt", "mud", "rock", "stone", "sand"}


class OsmRouteSelection(RouteData):
    id: RouteId
    name: Text
    region: Text
    start_name: Text
    end_name: Text
    way_ids: list[int] = Field(min_length=1)
    start_node_id: int | None = Field(default=None, gt=0)


@dataclass(frozen=True)
class Way:
    id: int
    nodes: tuple[int, ...]
    points: tuple[Point, ...]
    surface: str | None

    def reversed(self) -> "Way":
        return Way(self.id, self.nodes[::-1], self.points[::-1], self.surface)


def _is_walkable_candidate(tags) -> bool:
    foot = tags.get("foot")
    if foot in {"no", "private"}:
        return False
    if foot in {"yes", "designated", "permissive"}:
        return True
    return tags.get("access") not in {"no", "private"} and tags.get("highway") in {
        "footway", "path", "pedestrian", "track", "steps", "cycleway", "living_street",
        "service", "unclassified", "residential",
    }


def _length_meters(points: tuple[Point, ...], *, rounded: bool = True) -> int | float:
    meters = 0.0
    for start, end in pairwise(points):
        a, b = radians(start.latitude), radians(end.latitude)
        dy = b - a
        dx = radians(end.longitude - start.longitude)
        haversine = sin(dy / 2) ** 2 + cos(a) * cos(b) * sin(dx / 2) ** 2
        meters += 2 * 6371008.8 * asin(sqrt(min(1.0, haversine)))
    return round(meters) if rounded else meters


def _read_ways(path: Path, selected: set[int]) -> dict[int, Way]:
    ways: dict[int, Way] = {}

    class Handler(osmium.SimpleHandler):
        def way(self, way):
            if way.id not in selected:
                return
            if not _is_walkable_candidate(way.tags):
                raise ValueError(f"OSM way {way.id} 的道路类型或通行标签不适用于步行导入。")
            if len(way.nodes) < 2 or any(not node.location.valid() for node in way.nodes):
                raise ValueError(f"OSM way {way.id} 缺少完整节点坐标。")
            ways[way.id] = Way(
                way.id,
                tuple(node.ref for node in way.nodes),
                tuple(Point(latitude=node.lat, longitude=node.lon) for node in way.nodes),
                way.tags.get("surface"),
            )

    Handler().apply_file(str(path), locations=True)
    missing = selected - ways.keys()
    if missing:
        raise ValueError(f"数据文件中缺少 OSM way：{', '.join(map(str, sorted(missing)))}")
    return ways


def _orient(ways: list[Way], first: Way, start_node_id: int | None) -> list[Way] | None:
    if start_node_id is not None and first.nodes[0] != start_node_id:
        return None
    ordered = [first]
    for way in ways[1:]:
        end = ordered[-1].nodes[-1]
        if way.nodes[0] == end:
            ordered.append(way)
        elif way.nodes[-1] == end:
            ordered.append(way.reversed())
        else:
            return None
    return ordered


def _build_route(selection: OsmRouteSelection, available: dict[int, Way]) -> Route:
    ways = [available[way_id] for way_id in selection.way_ids]
    first = ways[0]
    ordered = _orient(ways, first, selection.start_node_id) or _orient(
        ways, first.reversed(), selection.start_node_id
    )
    if ordered is None:
        raise ValueError(f"路线 {selection.id} 的 OSM 道路未按顺序相接，或起点编号不匹配。")
    nodes = [RouteNode(name=selection.start_name, point=ordered[0].points[0])]
    segments = []
    for index, way in enumerate(ordered):
        finish = index == len(ordered) - 1
        name = selection.end_name if finish else f"路段 {index + 1} 终点"
        nodes.append(RouteNode(name=name, point=way.points[-1]))
        segments.append(RouteSegment(
            start_index=index, end_index=index + 1, distance_meters=_length_meters(way.points),
            rough=way.surface in ROUGH_SURFACES, geometry=list(way.points),
        ))
    return Route(
        id=selection.id,
        name=selection.name,
        region=selection.region,
        surface="OSM 步行路段",
        source_kind="osm",
        source_url=f"https://www.openstreetmap.org/way/{first.id}",
        source_references=[f"https://www.openstreetmap.org/way/{way.id}" for way in ordered],
        nodes=nodes,
        segments=segments,
    )


def load_osm(path: Path, manifest: Path) -> list[Route]:
    selections = TypeAdapter(list[OsmRouteSelection]).validate_json(manifest.read_bytes())
    ways = _read_ways(path, {way_id for selection in selections for way_id in selection.way_ids})
    return [_build_route(selection, ways) for selection in selections]


def discover_ways(path: Path, bounds: tuple[float, float, float, float]) -> list[dict]:
    """List named candidates in a south, west, north, east bounding box."""
    south, west, north, east = bounds
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("范围须按南纬度、西经度、北纬度、东经度填写。")
    matches = []

    class Handler(osmium.SimpleHandler):
        def way(self, way):
            name = way.tags.get("name")
            if not name or not _is_walkable_candidate(way.tags):
                return
            if any(node.location.valid() and south <= node.lat <= north and west <= node.lon <= east for node in way.nodes):
                matches.append({"way_id": way.id, "name": name, "highway": way.tags.get("highway")})

    Handler().apply_file(str(path), locations=True)
    return sorted(matches, key=lambda item: (item["name"], item["way_id"]))
