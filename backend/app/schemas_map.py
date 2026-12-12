from pydantic import BaseModel

from app.domain.route import Point, Route


class MapNode(BaseModel):
    name: str
    point: Point | None


class RouteMap(BaseModel):
    nodes: list[MapNode]
    segments: list[list[Point]]

    @classmethod
    def from_route(cls, route: Route) -> "RouteMap":
        return cls(
            nodes=[MapNode(name=node.name, point=node.point) for node in route.nodes],
            segments=[segment.geometry for segment in route.segments],
        )
