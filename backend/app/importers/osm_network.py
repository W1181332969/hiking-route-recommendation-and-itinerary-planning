"""Build selected routes from connected OSM ways and reviewed waypoint nodes."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from heapq import heappop, heappush
from pathlib import Path

import osmium
from pydantic import Field, HttpUrl, TypeAdapter, model_validator

from app.domain.route import EndpointPair, OvernightOption, Point, Route, RouteData, RouteId, RouteNode, RouteSegment, Text, WeatherPoint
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
    endpoint_pair: EndpointPair | None = None
    landmarks: list[Text] = Field(default_factory=list)
    strict_walking: bool = False
    allowed_way_ids: list[int] = Field(default_factory=list)
    reference_minutes: int | None = Field(None, gt=0)

    @model_validator(mode="after")
    def validate_selection(self) -> "NetworkSelection":
        south, west, north, east = self.bounds
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            raise ValueError("范围须按南纬度、西经度、北纬度、东经度填写。")
        if any(a.osm_node_id == b.osm_node_id for a, b in zip(self.waypoints, self.waypoints[1:])):
            raise ValueError("相邻规划节点必须不同。")
        if self.reference_minutes is not None and len(self.waypoints) != 2:
            raise ValueError("公开参考用时只用于单段路线。")
        if self.endpoint_pair and (
            self.waypoints[0].name != self.endpoint_pair.start_name
            or self.waypoints[-1].name != self.endpoint_pair.end_name
        ):
            raise ValueError("起终点名称须与首尾路网节点一致。")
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

    def path(
        self, start: int, target: int, *, cost: Callable[[int, Edge], float] | None = None,
        heuristic: Callable[[int], float] | None = None
    ) -> list[Edge]:
        if start not in self.points or target not in self.points:
            raise ValueError(f"OSM 规划节点 {start} 或 {target} 未出现在所选范围的步行路网中。")
        costs = {start: 0.0}
        previous: dict[int, tuple[int, Edge]] = {}
        queue = [(0.0, 0.0, start)]
        while queue:
            _, current_cost, node = heappop(queue)
            if current_cost != costs[node]:
                continue
            if node == target:
                steps = []
                while node != start:
                    node, edge = previous[node]
                    steps.append(edge)
                return steps[::-1]
            for edge in self.neighbors[node]:
                new_cost = current_cost + (cost(node, edge) if cost else edge.weight)
                if edge.target not in costs or new_cost < costs[edge.target]:
                    costs[edge.target] = new_cost
                    previous[edge.target] = (node, edge)
                    priority = new_cost + (heuristic(edge.target) if heuristic else 0)
                    heappush(queue, (priority, new_cost, edge.target))
        raise ValueError(f"OSM 规划节点 {start} 和 {target} 之间没有连通的步行路径。")


def _read_network(
    path: Path, bounds: tuple[float, float, float, float], *, strict: bool = False,
    allowed_ways: frozenset[int] = frozenset(), lower_traffic: bool = False,
    reviewed_connectors: frozenset[int] = frozenset(),
) -> WalkingNetwork:
    south, west, north, east = bounds
    network = WalkingNetwork()

    restricted = {"no", "private", "customers", "permit"}
    explicit_foot = {"yes", "designated", "permissive"}
    blocked = set()

    class Handler(osmium.SimpleHandler):
        def node(self, node):
            if strict and (
                node.tags.get("foot") in restricted
                or node.tags.get("access") in restricted and node.tags.get("foot") not in explicit_foot
            ):
                blocked.add(node.id)

        def way(self, way):
            if allowed_ways and way.id not in allowed_ways:
                return
            tags = way.tags
            road = tags.get("highway")
            access = tags.get("access")
            if tags.get("motorroad") == "yes" or tags.get("foot") in restricted:
                return
            if access in restricted and tags.get("foot") not in explicit_foot:
                return
            if lower_traffic and way.id not in reviewed_connectors and (
                road in {"motorway", "trunk", "primary", "secondary", "tertiary",
                         "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"}
                and (road not in {"secondary", "tertiary"} or (
                    tags.get("foot") not in explicit_foot and
                    tags.get("sidewalk") not in {"yes", "both", "left", "right"}
                ))
                or road == "service" and tags.get("service") in {"parking_aisle", "driveway", "drive-through"}
                and tags.get("foot") not in explicit_foot
            ):
                return
            if not _is_walkable_candidate(tags) and road not in {"secondary", "tertiary"}:
                return
            if strict and (
                tags.get("area") == "yes"
                or tags.get("indoor") == "yes"
                or bool(tags.get("access:conditional") or tags.get("foot:conditional"))
                or access == "destination" and tags.get("foot") not in explicit_foot
                or road == "cycleway" and tags.get("foot") not in explicit_foot
                or tags.get("sidewalk") in {"no", "none"} and road in {"secondary", "tertiary"}
                or tags.get("sac_scale") not in {None, "hiking"}
            ):
                return
            rough = tags.get("surface") in ROUGH_SURFACES
            penalty = {"secondary": 2, "tertiary": 1.4}.get(road, 1)
            previous = None
            for node in way.nodes:
                if node.ref in blocked or not node.location.valid() or not (south <= node.lat <= north and west <= node.lon <= east):
                    previous = None
                    continue
                point = Point(latitude=node.lat, longitude=node.lon)
                network.points[node.ref] = point
                if previous is not None and previous != node.ref:
                    meters = _length_meters((network.points[previous], point), rounded=False)
                    if meters > 0:
                        cost = meters * penalty
                        direction = tags.get("oneway:foot") if strict else None
                        if direction != "-1":
                            network.neighbors[previous].append(Edge(node.ref, way.id, meters, cost, rough))
                        if direction not in {"yes", "1", "true"}:
                            network.neighbors[node.ref].append(Edge(previous, way.id, meters, cost, rough))
                previous = node.ref

    Handler().apply_file(str(path), locations=True)
    return network


def load_network_routes(path: Path, manifest: Path) -> list[Route]:
    selections = TypeAdapter(list[NetworkSelection]).validate_json(manifest.read_bytes())
    routes = []
    networks: dict[tuple, WalkingNetwork] = {}
    for selection in selections:
        allowed_ways = frozenset(selection.allowed_way_ids)
        key = (selection.bounds, selection.strict_walking, allowed_ways)
        if key not in networks:
            networks[key] = _read_network(path, selection.bounds, strict=selection.strict_walking,
                                          allowed_ways=allowed_ways)
        network = networks[key]
        segments = []
        ways = []
        for index, (start, end) in enumerate(zip(selection.waypoints, selection.waypoints[1:])):
            edges = network.path(start.osm_node_id, end.osm_node_id)
            ways.extend(edge.way_id for edge in edges)
            node_ids = [start.osm_node_id, *(edge.target for edge in edges)]
            points = [network.points[node] for node in node_ids]
            segments.append(RouteSegment(
                start_index=index,
                end_index=index + 1,
                distance_meters=_length_meters(tuple(points)),
                rough=any(edge.rough for edge in edges),
                reference_minutes=selection.reference_minutes,
                geometry=points,
                osm_node_ids=node_ids,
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
            endpoint_pair=selection.endpoint_pair, landmarks=selection.landmarks,
        ))
    return routes
