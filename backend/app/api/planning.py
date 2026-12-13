from fastapi import APIRouter, Depends, HTTPException

from app.domain.planner import Preferences
from app.domain.route import RouteId
from app.persistence.repositories import RouteRepository
from app.schemas import (
    EndpointAvailability, Plan, PlanCandidate, PlanRequest, RecommendationDiagnostics,
    RecommendationResult, RerouteRequest, RoadNotice,
)
from app.services import recommendation, reroute
from .dependencies import Account, Database, require_account

router = APIRouter(prefix="/api", tags=["planning"], dependencies=[Depends(require_account)])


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
    preferences: Preferences, session: Database, account: Account, include_catalog: bool = False,
    start_id: RouteId | None = None, end_id: RouteId | None = None, catalog_only: bool = False,
    explain: bool = False, all_pairs: bool = False, single_day_fallback: bool = False,
    alternative_days: bool = False, compact: bool = False,
) -> list[Plan] | RecommendationResult:
    endpoints = None
    if start_id is not None or end_id is not None:
        if not start_id or not end_id or start_id == end_id:
            raise HTTPException(422, "请选择不同的起终点。")
        endpoints = (start_id, end_id)
    if catalog_only and (endpoints or preferences.days != 1):
        raise HTTPException(422, "步道路段浏览仅支持单日，且不能指定起终点。")
    notices: dict[str, RoadNotice] | None = {} if compact and explain else None

    def search(query: Preferences, include_all_pairs: bool):
        diagnostics = RecommendationDiagnostics() if explain else None
        closed_plans: list[Plan | PlanCandidate] = []
        plans = recommendation.recommend(
            session, query, include_catalog=include_catalog, endpoints=endpoints, catalog_only=catalog_only,
            diagnostics=diagnostics, owner_id=account.id, all_pairs=include_all_pairs, closed_plans=closed_plans,
            notice_catalog=notices,
        )
        return plans, diagnostics, closed_plans

    plans, diagnostics, closed_plans = search(preferences, all_pairs)
    if diagnostics is None:
        return plans
    if alternative_days and not catalog_only and not plans:
        groups = recommendation.recommend_other_days(
            session, preferences, endpoints=endpoints, owner_id=account.id, include_catalog=include_catalog,
            notice_catalog=notices,
        )
        return RecommendationResult(plans=plans, diagnostics=diagnostics, closed_plans=closed_plans,
                                    alternative_day_groups=groups, notice_catalog=notices)
    if single_day_fallback and preferences.days > 1 and not plans:
        single_day = preferences.model_copy(update={"days": 1})
        fallback, fallback_diagnostics, closed_single_day = search(single_day, True)
        return RecommendationResult(
            plans=fallback, diagnostics=fallback_diagnostics, closed_plans=closed_single_day,
            fallback_from_days=preferences.days, requested_diagnostics=diagnostics, notice_catalog=notices,
        )
    return RecommendationResult(plans=plans, diagnostics=diagnostics, closed_plans=closed_plans, notice_catalog=notices)


@router.post("/plans/preview")
def preview(request: PlanRequest, session: Database, account: Account, include_closed: bool = False) -> Plan:
    try:
        return recommendation.preview(session, request, account.id, allow_closed=include_closed)[1]
    except recommendation.RouteNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/plans/reroute")
def reroute_plan(request: RerouteRequest, session: Database, account: Account) -> list[Plan]:
    route = RouteRepository(session).get(request.route_id)
    if route is None:
        raise HTTPException(404, "路线不存在。")
    try:
        owner_id = account.id
        return [plan for _, plan in reroute.choices(session, route, request.preferences, request.section, owner_id)]
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from error
