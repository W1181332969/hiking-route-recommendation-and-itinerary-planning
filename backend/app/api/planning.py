from fastapi import APIRouter, HTTPException

from app.domain.planner import Preferences
from app.domain.route import RouteId
from app.persistence.repositories import RouteRepository
from app.schemas import EndpointAvailability, Plan, PlanRequest
from app.services import recommendation
from .dependencies import Database

router = APIRouter(prefix="/api", tags=["planning"])


@router.get("/endpoint-pairs")
def endpoint_pairs(region: str, session: Database) -> list[EndpointAvailability]:
    grouped = {}
    for pair in RouteRepository(session).endpoint_pairs(region):
        key = (pair.start_id, pair.end_id)
        if key not in grouped:
            grouped[key] = EndpointAvailability(**pair.model_dump(exclude={"order", "list_in_region"}), options=0)
        grouped[key].options += 1
    return sorted(grouped.values(), key=lambda row: (-row.options, row.start_id, row.end_id))


@router.post("/recommendations")
def recommend(
    preferences: Preferences, session: Database, include_catalog: bool = False,
    start_id: RouteId | None = None, end_id: RouteId | None = None,
) -> list[Plan]:
    endpoints = None
    if start_id is not None or end_id is not None:
        if not start_id or not end_id or start_id == end_id or preferences.days != 1:
            raise HTTPException(422, "请选择不同的起终点，并将行程设为 1 天。")
        endpoints = (start_id, end_id)
    return recommendation.recommend(session, preferences, include_catalog=include_catalog, endpoints=endpoints)


@router.post("/plans/preview")
def preview(request: PlanRequest, session: Database) -> Plan:
    try:
        return recommendation.preview(session, request)[1]
    except recommendation.RouteNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
