from fastapi import APIRouter, HTTPException

from app.domain.planner import Preferences
from app.schemas import Plan, PlanRequest
from app.services import recommendation
from .dependencies import Database

router = APIRouter(prefix="/api", tags=["planning"])


@router.post("/recommendations")
def recommend(preferences: Preferences, session: Database, include_catalog: bool = False) -> list[Plan]:
    return recommendation.recommend(session, preferences, include_catalog=include_catalog)


@router.post("/plans/preview")
def preview(request: PlanRequest, session: Database) -> Plan:
    try:
        return recommendation.preview(session, request)[1]
    except recommendation.RouteNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
