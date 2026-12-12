from sqlalchemy.orm import Session

from app.domain.planner import Day, ItineraryPlanner, Preferences
from app.domain.route import Route
from app.persistence.repositories import RouteRepository, completed_route_ids
from app.schemas import Plan, PlanRequest, RouteDisplay


class RouteNotFound(LookupError):
    pass


def describe(
    planner: ItineraryPlanner, days: tuple[Day, ...], completed_before: bool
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
    )


def recommend(
    session: Session, preferences: Preferences, *, include_catalog: bool = False,
    endpoints: tuple[str, str] | None = None, catalog_only: bool = False,
) -> list[Plan]:
    completed = completed_route_ids(session)
    results = []
    routes = RouteRepository(session).list(
        preferences.region, include_catalog=include_catalog and preferences.days == 1,
        include_geometry=False, endpoints=endpoints, catalog_only=catalog_only,
    )
    for route in routes:
        planner = ItineraryPlanner(route, preferences)
        days = planner.plan()
        if days:
            results.append(describe(planner, days, route.id in completed))
    def uncertain(plan: Plan) -> bool:
        return any(day.time_unconfirmed for day in plan.days)

    if endpoints is not None:
        return sorted(results, key=lambda plan: (uncertain(plan), plan.route.endpoint_pair.order))
    return sorted(results, key=lambda plan: (plan.route.is_catalog_segment, uncertain(plan), plan.score, plan.route_id))


def preview(session: Session, request: PlanRequest) -> tuple[Route, Plan]:
    route = RouteRepository(session).get(request.route_id)
    if route is None:
        raise RouteNotFound("路线不存在。")
    planner = ItineraryPlanner(route, request.preferences)
    days = planner.plan()
    if days is None:
        raise ValueError("路线不满足当前的区域、天数、每日上限或过夜条件。")
    for change in request.camp_changes:
        days = planner.change_camp(days, change.day_index, change.node_index)
    return route, describe(planner, days, route.id in completed_route_ids(session))
