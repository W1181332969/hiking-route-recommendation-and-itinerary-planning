from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, HttpUrl

from app.domain.route import Route, RouteId, WeatherPoint
from app.persistence.repositories import RouteRepository
from app.schemas_map import RouteMap

from .dependencies import Database, require_account

router = APIRouter(prefix="/api/routes", tags=["routes"], dependencies=[Depends(require_account)])


class RouteSummary(BaseModel):
    id: RouteId
    name: str
    region: str
    surface: str
    source_kind: Literal["demo", "published", "osm"]
    is_catalog_segment: bool = False
    source_url: HttpUrl | None = None
    weather_point: WeatherPoint | None = None


@router.get("")
def list_routes(session: Database, region: str | None = None) -> list[RouteSummary]:
    return [RouteSummary.model_validate(row) for row in RouteRepository(session).summaries(region)]


@router.get("/maps")
def get_route_maps(ids: Annotated[list[RouteId], Query(min_length=1, max_length=12)], session: Database) -> dict[str, RouteMap]:
    rows = RouteRepository(session).get_many(list(dict.fromkeys(ids)))
    return {route.id: RouteMap.from_route(route) for route in rows}


@router.get("/{route_id}/map")
def get_route_map(route_id: str, session: Database) -> RouteMap:
    return RouteMap.from_route(get_route(route_id, session))


@router.get("/{route_id}")
def get_route(route_id: str, session: Database) -> Route:
    route = RouteRepository(session).get(route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="路线不存在。")
    return route
