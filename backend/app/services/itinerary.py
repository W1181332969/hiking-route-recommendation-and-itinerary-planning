from datetime import timedelta
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.domain.planner import ItineraryPlanner
from app.domain.route import Route
from app.persistence.models import ItineraryRow
from app.schemas import CampChange, ItineraryUpdate, Plan, RoadNotice, SavedItinerary, SaveRequest, TrackSection
from . import reroute, road_conditions
from .recommendation import describe, preview
from .track_sections import Edge


class ItineraryConflict(ValueError):
    pass


def _saved_plan(row: ItineraryRow) -> Plan:
    plan = {**row.plan, "route": row.route_snapshot}
    segments = row.route_snapshot["segments"]

    def restore_rough(day: dict) -> dict:
        return {
            "rough": any(segment["rough"] for segment in segments[day["start_index"]:day["end_index"]]),
            **day,
        }

    plan["days"] = [restore_rough(day) for day in plan["days"]]
    plan["alternatives"] = [
        [{**option, "today": restore_rough(option["today"]), "tomorrow": restore_rough(option["tomorrow"])}
         for option in options]
        for options in plan["alternatives"]
    ]
    return Plan.model_validate(plan)


def _view(
    row: ItineraryRow, plan: Plan, reports: list[tuple[RoadNotice, set[Edge]]],
) -> SavedItinerary:
    conditions = road_conditions.for_route(Route.model_validate(row.route_snapshot), plan.preferences, reports) if reports else None
    plan.road_notices = conditions.along(plan.days) if conditions else []
    return SavedItinerary(
        id=row.id, revision=row.revision, completed=row.completed, plan=plan
    )


def _adjust(session: Session, row: ItineraryRow, changes: list[CampChange]) -> Plan:
    plan = _saved_plan(row)
    route = Route.model_validate(row.route_snapshot)
    reports = road_conditions.published(session, plan.preferences)
    conditions = road_conditions.for_route(route, plan.preferences, reports)
    planner = ItineraryPlanner(route, plan.preferences, conditions.blocked)
    days = plan.days
    for change in changes:
        days = planner.change_camp(days, change.day_index, change.node_index)
    if not all(planner.available(index, day) for index, day in enumerate(days)):
        raise ValueError("调整后的行程仍经过已核实的封闭路段。")
    return describe(planner, days, plan.completed_before, conditions)


def preview_saved(session: Session, owner_id: str, itinerary_id: str, revision: int, changes: list[CampChange]) -> Plan:
    row = _get(session, owner_id, itinerary_id)
    if row.revision != revision:
        raise ItineraryConflict("行程已经更新，请重新读取。")
    return _adjust(session, row, changes)


def _reroute(session: Session, row: ItineraryRow, section: TrackSection) -> list[tuple[Route, Plan]]:
    if row.completed:
        raise ValueError("已完成的行程保留原路线。")
    route = Route.model_validate(row.route_snapshot)
    return reroute.choices(session, route, _saved_plan(row).preferences, section, row.owner_id)


def preview_reroute(session: Session, owner_id: str, itinerary_id: str, revision: int, section: TrackSection) -> list[Plan]:
    row = _get(session, owner_id, itinerary_id)
    if row.revision != revision:
        raise ItineraryConflict("行程已经更新，请重新读取。")
    return [plan for _, plan in _reroute(session, row, section)]


def _get(session: Session, owner_id: str, itinerary_id: str) -> ItineraryRow:
    row = session.scalar(select(ItineraryRow).where(ItineraryRow.id == itinerary_id, ItineraryRow.owner_id == owner_id))
    if row is None:
        raise LookupError("行程不存在。")
    return row


def save(session: Session, owner_id: str, request: SaveRequest) -> SavedItinerary:
    # A lost response may cause a retry. Scope the key to this account and this exact plan.
    save_id = uuid4().hex
    if request.request_id is not None:
        save_id = sha256(f"{owner_id}:{request.model_dump_json()}".encode()).hexdigest()[:32]
        if session.get(ItineraryRow, save_id) is not None:
            return get(session, owner_id, save_id)
    route, plan = preview(session, request, owner_id)
    session.execute(insert(ItineraryRow).values(
        id=save_id,
        route_id=route.id,
        owner_id=owner_id,
        route_snapshot=route.model_dump(mode="json"),
        plan=plan.model_dump(mode="json", exclude={"route"}),
    ).on_conflict_do_nothing(index_elements=["id"]))
    response = get(session, owner_id, save_id)
    session.commit()
    return response


def get(session: Session, owner_id: str, itinerary_id: str) -> SavedItinerary:
    row = _get(session, owner_id, itinerary_id)
    plan = _saved_plan(row)
    return _view(row, plan, road_conditions.published(session, plan.preferences))


def get_route_snapshot(session: Session, owner_id: str, itinerary_id: str) -> Route:
    return Route.model_validate(_get(session, owner_id, itinerary_id).route_snapshot)


def list_saved(session: Session, owner_id: str) -> list[SavedItinerary]:
    query = select(ItineraryRow).where(ItineraryRow.owner_id == owner_id).order_by(ItineraryRow.id)
    rows = [(row, _saved_plan(row)) for row in session.scalars(query)]
    if not rows:
        return []
    first = min(plan.preferences.date for _, plan in rows)
    last = max(plan.preferences.date + timedelta(days=plan.preferences.days - 1) for _, plan in rows)
    reports = road_conditions.published_between(session, first, last)
    return [_view(row, plan, reports) for row, plan in rows]


def update(session: Session, owner_id: str, itinerary_id: str, request: ItineraryUpdate) -> SavedItinerary:
    row = _get(session, owner_id, itinerary_id)
    if row.revision != request.revision:
        raise ItineraryConflict("行程已经更新，请重新读取。")
    if request.replacement is not None:
        replacement = request.replacement
        match = next(
            ((route, plan) for route, plan in _reroute(session, row, replacement.section)
             if route.id == replacement.route_id),
            None,
        )
        if match is None:
            raise ValueError("这条替代路线不再满足避让条件，请重新规划。")
        route, plan = match
        row.route_id = route.id
        row.route_snapshot = route.model_dump(mode="json")
        row.plan = plan.model_dump(mode="json", exclude={"route"})
    changes = [request.camp_change] if request.camp_change is not None else request.camp_changes
    if changes:
        row.plan = _adjust(session, row, changes).model_dump(mode="json", exclude={"route"})
    if request.completed is not None:
        row.completed = request.completed

    try:
        session.flush()
        plan = _saved_plan(row)
        response = _view(row, plan, road_conditions.published(session, plan.preferences))
        session.commit()
    except StaleDataError as error:
        session.rollback()
        raise ItineraryConflict("行程已经更新，请重新读取。") from error
    return response
