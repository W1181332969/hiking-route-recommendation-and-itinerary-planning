"""Add varied multi-day itineraries by joining indexed paths at sourced overnight stops."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from itertools import permutations, product
from pathlib import Path

from app.config import BACKEND_DIR
from app.domain.planner import ItineraryPlanner, Preferences
from app.domain.route import EndpointPair, Route, RouteNode
from app.importers.curated import load_curated
from app.importers.expanded_routes import footprints, substantial_difference
from app.importers.osm import _length_meters
from app.services.track_sections import indexed_track
from scripts.build_route_expansion import write_pack


@dataclass(frozen=True)
class Leg:
    route: Route
    nodes: tuple[int, ...]
    edges: dict[tuple[int, int], float]


def route_legs(routes: list[Route]):
    legs = defaultdict(list)
    locations = {}
    for route in routes:
        pair = route.endpoint_pair
        if not pair or route.minimum_days != 1 or len(route.segments) != 1:
            continue
        track = indexed_track(route)
        if not track:
            continue
        nodes = track.segments[0]
        segment = route.segments[0]
        network_edges = {
            tuple(sorted((node, next_node))): _length_meters((point, next_point), rounded=False)
            for node, next_node, point, next_point in zip(nodes, nodes[1:], segment.geometry, segment.geometry[1:])
        }
        legs[pair.start_id, pair.end_id].append(Leg(route, nodes, network_edges))
        locations[nodes[0]] = pair.start_id
        locations[nodes[-1]] = pair.end_id
    return legs, locations


def connected(legs: tuple[Leg, ...]) -> bool:
    if any(a.nodes[-1] != b.nodes[0] or a.route.nodes[-1].point != b.route.nodes[0].point
           for a, b in zip(legs, legs[1:])):
        return False
    walked = set()
    for leg in legs:
        # A shared approach to accommodation may be unavoidable; repeated walking legs are excluded.
        if sum(leg.edges[key] for key in walked & leg.edges.keys()) > 110:
            return False
        walked.update(leg.edges)
    return True


def compose(legs: tuple[Leg, ...], nights, order: int, number: int) -> Route:
    first, last = legs[0].route, legs[-1].route
    start, end = first.nodes[0], last.nodes[-1]
    days = len(legs)
    references = list(dict.fromkeys(
        [url for leg in legs for url in [leg.route.source_url, *leg.route.source_references]]
        + [option.source_url for options in nights for option in options]
    ))
    stops = [RouteNode(name=leg.route.nodes[-1].name, point=leg.route.nodes[-1].point, overnight=options)
             for leg, options in zip(legs[:-1], nights, strict=True)]
    key = sha256(repr(tuple(leg.nodes for leg in legs)).encode()).hexdigest()[:20]
    return Route(
        id=f"overnight-{key}", name=f"{start.name} → {end.name} · {days} 日步行备选 {number}",
        region=first.region, source_kind="osm", surface=first.surface, minimum_days=days,
        source_url=first.source_url, source_references=references, weather_point=first.weather_point,
        endpoint_pair=EndpointPair(start_id=first.endpoint_pair.start_id, end_id=last.endpoint_pair.end_id,
                                   start_name=start.name, end_name=end.name, order=order, list_in_region=True),
        nodes=[start, *stops, end],
        segments=[leg.route.segments[0].model_copy(update={
            "osm_node_ids": list(leg.nodes), "start_index": i, "end_index": i + 1,
        }) for i, leg in enumerate(legs)],
    )


def additions(routes: list[Route], target: int = 3) -> list[Route]:
    legs, locations = route_legs(routes)
    nights = {}
    known = defaultdict(list)
    next_order = defaultdict(int)
    for route in routes:
        pair = route.endpoint_pair
        if pair:
            key = (pair.start_id, pair.end_id)
            next_order[key] = max(next_order[key], pair.order)
        track = indexed_track(route)
        if not track or route.minimum_days == 1 and not any(node.overnight for node in route.nodes[1:-1]):
            continue
        ids = [track.segments[0][0], *(segment[-1] for segment in track.segments)]
        verified = 0
        for node_id, node in zip(ids[1:-1], route.nodes[1:-1], strict=True):
            options = [option for option in node.overnight if option.verified and option.source_url]
            if options and node_id in locations:
                nights[locations[node_id]] = options
                verified += 1
        if ids[0] in locations and ids[-1] in locations:
            key = (locations[ids[0]], locations[ids[-1]])
            # Some original routes support more than one trip length.
            for days in range(max(2, route.minimum_days), min(3, verified + 1) + 1):
                known[*key, days].extend(
                    footprint for _, footprint in footprints([route.model_copy(update={
                        "endpoint_pair": EndpointPair(start_id=key[0], end_id=key[1], start_name=route.nodes[0].name,
                                                      end_name=route.nodes[-1].name, order=1),
                    })]).get((route.region, *key), [])
                )
    built = []
    for days in (2, 3):
        for start, end in permutations(sorted(set(locations.values())), 2):
            key = (start, end)
            used = known[*key, days]
            if len(used) >= target:
                continue
            choices = []
            for stops in permutations(sorted(nights.keys() - {start, end}), days - 1):
                chain = (start, *stops, end)
                options = [legs.get((a, b), []) for a, b in zip(chain, chain[1:])]
                choices.extend((combo, [nights[node] for node in stops]) for combo in product(*options))
            choices.sort(key=lambda choice: (
                max(leg.route.segments[0].distance_meters for leg in choice[0]),
                sum(leg.route.segments[0].distance_meters for leg in choice[0]),
            ))
            for combo, options in choices:
                if not connected(combo) or any(leg.route.segments[0].distance_meters < 500 for leg in combo):
                    continue
                route = compose(combo, options, next_order[key] + 1, len(used) + 1)
                common = set.intersection(*({option.kind for option in stop} for stop in options))
                if not any(ItineraryPlanner(route, Preferences(
                    region=route.region, date=date(2026, 12, 13), days=days,
                    mode="heavy" if kind == "camp" else "light", unit="hours", limit=5,
                )).plan() for kind in common):
                    continue
                [(order, footprint)] = footprints([route])[route.region, *key]
                if any(not (substantial_difference(footprint, old) and substantial_difference(old, footprint))
                       for old in used):
                    continue
                used.append(footprint)
                built.append(route)
                next_order[key] += 1
                if len(used) >= target:
                    break
    return built


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Directory for the route packs")
    parser.add_argument("--snapshot", required=True)
    args = parser.parse_args()
    seeds = sorted((BACKEND_DIR / "data" / "seeds").glob("*.json*"))
    regions = defaultdict(list)
    for path in seeds:
        if path.name.startswith("expanded_multiday_"):
            continue
        for route in load_curated(path):
            if route.source_kind == "osm":
                regions[route.region].append(route)
    for key, title in (("east", "武汉东湖"), ("wudang", "十堰武当山"), ("liangzi", "武汉江夏梁子湖")):
        built = additions(regions[title])
        for index, start in enumerate(range(0, len(built), 300), 1):
            write_pack(args.output / f"expanded_multiday_{key}_{index:02}.json.gz",
                       built[start:start + 300], args.snapshot, share_tracks=True)
        print(title, len(built), flush=True)


if __name__ == "__main__":
    main()
