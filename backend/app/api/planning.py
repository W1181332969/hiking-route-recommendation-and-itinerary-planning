from fastapi import APIRouter, HTTPException

from app.domain.planner import Preferences
from app.domain.route import RouteId
from app.persistence.repositories import RouteRepository
from app.schemas import EndpointAvailability, Plan, PlanRequest, RecommendationDiagnostics, RecommendationResult, RerouteRequest
from app.services import recommendation, reroute
from .dependencies import Database, OptionalAccount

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
    preferences: Preferences, session: Database, account: OptionalAccount, include_catalog: bool = False,
    start_id: RouteId | None = None, end_id: RouteId | None = None, catalog_only: bool = False,
    explain: bool = False,
) -> list[Plan] | RecommendationResult:
    endpoints = None
    if start_id is not None or end_id is not None:
        if not start_id or not end_id or start_id == end_id or preferences.days != 1:
            raise HTTPException(422, "请选择不同的起终点，并将行程设为 1 天。")
        endpoints = (start_id, end_id)
    if catalog_only and (endpoints or preferences.days != 1):
        raise HTTPException(422, "步道路段浏览仅支持单日，且不能指定起终点。")
    diagnostics = RecommendationDiagnostics() if explain else None
    plans = recommendation.recommend(
        session, preferences, include_catalog=include_catalog, endpoints=endpoints, catalog_only=catalog_only,
        diagnostics=diagnostics, owner_id=account.id if account else None,
    )
    return RecommendationResult(plans=plans, diagnostics=diagnostics) if diagnostics is not None else plans


@router.post("/plans/preview")
def preview(request: PlanRequest, session: Database, account: OptionalAccount) -> Plan:
    try:
        return recommendation.preview(session, request, account.id if account else None)[1]
    except recommendation.RouteNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/plans/reroute")
def reroute_plan(request: RerouteRequest, session: Database, account: OptionalAccount) -> list[Plan]:
    route = RouteRepository(session).get(request.route_id)
    if route is None:
        raise HTTPException(404, "路线不存在。")
    try:
        owner_id = account.id if account else None
        return [plan for _, plan in reroute.choices(session, route, request.preferences, request.section, owner_id)]
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from error
