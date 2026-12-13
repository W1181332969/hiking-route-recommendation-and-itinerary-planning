from sqlalchemy.orm import Session

from app.domain.planner import Day, ItineraryPlanner, Preferences
from app.domain.route import Route
from app.persistence.repositories import RouteRepository, completed_route_ids
from app.schemas import Plan, PlanRequest, RecommendationDiagnostics, RouteDisplay
from . import road_conditions


class RouteNotFound(LookupError):
    pass


def describe(
    planner: ItineraryPlanner, days: tuple[Day, ...], completed_before: bool,
    conditions: road_conditions.Conditions | None = None,
) -> Plan:
    peak = max(day.estimated_minutes for day in days)
    minutes = sum(day.estimated_minutes for day in days)
    return Plan(
        route=RouteDisplay.model_validate(planner.route),
        route_id=planner.route.id,
        route_name=planner.route.name,
        preferences=planner.preferences,
        days=days,
        alternatives=[planner.alternatives(days, index) for index in range(len(days))],
        total_distance_meters=sum(day.distance_meters for day in days),
        peak_minutes=peak,
        estimated_without_full_ascent=any(day.ascent_meters is None for day in days),
        time_limit_unconfirmed=planner.preferences.unit == "hours" and any(day.time_unconfirmed for day in days),
        completed_before=completed_before,
        score=peak + minutes / 100 + (15 if completed_before else 0),
        road_notices=conditions.along(days) if conditions else [],
    )


def recommend(
    session: Session, preferences: Preferences, *, include_catalog: bool = False,
    endpoints: tuple[str, str] | None = None, catalog_only: bool = False,
    diagnostics: RecommendationDiagnostics | None = None,
    owner_id: str | None = None,
    all_pairs: bool = False, closed_plans: list[Plan] | None = None,
) -> list[Plan]:
    completed = completed_route_ids(session, owner_id)
    reports = road_conditions.published(session, preferences)
    results = []
    routes = RouteRepository(session).list(
        preferences.region, include_catalog=include_catalog and preferences.days == 1,
        include_geometry=bool(reports), endpoints=endpoints, catalog_only=catalog_only, all_pairs=all_pairs,
    )
    if diagnostics is not None:
        diagnostics.candidates = len(routes)
    supported_days: set[int] = set()
    for route in routes:
        conditions = road_conditions.for_route(route, preferences, reports)
        planner = ItineraryPlanner(route, preferences, conditions.blocked)
        stops = sum(bool(planner.overnight(index)) for index in range(1, len(route.nodes) - 1))
        supported_days.update(range(route.minimum_days, min(stops + 1, 7) + 1))
        if preferences.days < route.minimum_days:
            if diagnostics is not None:
                diagnostics.multi_day_only += 1
            continue
        days = planner.plan()
        if days:
            results.append(describe(planner, days, route.id in completed, conditions))
        elif diagnostics is not None:
            if stops < preferences.days - 1:
                diagnostics.insufficient_overnights += 1
            elif conditions.blocked and (blocked_days := ItineraryPlanner(route, preferences).plan()):
                diagnostics.closed += 1
                if closed_plans is not None:
                    closed_plans.append(describe(planner, blocked_days, route.id in completed, conditions))
            else:
                diagnostics.over_limit += 1
    if diagnostics is not None:
        diagnostics.supported_days = sorted(supported_days)

    def uncertain(plan: Plan) -> bool:
        return any(day.time_unconfirmed for day in plan.days)

    if endpoints is not None:
        return sorted(results, key=lambda plan: (uncertain(plan), plan.route.endpoint_pair.order))
    return sorted(results, key=lambda plan: (plan.route.is_catalog_segment, uncertain(plan), plan.score, plan.route_id))


def preview(session: Session, request: PlanRequest, owner_id: str | None = None) -> tuple[Route, Plan]:
    route = RouteRepository(session).get(request.route_id)
    if route is None:
        raise RouteNotFound("路线不存在。")
    reports = road_conditions.published(session, request.preferences)
    conditions = road_conditions.for_route(route, request.preferences, reports)
    planner = ItineraryPlanner(route, request.preferences, conditions.blocked)
    days = planner.plan()
    if days is None:
        raise ValueError("路线不满足当前的区域、天数、每日上限、过夜或已核实的通行条件。")
    for change in request.camp_changes:
        days = planner.change_camp(days, change.day_index, change.node_index)
    return route, describe(planner, days, route.id in completed_route_ids(session, owner_id), conditions)
