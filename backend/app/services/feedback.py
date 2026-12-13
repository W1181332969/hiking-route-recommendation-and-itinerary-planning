from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.persistence.models import RouteFeedbackRow
from app.persistence.repositories import RouteRepository
from app.schemas import ReviewDecision, ReviewEntry, RouteFeedbackReceipt, RouteFeedbackRequest, TrackSection
from .itinerary import get_route_snapshot
from .track_sections import require_track


CLASSIFICATIONS = {"approve": "approved", "reject": "rejected", "revoke": "revoked"}
PRIOR_STATUS = {"approve": "pending", "reject": "pending", "revoke": "approved"}
CHINA_TIME = timezone(timedelta(hours=8))


class ReviewConflict(ValueError):
    pass


def _entry(row: RouteFeedbackRow) -> ReviewEntry:
    report = row.details["request"]
    today = datetime.now(CHINA_TIME).date().isoformat()
    return ReviewEntry(
        id=row.id, status=row.status, created_at=row.created_at, revision=row.revision,
        route_id=report["route_id"], route_name=row.details.get("route_name", report["route_id"]),
        kind=report["kind"], note=report["note"], geometry=row.details["geometry"],
        valid_from=row.valid_from, valid_through=row.valid_through,
        expired=row.status == "approved" and row.valid_through is not None and row.valid_through < today,
        audit=row.details.get("audit", []),
    )


def list_for_review(session: Session, status: str, offset: int) -> list[ReviewEntry]:
    query = select(RouteFeedbackRow).where(RouteFeedbackRow.status == status).order_by(
        RouteFeedbackRow.created_at.desc(), RouteFeedbackRow.id
    ).offset(offset).limit(30)
    return [_entry(row) for row in session.scalars(query)]


def review(session: Session, report_id: str, decision: ReviewDecision) -> ReviewEntry:
    row = session.get(RouteFeedbackRow, report_id)
    if row is None:
        raise LookupError("反馈不存在。")
    if row.revision != decision.revision or row.status != PRIOR_STATUS[decision.action]:
        raise ReviewConflict("反馈已更新，请重新读取后再处理。")

    now = datetime.now(UTC)
    if decision.action == "approve":
        today = now.astimezone(CHINA_TIME).date()
        if decision.valid_through < today:
            raise ValueError("失效日期不能早于今天。")
        report = row.details["request"]
        route = RouteRepository(session).get(report["route_id"])
        if route is None:
            raise ValueError("来源路线已移除，请核对后重新提交反馈。")
        nodes = require_track(route).select(TrackSection.model_validate(report["section"]))
        if list(nodes) != row.details["osm_node_ids"]:
            raise ValueError("来源路段已变化，请基于当前轨迹重新提交反馈。")
        row.valid_from = today.isoformat()
        row.valid_through = decision.valid_through.isoformat()

    action = decision.model_dump(mode="json", exclude={"revision"}, exclude_none=True)
    action["reason"] = decision.reason.strip()
    action["reviewed_at"] = now.isoformat()
    row.details = {**row.details, "audit": [*row.details.get("audit", []), action]}
    row.status = CLASSIFICATIONS[decision.action]
    try:
        session.flush()
        result = _entry(row)
        session.commit()
    except StaleDataError as error:
        session.rollback()
        raise ReviewConflict("反馈已被其他审核者处理，请重新读取。") from error
    return result


def record(session: Session, reporter_id: str, request: RouteFeedbackRequest) -> RouteFeedbackReceipt:
    report_id = request.request_id.hex
    payload = request.model_dump(mode="json", exclude={"request_id"})
    payload["note"] = request.note.strip()
    row = session.get(RouteFeedbackRow, report_id)
    if row is None:
        route = (
            get_route_snapshot(session, reporter_id, request.itinerary_id) if request.itinerary_id
            else RouteRepository(session).get(request.route_id)
        )
        if route is None or route.id != request.route_id:
            raise LookupError("反馈对应的路线不存在或已更换。")
        nodes = require_track(route).select(request.section)
        geometry = route.segments[request.section.segment_index].geometry
        points = geometry[request.section.start_edge:request.section.end_edge + 1]
        session.execute(insert(RouteFeedbackRow).values(
            id=report_id, created_at=datetime.now(UTC).isoformat(), status="pending", revision=1,
            reporter_id=reporter_id,
            details={"request": payload, "osm_node_ids": nodes,
                     "route_name": route.name, "geometry": [point.model_dump() for point in points]},
        ).on_conflict_do_nothing(index_elements=["id"]))
        row = session.get(RouteFeedbackRow, report_id)
    if row.reporter_id != reporter_id or row.details["request"] != payload:
        raise ValueError("该反馈编号已被使用，请重新选择路段后提交。")
    receipt = RouteFeedbackReceipt(id=row.id, status=row.status, created_at=row.created_at)
    session.commit()
    return receipt
