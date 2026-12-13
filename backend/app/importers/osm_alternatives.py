"""Generate distinct walking alternatives between OSM nodes from a regional extract."""

from itertools import permutations
from math import ceil
from pathlib import Path

from pydantic import Field, HttpUrl

from app.domain.route import EndpointPair, Route, RouteData, RouteId, RouteNode, RouteSegment, Text, WeatherPoint
from .osm_network import Edge, WalkingNetwork, _read_network


class Hub(RouteData):
    id: RouteId
    name: Text
    osm_node_id: int = Field(gt=0)


class Selection(RouteData):
    region: Text
    bounds: tuple[float, float, float, float]
    weather_point: WeatherPoint | None = None
    hubs: list[Hub] = Field(min_length=2, max_length=20)
    allowed_way_ids: list[int] = Field(default_factory=list)
    reviewed_connector_way_ids: list[int] = Field(default_factory=list)
    source_references: list[HttpUrl] = Field(default_factory=list)
    surface: Text = "OSM 连通步行路网"
    featured_pairs: list[tuple[RouteId, RouteId]] = Field(default_factory=list)
    skip_pairs: list[tuple[RouteId, RouteId]] = Field(default_factory=list)
    min_distance_meters: int = Field(0, ge=0, le=15000)


def distance(path: list[Edge]) -> float:
    return sum(edge.meters for edge in path)


def links(start: int, path: list[Edge]) -> dict[tuple[int, int], float]:
    result = {}
    for edge in path:
        result[tuple(sorted((start, edge.target)))] = edge.meters
        start = edge.target
    return result


def corridor(network: WalkingNetwork, start: int, path: list[Edge]) -> dict[tuple[int, int], float]:
    """Approximate spatial overlap as well as shared graph edges."""
    cells: dict[tuple[int, int], float] = {}
    for edge in path:
        first, last = network.points[start], network.points[edge.target]
        samples = ceil(edge.meters / 40)
        for index in range(samples):
            portion = (index + 0.5) / samples
            latitude = first.latitude + (last.latitude - first.latitude) * portion
            longitude = first.longitude + (last.longitude - first.longitude) * portion
            cell = (int(latitude * 2500), int(longitude * 2100))
            cells[cell] = cells.get(cell, 0) + edge.meters / samples
        start = edge.target
    return cells


def distinct(
    candidate: dict[tuple[int, int], float], other: dict[tuple[int, int], float]
) -> bool:
    nearby = {(row + i, col + j) for row, col in other for i in (-1, 0, 1) for j in (-1, 0, 1)}
    away = sum(length for cell, length in candidate.items() if cell not in nearby)
    return away >= max(250, sum(candidate.values()) * 0.12)


def alternatives(network: WalkingNetwork, start: int, end: int) -> list[list[Edge]]:
    first = network.path(start, end, cost=lambda _, edge: edge.meters)
    maximum = distance(first) * 1.75
    chosen = [first]
    footprints = [corridor(network, start, first)]
    for _ in range(2):
        used = set().union(*(links(start, path) for path in chosen))
        candidates = []
        for penalty in (1.7, 2.5, 4.0, 7.0):
            def cost(node, edge, factor=penalty):
                key = tuple(sorted((node, edge.target)))
                return edge.meters * (factor if key in used else 1)

            path = network.path(start, end, cost=cost)
            if distance(path) > maximum:
                continue
            footprint = corridor(network, start, path)
            if all(distinct(footprint, previous) and distinct(previous, footprint) for previous in footprints):
                candidates.append((path, footprint))
        if not candidates:
            break
        path, footprint = min(candidates, key=lambda entry: distance(entry[0]))
        chosen.append(path)
        footprints.append(footprint)
    return [first, *sorted(chosen[1:], key=distance)]


def load_alternatives(path: Path, manifest: Path) -> list[Route]:
    selection = Selection.model_validate_json(manifest.read_bytes())
    south, west, north, east = selection.bounds
    if not -90 <= south < north <= 90 or not -180 <= west < east <= 180:
        raise ValueError("OSM 路网范围无效。")
    if len({hub.id for hub in selection.hubs}) != len(selection.hubs):
        raise ValueError("起终点编号不能重复。")
    if len({hub.osm_node_id for hub in selection.hubs}) != len(selection.hubs):
        raise ValueError("起终点不能使用同一个地图节点。")
    hubs = {hub.id for hub in selection.hubs}
    featured_pairs = set(selection.featured_pairs)
    skip_pairs = set(selection.skip_pairs)
    for start, end in featured_pairs | skip_pairs:
        if start == end or start not in hubs or end not in hubs:
            raise ValueError("推荐或排除的组合必须引用两个不同的清单点位。")
    network = _read_network(
        path, selection.bounds, strict=True, allowed_ways=frozenset(selection.allowed_way_ids)
    )
    missing = [hub.name for hub in selection.hubs if hub.osm_node_id not in network.points]
    if missing:
        raise ValueError(f"步行路网中找不到清单点位：{'、'.join(missing)}")
    routes = []
    for start, end in permutations(selection.hubs, 2):
        pair = (start.id, end.id)
        if pair in skip_pairs:
            continue
        try:
            options = alternatives(network, start.osm_node_id, end.osm_node_id)
        except ValueError:
            continue
        if not selection.min_distance_meters <= distance(options[0]) <= 15000:
            continue
        for index, steps in enumerate(options, 1):
            ways = list(dict.fromkeys(edge.way_id for edge in steps))
            node_ids = [start.osm_node_id, *(edge.target for edge in steps)]
            points = [network.points[node] for node in node_ids]
            routes.append(Route(
                id=f"od-{start.id}-{end.id}-{index}",
                name=f"{start.name} → {end.name} · {'最短方案' if index == 1 else f'备选 {index - 1}'}",
                region=selection.region, surface=selection.surface,
                source_kind="osm", source_url=f"https://www.openstreetmap.org/way/{ways[0]}",
                source_references=[*selection.source_references,
                                   *(f"https://www.openstreetmap.org/way/{way}" for way in ways)],
                endpoint_pair=EndpointPair(
                    start_id=start.id, end_id=end.id, start_name=start.name, end_name=end.name, order=index,
                    list_in_region=pair in featured_pairs,
                ),
                weather_point=selection.weather_point,
                nodes=[RouteNode(name=start.name, point=points[0]), RouteNode(name=end.name, point=points[-1])],
                segments=[RouteSegment(
                    start_index=0, end_index=1, distance_meters=round(distance(steps)),
                    rough=any(edge.rough for edge in steps), geometry=points, osm_node_ids=node_ids,
                )],
            ))
    return routes
