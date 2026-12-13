from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from json import loads

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.planner import Day, ItineraryPlanner, Preferences
from app.domain.route import Route
from app.persistence.models import RouteFeedbackRow
from app.persistence.repositories import RouteRepository
from app.schemas import RoadNotice
from .track_sections import Edge, archived_section_nodes, edges, indexed_track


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


def recommendation_tracks(session: Session, routes: list[Route]) -> dict[str, list[tuple[int, ...]]]:
    counts = {route.id: len(route.segments) for route in routes if route.source_kind == "osm"}
    tracks = defaultdict(list)
    for route_id, position, nodes, geometry in RouteRepository(session).road_track_rows(list(counts)):
        if nodes and (parsed := loads(nodes)):
            tracks[route_id].append(tuple(parsed))
        elif geometry and (archived := archived_section_nodes(route_id, position, loads(geometry))):
            tracks[route_id].append(archived)
    return {route_id: track for route_id, track in tracks.items() if len(track) == counts[route_id]}


def for_route(route: Route, preferences: Preferences, reports: list[tuple[RoadNotice, set[Edge]]]) -> Conditions:
    track = indexed_track(route) if reports else None
    return for_track(track.segments if track else (), preferences, reports)


def for_track(
    track: Sequence[tuple[int, ...]] | None, preferences: Preferences, reports: list[tuple[RoadNotice, set[Edge]]],
) -> Conditions:
    result = Conditions({}, {})
    if not track or not reports:
        return result
    for segment, nodes in enumerate(track):
        path = tuple(zip(nodes, nodes[1:]))
        for notice, affected in reports:
            if not any(((a, b) if a < b else (b, a)) in affected for a, b in path):
                continue
            for index in range(preferences.days):
                day = preferences.date + timedelta(days=index)
                if notice.valid_from <= day <= notice.valid_through:
                    result.notices.setdefault(index, []).append((segment, notice))
                    if notice.kind == "closure":
                        result.blocked.setdefault(index, set()).add(segment)
    return result
