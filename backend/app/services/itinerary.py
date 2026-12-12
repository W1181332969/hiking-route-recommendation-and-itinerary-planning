from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.domain.planner import ItineraryPlanner
from app.domain.route import Route
from app.persistence.models import ItineraryRow
from app.schemas import ItineraryUpdate, Plan, PlanRequest, SavedItinerary
from .recommendation import describe, preview


class ItineraryConflict(ValueError):
    pass


def _view(row: ItineraryRow) -> SavedItinerary:
    return SavedItinerary(
        id=row.id, revision=row.revision, completed=row.completed, plan=Plan.model_validate(row.plan)
    )


def _get(session: Session, itinerary_id: str) -> ItineraryRow:
    row = session.get(ItineraryRow, itinerary_id)
    if row is None:
        raise LookupError("行程不存在。")
    return row


def save(session: Session, request: PlanRequest) -> SavedItinerary:
    route, plan = preview(session, request)
    row = ItineraryRow(
        id=uuid4().hex,
        route_id=route.id,
        route_snapshot=route.model_dump(mode="json"),
        plan=plan.model_dump(mode="json"),
    )
    session.add(row)
    session.flush()
    response = _view(row)
    session.commit()
    return response


def get(session: Session, itinerary_id: str) -> SavedItinerary:
    return _view(_get(session, itinerary_id))


def list_saved(session: Session) -> list[SavedItinerary]:
    return [_view(row) for row in session.scalars(select(ItineraryRow).order_by(ItineraryRow.id))]


def update(session: Session, itinerary_id: str, request: ItineraryUpdate) -> SavedItinerary:
    row = _get(session, itinerary_id)
    if row.revision != request.revision:
        raise ItineraryConflict("行程已经更新，请重新读取。")
    if request.camp_change is not None:
        plan = Plan.model_validate(row.plan)
        route = Route.model_validate(row.route_snapshot)
        planner = ItineraryPlanner(route, plan.preferences)
        change = request.camp_change
        days = planner.change_camp(plan.days, change.day_index, change.node_index)
        row.plan = describe(planner, days, plan.completed_before).model_dump(mode="json")
    if request.completed is not None:
        row.completed = request.completed

    try:
        session.flush()
        response = _view(row)
        session.commit()
    except StaleDataError as error:
        session.rollback()
        raise ItineraryConflict("行程已经更新，请重新读取。") from error
    return response
