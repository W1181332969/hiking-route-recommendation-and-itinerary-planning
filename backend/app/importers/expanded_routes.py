"""Build additional, geometrically distinct routes on lower-traffic OSM paths."""

import hashlib
from collections import defaultdict
from functools import cache, partial
from itertools import combinations, pairwise
from pathlib import Path

from app.domain.route import EndpointPair, Route, RouteNode, RouteSegment
from .osm_alternatives import Selection, corridor, distance
from .osm import _length_meters
from .osm_network import Edge, WalkingNetwork, _read_network

MAX_OPTIONS = 6
MAX_DISTANCE = 15000
SNAPSHOT_SOURCE = "https://download.geofabrik.de/asia/china/hubei.html"


def substantial_difference(first: dict, second: dict) -> bool:
    nearby = {(lat + i, lon + j) for lat, lon in second for i in (-1, 0, 1) for j in (-1, 0, 1)}
    different = sum(metres for cell, metres in first.items() if cell not in nearby)
    return different >= max(125, sum(first.values()) * 0.10)


def path_nodes(start, path):
    return [start, *(edge.target for edge in path)]


def expanded_options(network, start, end, existing, heuristic=None, *, target=MAX_OPTIONS, cells=None):
    def unique(footprint):
        return all(substantial_difference(footprint, old) and substantial_difference(old, footprint)
                   for old in accepted)

    try:
        first = network.path(start, end, heuristic=heuristic)
    except ValueError:
        return []
    if distance(first) > MAX_DISTANCE:
        return []
    maximum = min(MAX_DISTANCE, max(distance(first) * 2, distance(first) + 550))
    accepted = list(existing)
    extra = []
    current = first
    penalties = defaultdict(int)
    for _ in range(MAX_OPTIONS + 1):
        for a, b in pairwise(path_nodes(start, current)):
            penalties[min(a, b), max(a, b)] += 1
        footprint = corridor(network, start, current)
        if distance(current) <= maximum and unique(footprint):
            extra.append(current)
            accepted.append(footprint)
            if len(accepted) >= target:
                break
        choices = []
        seen_paths = set()
        occupied = {
            (lat + i, lon + j)
            for footprint in accepted
            for lat, lon in footprint
            for i in (-1, 0, 1) for j in (-1, 0, 1)
        } if cells else set()
        profiles = [(0.7, 0), (1.8, 0), (4.0, 0)]
        if cells:
            profiles.extend([(0.4, 0.85), (0.7, 2), (1.5, 4)])
        for penalty, overlap_penalty in profiles:
            def cost(node, edge):
                traversed = penalties[min(node, edge.target), max(node, edge.target)]
                nearby = overlap_penalty and cells[edge.target] in occupied
                return edge.weight * (1 + penalty * traversed + overlap_penalty * nearby)

            path = network.path(start, end, cost=cost, heuristic=heuristic)
            nodes = tuple(path_nodes(start, path))
            if nodes in seen_paths or distance(path) > maximum:
                continue
            seen_paths.add(nodes)
            footprint = corridor(network, start, path)
            if unique(footprint):
                choices.append((distance(path), path))
        if choices:
            current = min(choices, key=lambda choice: choice[0])[1]
        else:
            break
    return extra


def footprints(routes):
    known = defaultdict(list)
    for route in routes:
        if not route.endpoint_pair or not all(segment.geometry for segment in route.segments):
            continue
        pair = route.endpoint_pair
        network = WalkingNetwork()
        points = [*route.segments[0].geometry, *(point for segment in route.segments[1:] for point in segment.geometry[1:])]
        network.points = dict(enumerate(points))
        track = [Edge(i, 0, _length_meters((a, b), rounded=False), 0, False)
                 for i, (a, b) in enumerate(zip(points, points[1:]), 1) if a != b]
        if track:
            known[route.region, pair.start_id, pair.end_id].append((pair.order, corridor(network, 0, track)))
    return known


def expand(path: Path, selection: Selection, existing: list[Route], *, fill_sparse: bool = False) -> list[Route]:
    network = _read_network(path, selection.bounds, strict=True, lower_traffic=True,
                            reviewed_connectors=frozenset(selection.reviewed_connector_way_ids))
    missing = [hub.name for hub in selection.hubs if hub.osm_node_id not in network.points]
    if missing:
        raise ValueError("步行路网中缺少点位：" + "、".join(missing))
    known = footprints(route for route in existing if route.region == selection.region and route.minimum_days == 1)
    target = 3 if fill_sparse else MAX_OPTIONS
    cells = {node: (int(point.latitude * 2500), int(point.longitude * 2100))
             for node, point in network.points.items()} if fill_sparse else None

    @cache
    def straight_line(target: int, node: int) -> float:
        return _length_meters((network.points[node], network.points[target]), rounded=False)

    routes = []
    for first, last in combinations(selection.hubs, 2):
        for start, end in ((first, last), (last, first)):
            pair = (start.id, end.id)
            indexed = known[selection.region, *pair]
            if len(indexed) >= target:
                continue
            paths = expanded_options(network, start.osm_node_id, end.osm_node_id, [item[1] for item in indexed],
                                     partial(straight_line, end.osm_node_id), target=target, cells=cells)
            first_order = max((item[0] for item in indexed), default=0) + 1
            for order, track in enumerate(sorted(paths, key=distance), first_order):
                if distance(track) < selection.min_distance_meters:
                    continue
                ids = path_nodes(start.osm_node_id, track)
                digest = hashlib.sha256((",".join(map(str, ids))).encode()).hexdigest()[:16]
                points = [network.points[node] for node in ids]
                ways = [f"https://www.openstreetmap.org/way/{way}" for way in dict.fromkeys(edge.way_id for edge in track)]
                routes.append(Route(
                    id=f"walk-{digest}", name=f"{start.name} → {end.name} · {'步行方案' if order == 1 else f'备选 {order - 1}'}",
                    region=selection.region, surface=selection.surface, source_kind="osm",
                    source_url=ways[0], source_references=[SNAPSHOT_SOURCE, *selection.source_references, *ways],
                    endpoint_pair=EndpointPair(start_id=start.id, end_id=end.id, start_name=start.name,
                                               end_name=end.name, order=order),
                    weather_point=selection.weather_point,
                    nodes=[RouteNode(name=start.name, point=points[0]), RouteNode(name=end.name, point=points[-1])],
                    segments=[RouteSegment(start_index=0, end_index=1, distance_meters=round(distance(track)),
                                           rough=any(edge.rough for edge in track), geometry=points, osm_node_ids=ids)],
                ))
    return routes
