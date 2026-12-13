from collections import defaultdict
from datetime import date

from sqlalchemy.orm import Session

from app.domain.planner import Day, ItineraryPlanner, Preferences
from app.domain.route import Route
from app.persistence.repositories import RouteRepository, completed_route_ids
from app.schemas import (
    Plan, PlanCandidate, PlanRequest, RecommendationDayGroup, RecommendationDiagnostics,
    RoadNotice, RouteCandidateDisplay, RouteDisplay,
)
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


def _result(
    planner: ItineraryPlanner, days: tuple[Day, ...], completed_before: bool,
    conditions: road_conditions.Conditions, notices: dict[str, RoadNotice] | None,
) -> Plan | PlanCandidate:
    if notices is None:
        return describe(planner, days, completed_before, conditions)
    road_notices = conditions.along(days)
    notices.update((notice.id, notice) for notice in road_notices)
    bases = list(dict.fromkeys(day.estimate_basis for day in days))
    peak = max(day.estimated_minutes for day in days)
    missing_ascent = any(day.ascent_meters is None for day in days)
    return PlanCandidate(
        route=RouteCandidateDisplay.model_validate(planner.route),
        total_distance_meters=sum(day.distance_meters for day in days),
        ascent_meters=None if missing_ascent else sum(day.ascent_meters or 0 for day in days),
        peak_minutes=peak, estimate_bases=bases,
        time_limit_unconfirmed=planner.preferences.unit == "hours" and any(day.time_unconfirmed for day in days),
        completed_before=completed_before,
        score=peak + sum(day.estimated_minutes for day in days) / 100 + (15 if completed_before else 0),
        notice_ids=[notice.id for notice in road_notices],
    )


def recommend(
    session: Session, preferences: Preferences, *, include_catalog: bool = False,
    endpoints: tuple[str, str] | None = None, catalog_only: bool = False,
    diagnostics: RecommendationDiagnostics | None = None,
    owner_id: str | None = None,
    all_pairs: bool = False, closed_plans: list[Plan | PlanCandidate] | None = None,
    notice_catalog: dict[str, RoadNotice] | None = None,
) -> list[Plan | PlanCandidate]:
    completed = completed_route_ids(session, owner_id)
    reports = road_conditions.published(session, preferences)
    results = []
    routes = RouteRepository(session).planning_routes(
        preferences.region, include_catalog=include_catalog and preferences.days == 1,
        endpoints=endpoints, catalog_only=catalog_only, all_pairs=all_pairs,
    )
    if diagnostics is not None:
        diagnostics.candidates = len(routes)
    supported_days: set[int] = set()
    eligible = []
    for route in routes:
        if diagnostics is None and preferences.days < route.minimum_days:
            continue
        stops = _overnight_count(route, preferences)
        supported_days.update(range(route.minimum_days, min(stops + 1, 7) + 1))
        if preferences.days < route.minimum_days:
            if diagnostics is not None:
                diagnostics.multi_day_only += 1
        elif stops < preferences.days - 1:
            if diagnostics is not None:
                diagnostics.insufficient_overnights += 1
        else:
            eligible.append(route)
    tracks = road_conditions.recommendation_tracks(session, eligible) if reports else {}
    for route in eligible:
        conditions = road_conditions.for_track(tracks.get(route.id), preferences, reports)
        planner = ItineraryPlanner(route, preferences, conditions.blocked)
        days = planner.plan()
        if days:
            results.append(_result(planner, days, route.id in completed, conditions, notice_catalog))
        elif diagnostics is not None:
            if conditions.blocked and (blocked_days := ItineraryPlanner(route, preferences).plan()):
                diagnostics.closed += 1
                if closed_plans is not None:
                    closed_plans.append(_result(planner, blocked_days, route.id in completed, conditions, notice_catalog))
            else:
                diagnostics.over_limit += 1
    if diagnostics is not None:
        diagnostics.supported_days = sorted(supported_days)

    return _rank(results, endpoints)


def _overnight_count(route: Route, preferences: Preferences) -> int:
    planner = ItineraryPlanner(route, preferences)
    return sum(bool(planner.overnight(index)) for index in range(1, len(route.nodes) - 1))


def _rank(results: list[Plan | PlanCandidate], endpoints: tuple[str, str] | None) -> list[Plan | PlanCandidate]:
    def uncertain(plan: Plan | PlanCandidate) -> bool:
        if isinstance(plan, PlanCandidate):
            return "distance_only" in plan.estimate_bases or "partial_elevation" in plan.estimate_bases
        return any(day.time_unconfirmed for day in plan.days)

    if endpoints is not None:
        return sorted(results, key=lambda plan: (uncertain(plan), plan.route.endpoint_pair.order))
    return sorted(results, key=lambda plan: (plan.route.is_catalog_segment, uncertain(plan), plan.score, plan.route.id))


def recommend_other_days(
    session: Session, preferences: Preferences, *, endpoints: tuple[str, str] | None,
    owner_id: str, include_catalog: bool = False, notice_catalog: dict[str, RoadNotice] | None = None,
) -> list[RecommendationDayGroup]:
    maximum = min(7, date.max.toordinal() - preferences.date.toordinal() + 1)
    options = {days: preferences.model_copy(update={"days": days})
               for days in range(1, maximum + 1) if days != preferences.days}
    if not options:
        return []

    longest = options[max(options)]
    reports = road_conditions.published(session, longest)
    completed = completed_route_ids(session, owner_id)
    routes = RouteRepository(session).planning_routes(
        preferences.region, include_catalog=include_catalog and 1 in options,
        endpoints=endpoints, all_pairs=True,
    )
    groups: dict[int, list[Plan | PlanCandidate]] = defaultdict(list)
    eligible = {}
    for route in routes:
        overnights = _overnight_count(route, preferences)
        durations = [days for days in range(route.minimum_days, min(overnights + 1, maximum) + 1)
                     if days in options and (days == 1 or not route.is_catalog_segment)]
        if durations:
            eligible[route.id] = durations
    tracks = {}
    if reports:
        tracks = road_conditions.recommendation_tracks(session, [route for route in routes if route.id in eligible])
    for route in routes:
        if route.id not in eligible:
            continue
        conditions = road_conditions.for_track(tracks.get(route.id), longest, reports)
        for days in eligible[route.id]:
            planner = ItineraryPlanner(route, options[days], conditions.blocked)
            trail = planner.plan()
            if trail:
                groups[days].append(_result(planner, trail, route.id in completed, conditions, notice_catalog))
    return [RecommendationDayGroup(days=days, plans=_rank(plans, endpoints)) for days, plans in sorted(groups.items())]


def preview(
    session: Session, request: PlanRequest, owner_id: str | None = None, *, allow_closed: bool = False,
) -> tuple[Route, Plan]:
    route = RouteRepository(session).get(request.route_id)
    if route is None:
        raise RouteNotFound("路线不存在。")
    reports = road_conditions.published(session, request.preferences)
    conditions = road_conditions.for_route(route, request.preferences, reports)
    planner = ItineraryPlanner(route, request.preferences, conditions.blocked)
    days = planner.plan()
    closed = False
    if days is None and allow_closed and conditions.blocked and not request.camp_changes:
        days = ItineraryPlanner(route, request.preferences).plan()
        closed = days is not None
    if days is None:
        raise ValueError("路线不满足当前的区域、天数、每日上限、过夜或已核实的通行条件。")
    for change in request.camp_changes:
        days = planner.change_camp(days, change.day_index, change.node_index)
    result = describe(planner, days, route.id in completed_route_ids(session, owner_id), conditions)
    result.closed = closed
    return route, result
