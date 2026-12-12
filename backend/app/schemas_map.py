from pydantic import BaseModel

from app.domain.route import Point, Route
from app.services.track_sections import indexed_track


class MapNode(BaseModel):
    name: str
    point: Point | None


class RouteMap(BaseModel):
    nodes: list[MapNode]
    segments: list[list[Point]]
    track_version: str | None = None

    @classmethod
    def from_route(cls, route: Route) -> "RouteMap":
        track = indexed_track(route)
        return cls(
            nodes=[MapNode(name=node.name, point=node.point) for node in route.nodes],
            segments=[segment.geometry for segment in route.segments],
            track_version=track.version if track else None,
        )
