"""Extract mapped walking segments in bulk without assigning artificial route names."""

from pathlib import Path

import osmium

from app.domain.route import Point, Route, RouteNode, RouteSegment, WeatherPoint
from .osm import ROUGH_SURFACES, _length_meters

RESTRICTED = {"no", "private", "customers", "permit", "destination"}
WALKING = {"path", "footway", "pedestrian", "steps"}
PERMITTED = {"yes", "designated", "permissive"}


def eligible(tags) -> bool:
    highway = tags.get("highway")
    shared = highway in {"cycleway", "track"} and tags.get("foot") in PERMITTED
    return (
        (highway in WALKING or shared)
        and tags.get("foot") not in RESTRICTED
        and tags.get("access") not in RESTRICTED
        and tags.get("indoor") != "yes"
        and tags.get("area") != "yes"
        and tags.get("motorroad") != "yes"
        and tags.get("footway") not in {"crossing", "sidewalk"}
        and not tags.get("access:conditional")
        and not tags.get("foot:conditional")
        and tags.get("sac_scale") in {None, "hiking"}
    )


def load_catalog(
    path: Path, bounds: tuple[float, float, float, float], region: str, minimum: int,
    weather_point: WeatherPoint | None = None,
) -> list[Route]:
    south, west, north, east = bounds
    if not -90 <= south < north <= 90 or not -180 <= west < east <= 180:
        raise ValueError("按南纬度、西经度、北纬度、东经度指定有效范围。")
    if minimum < 1:
        raise ValueError("最短路段须大于零。")
    routes = []
    seen = set()

    class Handler(osmium.SimpleHandler):
        def way(self, way):
            tags = way.tags
            if not eligible(tags):
                return
            points = []
            for node in way.nodes:
                if not node.location.valid() or not (
                    south <= node.lat <= north and west <= node.lon <= east
                ):
                    return
                if not points or (points[-1].latitude, points[-1].longitude) != (node.lat, node.lon):
                    points.append(Point(latitude=node.lat, longitude=node.lon))
            if len(points) < 2:
                return
            distance = _length_meters(tuple(points))
            if distance < minimum:
                return
            trace = tuple((point.latitude, point.longitude) for point in points)
            key = min(trace, trace[::-1])
            if key in seen:
                return
            seen.add(key)

            name = tags.get("name")
            label = f"{name}（OSM 路段 {way.id}）" if name else f"步道路段 {way.id}"
            routes.append(Route(
                id=f"osm-segment-{way.id}", name=label, region=region, surface="自动提取的步道路段",
                source_kind="osm", is_catalog_segment=True, weather_point=weather_point,
                source_url=f"https://www.openstreetmap.org/way/{way.id}",
                nodes=[
                    RouteNode(name="路段首点", point=points[0]),
                    RouteNode(name="路段末点", point=points[-1]),
                ],
                segments=[RouteSegment(
                    start_index=0, end_index=1, distance_meters=distance,
                    rough=tags.get("surface") in ROUGH_SURFACES, geometry=points,
                )],
            ))

    Handler().apply_file(str(path), locations=True)
    return sorted(routes, key=lambda route: route.id)
