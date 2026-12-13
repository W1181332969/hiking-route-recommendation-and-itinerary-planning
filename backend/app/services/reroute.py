from sqlalchemy.orm import Session

from app.domain.planner import ItineraryPlanner, Preferences
from app.domain.route import Route
from app.persistence.repositories import RouteRepository, completed_route_ids
from app.schemas import Plan, TrackSection
from . import road_conditions
from .recommendation import describe
from .track_sections import edges, indexed_track, require_track


def choices(
    session: Session, original: Route, preferences: Preferences, section: TrackSection, owner_id: str | None = None,
) -> list[tuple[Route, Plan]]:
    if preferences.days != 1 or preferences.region != original.region or original.endpoint_pair is None:
        raise ValueError("避让重算支持指定起终点的单日路线。")
    blocked = edges(require_track(original).select(section))
    pair = original.endpoint_pair
    candidates = RouteRepository(session).list(
        original.region, endpoints=(pair.start_id, pair.end_id), include_catalog=False
    )
    completed = completed_route_ids(session, owner_id)
    reports = road_conditions.published(session, preferences)
    results = []
    for route in candidates:
        if route.id == original.id:
            continue
        track = indexed_track(route)
        if track is None or any(blocked & edges(nodes) for nodes in track.segments):
            continue
        conditions = road_conditions.for_route(route, preferences, reports)
        planner = ItineraryPlanner(route, preferences, conditions.blocked)
        days = planner.plan()
        if days and (preferences.unit == "km" or not any(day.time_unconfirmed for day in days)):
            results.append((route, describe(planner, days, route.id in completed, conditions)))
    return sorted(results, key=lambda item: (item[1].peak_minutes, item[1].total_distance_meters, item[0].id))
