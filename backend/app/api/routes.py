from fastapi import APIRouter, HTTPException

from app.domain.route import Route
from app.persistence.repositories import RouteRepository
from app.schemas_map import RouteMap

from .dependencies import Database

router = APIRouter(prefix="/api/routes", tags=["routes"])


@router.get("")
def list_routes(session: Database, region: str | None = None) -> list[Route]:
    return RouteRepository(session).list(region)


@router.get("/{route_id}/map")
def get_route_map(route_id: str, session: Database) -> RouteMap:
    return RouteMap.from_route(get_route(route_id, session))


@router.get("/{route_id}")
def get_route(route_id: str, session: Database) -> Route:
    route = RouteRepository(session).get(route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="路线不存在。")
    return route
