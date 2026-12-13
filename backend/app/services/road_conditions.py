from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.planner import Day, ItineraryPlanner, Preferences
from app.domain.route import Route
from app.persistence.models import RouteFeedbackRow
from app.schemas import RoadNotice
from .track_sections import Edge, edges, indexed_track


@dataclass
class Conditions:
    blocked: dict[int, set[int]]
    notices: dict[int, list[tuple[int, RoadNotice]]]

    def along(self, days: tuple[Day, ...]) -> list[RoadNotice]:
        notices = {}
        for index, day in enumerate(days):
            for segment, notice in self.notices.get(index, []):
                if day.start_index <= segment < day.end_index:
                    notices[notice.id] = notice
        return list(notices.values())


def published(session: Session, preferences: Preferences) -> list[tuple[RoadNotice, set[Edge]]]:
    return published_between(session, preferences.date, preferences.date + timedelta(days=preferences.days - 1))


def published_between(session: Session, first: date, last: date) -> list[tuple[RoadNotice, set[Edge]]]:
    query = select(RouteFeedbackRow).where(
        RouteFeedbackRow.status == "approved", RouteFeedbackRow.valid_from <= last.isoformat(),
        RouteFeedbackRow.valid_through >= first.isoformat(),
    ).order_by(RouteFeedbackRow.id)
    reports = []
    for row in session.scalars(query):
        decision = row.details["audit"][-1]
        notice = RoadNotice(
            id=row.id, kind=row.details["request"]["kind"], summary=decision["reason"],
            evidence_url=decision.get("evidence_url"), geometry=row.details["geometry"],
            valid_from=row.valid_from, valid_through=row.valid_through,
        )
        reports.append((notice, edges(tuple(row.details["osm_node_ids"]))))
    return reports


def for_route(route: Route, preferences: Preferences, reports: list[tuple[RoadNotice, set[Edge]]]) -> Conditions:
    result = Conditions({}, {})
    track = indexed_track(route) if reports else None
    if track is None:
        return result
    for segment, nodes in enumerate(track.segments):
        path = edges(nodes)
        for notice, affected in reports:
            if not path & affected:
                continue
            for index in range(preferences.days):
                day = preferences.date + timedelta(days=index)
                if notice.valid_from <= day <= notice.valid_through:
                    result.notices.setdefault(index, []).append((segment, notice))
                    if notice.kind == "closure":
                        result.blocked.setdefault(index, set()).add(segment)
    return result
