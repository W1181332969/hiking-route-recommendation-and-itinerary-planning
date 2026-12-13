"""Shared route data contract. Distances and ascent use metres."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

Text = Annotated[str, Field(min_length=1, max_length=250)]
RouteId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,79}$")]


class RouteData(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Point(RouteData):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class WeatherPoint(Point):
    timezone: Text


class WeatherDay(RouteData):
    condition: Text
    low: float
    high: float
    uv: float = Field(ge=0)
    rain: bool
    concern: Text | None = None


class OvernightOption(RouteData):
    kind: Literal["lodging", "camp"]
    name: Text
    source_url: HttpUrl | None = None
    verified: bool = False


class RouteNode(RouteData):
    name: Text
    point: Point | None = None
    overnight: list[OvernightOption] = Field(default_factory=list)


class RouteSegment(RouteData):
    start_index: int = Field(ge=0)
    end_index: int = Field(gt=0)
    distance_meters: int = Field(gt=0)
    ascent_meters: int | None = Field(None, ge=0)
    rough: bool = False
    reference_minutes: int | None = Field(None, gt=0)
    geometry: list[Point] = Field(default_factory=list)
    osm_node_ids: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_osm_nodes(self) -> "RouteSegment":
        if self.osm_node_ids and (
            len(self.osm_node_ids) != len(self.geometry)
            or any(node <= 0 for node in self.osm_node_ids)
            or any(a == b for a, b in zip(self.osm_node_ids, self.osm_node_ids[1:]))
        ):
            raise ValueError("OSM 节点须逐个对应路线坐标，相邻节点须不同。")
        return self


class EndpointPair(RouteData):
    start_id: RouteId
    end_id: RouteId
    start_name: Text
    end_name: Text
    order: int = Field(ge=1)
    list_in_region: bool = False


class Route(RouteData):
    id: RouteId
    name: Text
    region: Text
    surface: Text
    source_kind: Literal["demo", "published", "osm"]
    is_catalog_segment: bool = False
    minimum_days: int = Field(default=1, ge=1, le=7)
    endpoint_pair: EndpointPair | None = None
    source_url: HttpUrl | None = None
    source_references: list[HttpUrl] = Field(default_factory=list)
    snow: bool = False
    landmarks: list[Text] = Field(default_factory=list)
    weather_point: WeatherPoint | None = None
    demo_forecast: list[WeatherDay] = Field(default_factory=list)
    nodes: list[RouteNode] = Field(min_length=2)
    segments: list[RouteSegment] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_route(self) -> "Route":
        if self.source_kind != "demo" and not self.source_url:
            raise ValueError("公开路线必须提供来源链接。")
        if self.source_kind != "demo" and self.demo_forecast:
            raise ValueError("模拟天气只适用于演示路线。")
        if len(self.segments) != len(self.nodes) - 1:
            raise ValueError("路段数必须等于节点数减一。")
        for index, segment in enumerate(self.segments):
            if (segment.start_index, segment.end_index) != (index, index + 1):
                raise ValueError(f"第 {index + 1} 段未按顺序连接相邻节点。")
            if segment.geometry:
                if len(segment.geometry) < 2:
                    raise ValueError("有轨迹的路段至少需要两个坐标。")
                endpoints = (self.nodes[index].point, self.nodes[index + 1].point)
                track_ends = (segment.geometry[0], segment.geometry[-1])
                if any(point is not None and point != track_end for point, track_end in zip(endpoints, track_ends)):
                    raise ValueError(f"第 {index + 1} 段的轨迹端点与路线节点不一致。")
        for node in self.nodes:
            for option in node.overnight:
                if self.source_kind != "demo" and option.verified and not option.source_url:
                    raise ValueError("已核实的真实过夜点必须提供来源链接。")
        return self
