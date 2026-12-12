from datetime import UTC, datetime

from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.persistence.models import RouteFeedbackRow
from app.persistence.repositories import RouteRepository
from app.schemas import RouteFeedbackReceipt, RouteFeedbackRequest
from .itinerary import get_route_snapshot
from .track_sections import require_track


def record(session: Session, request: RouteFeedbackRequest) -> RouteFeedbackReceipt:
    report_id = request.request_id.hex
    payload = request.model_dump(mode="json", exclude={"request_id"})
    payload["note"] = request.note.strip()
    row = session.get(RouteFeedbackRow, report_id)
    if row is None:
        route = (
            get_route_snapshot(session, request.itinerary_id) if request.itinerary_id
            else RouteRepository(session).get(request.route_id)
        )
        if route is None or route.id != request.route_id:
            raise LookupError("反馈对应的路线不存在或已更换。")
        nodes = require_track(route).select(request.section)
        geometry = route.segments[request.section.segment_index].geometry
        points = geometry[request.section.start_edge:request.section.end_edge + 1]
        session.execute(insert(RouteFeedbackRow).values(
            id=report_id, created_at=datetime.now(UTC).isoformat(), status="pending",
            details={"request": payload, "osm_node_ids": nodes,
                     "geometry": [point.model_dump() for point in points]},
        ).on_conflict_do_nothing(index_elements=["id"]))
        row = session.get(RouteFeedbackRow, report_id)
    if row.details["request"] != payload:
        raise ValueError("该反馈编号已被使用，请重新选择路段后提交。")
    receipt = RouteFeedbackReceipt(id=row.id, status=row.status, created_at=row.created_at)
    session.commit()
    return receipt
