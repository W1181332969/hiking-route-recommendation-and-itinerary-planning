"""Build selected routes from connected OSM ways and reviewed waypoint nodes."""

from collections import defaultdict
from dataclasses import dataclass
from heapq import heappop, heappush
from pathlib import Path

import osmium
from pydantic import Field, HttpUrl, TypeAdapter, model_validator

from app.domain.route import OvernightOption, Point, Route, RouteData, RouteId, RouteNode, RouteSegment, Text, WeatherPoint
from .osm import ROUGH_SURFACES, _is_walkable_candidate, _length_meters


class Waypoint(RouteData):
    osm_node_id: int = Field(gt=0)
    name: Text
    overnight: list[OvernightOption] = Field(default_factory=list)


class NetworkSelection(RouteData):
    id: RouteId
    name: Text
    region: Text
    surface: Text
    bounds: tuple[float, float, float, float]
    waypoints: list[Waypoint] = Field(min_length=2)
    source_references: list[HttpUrl] = Field(default_factory=list)
    weather_point: WeatherPoint | None = None

    @model_validator(mode="after")
    def validate_selection(self) -> "NetworkSelection":
        south, west, north, east = self.bounds
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            raise ValueError("范围须按南纬度、西经度、北纬度、东经度填写。")
        if any(a.osm_node_id == b.osm_node_id for a, b in zip(self.waypoints, self.waypoints[1:])):
            raise ValueError("相邻规划节点必须不同。")
        return self


@dataclass(frozen=True)
class Edge:
    target: int
    way_id: int
    meters: float
    weight: float
    rough: bool


class WalkingNetwork:
    def __init__(self):
        self.points: dict[int, Point] = {}
        self.neighbors: dict[int, list[Edge]] = defaultdict(list)

    def path(self, start: int, target: int) -> list[Edge]:
        if start not in self.points or target not in self.points:
            raise ValueError(f"OSM 规划节点 {start} 或 {target} 未出现在所选范围的步行路网中。")
        costs = {start: 0.0}
        previous: dict[int, tuple[int, Edge]] = {}
        queue = [(0.0, start)]
        while queue:
            cost, node = heappop(queue)
            if node == target:
                steps = []
                while node != start:
                    node, edge = previous[node]
                    steps.append(edge)
                return steps[::-1]
            if cost != costs[node]:
                continue
            for edge in self.neighbors[node]:
                new_cost = cost + edge.weight
                if edge.target not in costs or new_cost < costs[edge.target]:
                    costs[edge.target] = new_cost
                    previous[edge.target] = (node, edge)
                    heappush(queue, (new_cost, edge.target))
        raise ValueError(f"OSM 规划节点 {start} 和 {target} 之间没有连通的步行路径。")


def _read_network(path: Path, bounds: tuple[float, float, float, float]) -> WalkingNetwork:
    south, west, north, east = bounds
    network = WalkingNetwork()

    class Handler(osmium.SimpleHandler):
        def way(self, way):
            tags = way.tags
            road = tags.get("highway")
            access = tags.get("access")
            restricted = {"no", "private", "customers", "permit"}
            if tags.get("motorroad") == "yes" or tags.get("foot") in restricted:
                return
            if access in restricted and tags.get("foot") not in {"yes", "designated", "permissive"}:
                return
            if not _is_walkable_candidate(tags) and road not in {"secondary", "tertiary"}:
                return
            rough = tags.get("surface") in ROUGH_SURFACES
            penalty = {"secondary": 2, "tertiary": 1.4}.get(road, 1)
            previous = None
            for node in way.nodes:
                if not node.location.valid() or not (south <= node.lat <= north and west <= node.lon <= east):
                    previous = None
                    continue
                point = Point(latitude=node.lat, longitude=node.lon)
                network.points[node.ref] = point
                if previous is not None and previous != node.ref:
                    meters = _length_meters((network.points[previous], point), rounded=False)
                    if meters > 0:
                        cost = meters * penalty
                        network.neighbors[previous].append(Edge(node.ref, way.id, meters, cost, rough))
                        network.neighbors[node.ref].append(Edge(previous, way.id, meters, cost, rough))
                previous = node.ref

    Handler().apply_file(str(path), locations=True)
    return network


def load_network_routes(path: Path, manifest: Path) -> list[Route]:
    selections = TypeAdapter(list[NetworkSelection]).validate_json(manifest.read_bytes())
    routes = []
    networks: dict[tuple[float, float, float, float], WalkingNetwork] = {}
    for selection in selections:
        if selection.bounds not in networks:
            networks[selection.bounds] = _read_network(path, selection.bounds)
        network = networks[selection.bounds]
        segments = []
        ways = []
        for index, (start, end) in enumerate(zip(selection.waypoints, selection.waypoints[1:])):
            edges = network.path(start.osm_node_id, end.osm_node_id)
            ways.extend(edge.way_id for edge in edges)
            points = [network.points[start.osm_node_id], *(network.points[edge.target] for edge in edges)]
            segments.append(RouteSegment(
                start_index=index,
                end_index=index + 1,
                distance_meters=_length_meters(tuple(points)),
                rough=any(edge.rough for edge in edges),
                geometry=points,
            ))
        nodes = [
            RouteNode(name=waypoint.name, point=network.points[waypoint.osm_node_id], overnight=waypoint.overnight)
            for waypoint in selection.waypoints
        ]
        routes.append(Route(
            id=selection.id, name=selection.name, region=selection.region, surface=selection.surface,
            source_kind="osm", source_url=f"https://www.openstreetmap.org/way/{ways[0]}",
            source_references=[*selection.source_references, *(
                f"https://www.openstreetmap.org/way/{way_id}" for way_id in dict.fromkeys(ways)
            )],
            nodes=nodes, segments=segments, weather_point=selection.weather_point,
        ))
    return routes
