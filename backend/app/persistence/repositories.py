from __future__ import annotations

from collections import OrderedDict, defaultdict
from itertools import groupby
from threading import Lock
from weakref import WeakKeyDictionary

from sqlalchemy import and_, case, func, or_, select, text
from sqlalchemy.orm import Session, lazyload

from app.domain.route import EndpointPair, Route
from .models import ItineraryRow, NodeRow, OvernightRow, RouteRow, SegmentRow, SegmentSearchRow


_planning_cache = WeakKeyDictionary()
_planning_lock = Lock()
_cache_size = 8
_revision_query = text("SELECT revision FROM route_catalog_revision WHERE id = 1")


def route_data(row: RouteRow, *, segments: list[dict] | None = None) -> Route:
    return Route.model_validate({
        **row.details,
        "id": row.id,
        "region": row.region,
        "nodes": [
            {**node.details, "overnight": [option.details for option in node.overnight]}
            for node in row.nodes
        ],
        "segments": segments if segments is not None else [segment.details for segment in row.segments],
    })


class RouteRepository:
    def __init__(self, session: Session):
        self.session = session

    def get(self, route_id: str) -> Route | None:
        row = self.session.get(RouteRow, route_id)
        return route_data(row) if row else None

    def get_many(self, ids: list[str]) -> list[Route]:
        query = select(RouteRow).where(RouteRow.id.in_(ids))
        return [route_data(row) for row in self.session.scalars(query)]

    def _catalog_query(self, region, endpoints, *, all_pairs=False):
        source = RouteRow.details["source_kind"].as_string()
        query = select(RouteRow).where(source != "demo").order_by(RouteRow.id)
        if region is not None:
            query = query.where(RouteRow.region == region)
        start = RouteRow.details["endpoint_pair"]["start_id"].as_string()
        end = RouteRow.details["endpoint_pair"]["end_id"].as_string()
        if endpoints is None and not all_pairs:
            featured = RouteRow.details["endpoint_pair"]["list_in_region"].as_boolean()
            query = query.where(or_(start.is_(None), featured.is_(True)))
        elif endpoints is not None:
            query = query.where(start == endpoints[0], end == endpoints[1])
        return query

    def summaries(self, region: str | None = None) -> list[dict]:
        query = self._catalog_query(region, None).with_only_columns(RouteRow.id, RouteRow.region, RouteRow.details)
        return [{**details, "id": route_id, "region": name} for route_id, name, details in self.session.execute(query)]

    def list(
        self, region: str | None = None, *, include_catalog: bool = True, include_geometry: bool = True,
        endpoints: tuple[str, str] | None = None, catalog_only: bool = False, all_pairs: bool = False,
    ) -> list[Route]:
        query = self._catalog_query(region, endpoints, all_pairs=all_pairs)
        if catalog_only:
            query = query.where(RouteRow.details["is_catalog_segment"].as_boolean().is_(True))
        elif not include_catalog:
            query = query.where(RouteRow.details["is_catalog_segment"].as_boolean().is_not(True))
        if include_geometry:
            return [route_data(row) for row in self.session.scalars(query)]
        matching = query.with_only_columns(RouteRow.id).order_by(None).subquery()
        segment_rows = self.session.execute(
            select(SegmentSearchRow.route_id, SegmentSearchRow.metrics)
            .join(matching, SegmentSearchRow.route_id == matching.c.id)
            .order_by(SegmentSearchRow.route_id, SegmentSearchRow.position)
        )
        summaries = defaultdict(list)
        for route_id, details in segment_rows:
            summaries[route_id].append(details)
        return [route_data(row, segments=summaries[row.id])
                for row in self.session.scalars(query.options(lazyload(RouteRow.segments)))]

    def planning_routes(
        self, region: str, *, include_catalog: bool = False, catalog_only: bool = False,
        endpoints: tuple[str, str] | None = None, all_pairs: bool = False,
    ) -> list[Route]:
        if endpoints is not None:
            return self.list(region, include_geometry=False, include_catalog=include_catalog,
                             endpoints=endpoints, catalog_only=catalog_only, all_pairs=all_pairs)
        # Load the compact region once, even if a request checks both the original and fallback dates.
        with _planning_lock:
            cache = _planning_cache.setdefault(self.session.get_bind(), OrderedDict())
            revision = self.session.scalar(_revision_query)
            cached = cache.get(region)
            if cached is None or cached[0] != revision:
                routes = self.list(region, include_geometry=False, all_pairs=True)
                if self.session.scalar(_revision_query) == revision:
                    cache[region] = (revision, routes)
                    if len(cache) > _cache_size:
                        cache.popitem(last=False)
            else:
                routes = cached[1]
                cache.move_to_end(region)
        result = []
        for route in routes:
            pair = route.endpoint_pair
            if catalog_only:
                if not route.is_catalog_segment:
                    continue
            elif route.is_catalog_segment and not include_catalog:
                continue
            if not all_pairs and pair is not None and not pair.list_in_region:
                continue
            result.append(route)
        return result

    def road_track_rows(self, ids: list[str]):
        for offset in range(0, len(ids), 400):
            shadow = SegmentSearchRow
            query = select(shadow.route_id, shadow.position, shadow.osm_nodes, case(
                (shadow.osm_nodes.is_(None), func.json_extract(SegmentRow.details, "$.geometry")),
                else_=None,
            )).join(SegmentRow, and_(shadow.route_id == SegmentRow.route_id, shadow.position == SegmentRow.position)).where(
                shadow.route_id.in_(ids[offset:offset + 400])
            ).order_by(shadow.route_id, shadow.position)
            yield from self.session.execute(query)

    def region_summaries(self) -> list[tuple[str, bool, bool, bool]]:
        source = RouteRow.details["source_kind"].as_string()
        start = RouteRow.details["endpoint_pair"]["start_id"].as_string()
        demo_only = func.min(case((source == "demo", 1), else_=0))
        has_pairs = func.max(case((start.is_not(None), 1), else_=0))
        catalog = RouteRow.details["is_catalog_segment"].as_boolean()
        has_catalog = func.max(case((catalog.is_(True), 1), else_=0))
        query = select(RouteRow.region, demo_only, has_pairs, has_catalog).where(
            source != "demo"
        ).group_by(RouteRow.region).order_by(RouteRow.region)
        return [(region, bool(demo), bool(pairs), bool(catalog)) for region, demo, pairs, catalog in self.session.execute(query)]

    def region_coverage(self) -> dict[str, dict]:
        query = (
            select(RouteRow.region, RouteRow.id, RouteRow.details["is_catalog_segment"].as_boolean(),
                   NodeRow.position, OvernightRow.details)
            .join(NodeRow, NodeRow.route_id == RouteRow.id)
            .outerjoin(OvernightRow, (OvernightRow.route_id == NodeRow.route_id)
                       & (OvernightRow.node_position == NodeRow.position))
            .where(RouteRow.details["source_kind"].as_string() != "demo")
            .order_by(RouteRow.id, NodeRow.position)
        )
        coverage = {}
        for (region, _, catalog), rows in groupby(self.session.execute(query), key=lambda row: row[:3]):
            summary = coverage.setdefault(region, {"route_count": 0, "catalog_count": 0,
                                                   "max_days": {"light": 0, "heavy": 0}})
            if catalog:
                summary["catalog_count"] += 1
                continue
            summary["route_count"] += 1
            nodes = list(rows)
            terminal = nodes[-1].position
            for mode, kind in (("light", "lodging"), ("heavy", "camp")):
                stops = {position for _, _, _, position, option in nodes
                         if 0 < position < terminal and option and option["verified"] and option["kind"] == kind}
                summary["max_days"][mode] = max(summary["max_days"][mode], min(1 + len(stops), 7))
        return coverage

    def endpoint_pairs(self, region: str) -> list[EndpointPair]:
        field = RouteRow.details["endpoint_pair"]
        query = select(field).where(
            RouteRow.region == region,
            RouteRow.details["source_kind"].as_string() != "demo",
            field["start_id"].as_string().is_not(None),
        )
        return [EndpointPair.model_validate(record) for record in self.session.scalars(query)]

    def add_missing(self, routes: list[Route]) -> int:
        existing = set(self.session.scalars(select(RouteRow.id)))
        added = 0
        for route in routes:
            if route.id in existing:
                continue
            self._write(route, RouteRow(id=route.id))
            added += 1
        return added

    def put(self, route: Route) -> bool:
        row = self.session.get(RouteRow, route.id)
        if row is None:
            row = RouteRow(id=route.id)
        else:
            row.nodes.clear()
            row.segments.clear()
            self.session.flush()
        self._write(route, row)
        return True

    def _write(self, route: Route, row: RouteRow) -> None:
        self.session.add(row)
        row.region = route.region
        row.details = route.model_dump(mode="json", exclude={"id", "region", "nodes", "segments"})
        row.nodes = [
            NodeRow(position=index, details=node.model_dump(mode="json", exclude={"overnight"}), overnight=[
                OvernightRow(position=position, details=option.model_dump(mode="json"))
                for position, option in enumerate(node.overnight)
            ])
            for index, node in enumerate(route.nodes)
        ]
        row.segments = [
            SegmentRow(position=index, details=segment.model_dump(mode="json"))
            for index, segment in enumerate(route.segments)
        ]


def completed_route_ids(session: Session, owner_id: str | None) -> set[str]:
    if owner_id is None:
        return set()
    return set(session.scalars(select(ItineraryRow.route_id).where(
        ItineraryRow.owner_id == owner_id, ItineraryRow.completed.is_(True),
    )))
